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
from planner import run_request
from everyday import register_everyday
from llm import list_models, live_config, make_live_model
from scenarios.config import RULES, SCENARIOS
from session import Session
from todo import register_todo


def public_messages(turns):
    """只向前端提供用户问题、最终答复和精简的执行记录。"""
    result = []
    for turn, batches in turns:
        steps = []
        for batch in batches:
            names = {}
            for msg in batch:
                for call in msg.get("tool_calls") or []:
                    names[call["id"]] = call["function"]["name"]
                if msg["role"] == "tool":
                    steps.append({"name": names[msg["tool_call_id"]], "ok": json.loads(msg["content"])["ok"]})
        result.append(dict(question=turn[0]["content"], answer=turn[-1]["content"], steps=steps))
    return result


def create_app(db="web.sqlite3", direct=False, model=None):
    app = Flask(__name__)
    app.config.update(TRUSTED_HOSTS=["127.0.0.1", "localhost"], MAX_CONTENT_LENGTH=32768)
    # 仅当前服务进程持有临时配置。不同浏览器不能共用同一个带凭据的模型客户端。
    overrides = {}
    verified = {}

    def config(owner):
        return overrides[owner] if owner in overrides else live_config()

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
        current = browser_id()
        owner = current or uuid4().hex
        key, name = config(owner)
        # 侧栏只需要稳定的存储键，不能把 HttpOnly Cookie 本身放进页面。
        sidebar = sha256(owner.encode()).hexdigest()
        response = make_response(render_template("index.html", configured=bool(key or model), model=name,
                                                 temporary=owner in overrides, sidebar=sidebar))
        if not current:
            response.set_cookie("mh_profile", owner, httponly=True, samesite="Strict",
                                max_age=365 * 86400)
        return response

    @app.post("/api/model")
    def model_settings():
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        owner = browser_id()
        action = data.get("action")
        if action == "reset":
            overrides.pop(owner, None)
            verified.pop(owner, None)
        current_key, name = config(owner)
        if action in ("status", "reset"):
            digest, names = verified.get(owner, (None, []))
            if not current_key or sha256(current_key.encode()).digest() != digest:
                names = []
            return jsonify(configured=bool(current_key or model), model=name, temporary=owner in overrides,
                           models=names)
        if action not in ("verify", "apply") or not isinstance(data.get("key", ""), str):
            abort(400)
        supplied = data.get("key", "")
        key = supplied.strip() if supplied else current_key
        if not key:
            return jsonify(error="请先填写 DeepSeek API Key。"), 400
        # 仅保存验证结果，关闭窗口或取消时不留待确认的明文凭据。
        if not key.isascii() or len(key) > 256:
            return jsonify(error="请检查 API Key 的格式。"), 400
        fingerprint = sha256(key.encode()).digest()
        if action == "verify":
            try:
                names = list_models(key, direct=direct)
            except AgentError as exc:
                return jsonify(error=str(exc)), 400
            verified[owner] = (fingerprint, names)
            return jsonify(models=names)
        previous, names = verified.get(owner, (None, []))
        choice = data.get("model")
        if previous != fingerprint or choice not in names:
            return jsonify(error="请重新验证 Key 并选择返回的模型。"), 400
        overrides[owner] = (key, choice)
        return jsonify(configured=True, model=choice, temporary=True, models=names)

    @app.post("/api/demo")
    def demo():
        """预设问题直接跑现有离线循环，不加载真实模型、用户历史或待办。"""
        data = request.get_json()
        scene = data.get("scene") if isinstance(data, dict) else None
        if not isinstance(scene, str) or scene not in SCENARIOS:
            abort(400)
        scenario = SCENARIOS[scene]
        question = {"device": "设备 A 理论续航多久？", "shop": "订单 123456 一共多少钱？",
                    "support": "模拟给骑手发送验证码"}[scene]
        trace = []
        answer = run_turn(question, scenario.demo_model, registry=scenario.build_registry(),
                          system_prompt=scenario.PROMPT, trace=trace.append)
        return jsonify(question=question, answer=answer, trace=trace)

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
        if action == "send" and re.search(r"\bsk-[A-Za-z0-9_-]{15,}", text, re.ASCII):
            return jsonify(error="请在模型设置中填写 API Key。"), 400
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
                    current = model or make_live_model(direct=direct, config=config(browser_id()))
                    run_request(text.strip() if action == "send" else None, current,
                                system_prompt=scenario.PROMPT + RULES, registry=registry,
                                session=session, verify=True)
                except AgentError as exc:
                    error = str(exc)
                except (sqlite3.Error, ValueError):
                    error = "未能确认保存结果，请先核对待办。"
            row = session.active()
            return jsonify(messages=public_messages(session.display_turns()), todos=session.todos(),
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
