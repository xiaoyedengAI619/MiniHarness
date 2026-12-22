"""仅在本机使用的单用户页面。CLI 与网页复用会话、模型和执行循环。"""
import argparse
import json
import re
import sqlite3
import webbrowser
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from flask import Flask, abort, jsonify, make_response, render_template, request
from werkzeug.serving import make_server

from agent import AgentError, run_turn
from everyday import register_everyday
from llm import live_config, make_live_model
from scenarios.config import RULES, SCENARIOS
from session import Session
from todo import register_todo


def public_messages(turns):
    """只向前端提供用户问题、最终答复和精简的执行记录。"""
    result = []
    for turn in turns:
        steps = []
        for msg in turn:
            if msg["role"] == "assistant":
                for call in msg.get("tool_calls") or []:
                    steps.append({"name": call["function"]["name"]})
            if msg["role"] == "tool":
                item = json.loads(msg["content"])
                index = next(i for i, step in enumerate(steps) if "ok" not in step)
                steps[index]["ok"] = item["ok"]
        result.append(dict(question=turn[0]["content"], answer=turn[-1]["content"], steps=steps))
    return result


def create_app(db="web.sqlite3", direct=False, model=None):
    app = Flask(__name__)
    app.config.update(TRUSTED_HOSTS=["127.0.0.1", "localhost"], MAX_CONTENT_LENGTH=32768)

    @app.before_request
    def local_only():
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            abort(403)
        if request.method == "POST" and not request.is_json:
            abort(415)
        if request.method == "POST" and not browser_id():
            return jsonify(error="请允许本地 Cookie 并刷新页面"), 400

    def browser_id():
        value = request.cookies.get("mh_profile", "")
        return value if re.fullmatch("[0-9a-f]{32}", value) else None

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        return response

    @app.get("/")
    def index():
        key, name = live_config()
        current = browser_id()
        owner = current or uuid4().hex
        # 侧栏只需要稳定的存储键，不能把 HttpOnly Cookie 本身放进页面。
        sidebar = sha256(owner.encode()).hexdigest()
        response = make_response(render_template("index.html", configured=bool(key), model=name, sidebar=sidebar))
        if not current:
            response.set_cookie("mh_profile", owner, httponly=True, samesite="Strict",
                                max_age=365 * 86400)
        return response

    @app.post("/api/memory")
    def memory():
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        with closing(Session(db, "web", "", "live:profile", browser_id=browser_id())) as session:
            if data.get("action") == "save" and set(data) == {"action", "nickname", "style"}:
                try:
                    session.set_profile(data["nickname"], data["style"])
                except ValueError as exc:
                    return jsonify(error=str(exc)), 400
            elif data != {"action": "load"}:
                abort(400)
            return jsonify(profile=session.profile())

    @app.post("/api")
    def api():
        nonlocal model
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        window, scene = data.get("window"), data.get("scene")
        if not isinstance(window, str) or not re.fullmatch("[a-zA-Z0-9_-]{1,64}", window):
            abort(400)
        if not isinstance(scene, str) or scene not in SCENARIOS:
            abort(400)
        action = data.get("action")
        if action not in ("load", "send", "resume", "stop"):
            abort(400)
        text = data.get("text")
        if action == "send" and (not isinstance(text, str) or not 0 < len(text.strip()) <= 4000):
            abort(400)
        with closing(Session(db, "web", window, "live:" + scene, browser_id=browser_id())) as session:
            error = None
            if action == "stop":
                row = session.active()
                if row:
                    session.save(row["id"], json.loads(row["messages"]), row["steps"], "stopped")
            if action in ("send", "resume"):
                scenario = SCENARIOS[scene]
                registry = scenario.build_registry()
                register_todo(registry, session)
                register_everyday(registry, direct)
                try:
                    if model is None:
                        model = make_live_model(direct=direct)
                    run_turn(text.strip() if action == "send" else None, model,
                             system_prompt=scenario.PROMPT + RULES, registry=registry,
                             session=session, verify=True)
                except AgentError as exc:
                    error = str(exc)
                except (sqlite3.Error, ValueError):
                    error = "未能确认保存结果，请先核对待办。"
            row = session.active()
            return jsonify(messages=public_messages(session.history()), todos=session.todos(),
                           active=json.loads(row["messages"])[0]["content"] if row else None,
                           error=error)

    return app


def already_running(url):
    try:
        response = httpx.get(url, trust_env=False, timeout=0.8)
    except httpx.HTTPError:
        return False
    return response.status_code == 200 and "<title>MiniHarness · 对话工作台</title>" in response.text


def open_page(url):
    try:
        if webbrowser.open_new_tab(url):
            return
    except (webbrowser.Error, OSError):
        pass
    print(f"请在浏览器中打开 {url}")


def serve(*, direct=False, port=8765, db=None, browser=True):
    host = "127.0.0.1"
    url = f"http://{host}:{port}/"
    if browser and db is None and port and already_running(url):
        print(f"MiniHarness 已在运行，打开 {url}")
        return open_page(url)

    database = db if db is not None else Path(__file__).with_name("web.sqlite3")
    # 先绑定本地端口，再启动浏览器，避免网页先于服务打开。
    with make_server(host, port, create_app(database, direct)) as server:
        url = f"http://{host}:{server.server_port}/"
        print(f"MiniHarness 已启动 {url}  按 Ctrl+C 停止服务", flush=True)
        if browser:
            Thread(target=open_page, args=(url,), daemon=True).start()
        server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--direct", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db")
    parser.add_argument("--no-browser", action="store_true", help="启动服务但不打开浏览器")
    args = parser.parse_args()
    serve(direct=args.direct, port=args.port, db=args.db, browser=not args.no_browser)
