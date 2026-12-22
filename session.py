"""SQLite 会话与执行检查点。每个窗口由一个命令行进程顺序驱动。"""
import json
import sqlite3
import time
from uuid import uuid4


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


class Session:
    def __init__(self, path, user, window, scenario, *, browser_id=None):
        # CLI 沿用三段键。网页的聊天、待办、检查点和操作回执共用浏览器边界。
        scope = [user, window, scenario]
        if browser_id is not None:
            scope.append(browser_id)
        self.scope = encode(scope)
        # 共享资料不按窗口或助手拆分。教学数据和联网数据仍然隔离。
        mode = scenario.partition(":")[0] if ":" in scenario else "local"
        self.profile_key = encode([user, mode, browser_id])
        self.db = sqlite3.connect(path, timeout=0.25)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS profiles(
                owner TEXT PRIMARY KEY, nickname TEXT NOT NULL, style TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS turns(
                id TEXT PRIMARY KEY, scope TEXT NOT NULL, messages TEXT NOT NULL,
                steps INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'active');
            CREATE UNIQUE INDEX IF NOT EXISTS active_turn ON turns(scope) WHERE state='active';
            CREATE INDEX IF NOT EXISTS history ON turns(scope,state);
            CREATE TABLE IF NOT EXISTS plans(
                turn TEXT PRIMARY KEY REFERENCES turns(id), snapshot TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS todos(
                id INTEGER PRIMARY KEY, scope TEXT NOT NULL, content TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending', updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS operations(
                id TEXT PRIMARY KEY, scope TEXT NOT NULL, turn TEXT NOT NULL,
                call TEXT NOT NULL, args TEXT NOT NULL, result TEXT,
                UNIQUE(scope,turn,call));
        """)

    def close(self):
        self.db.close()

    def profile(self):
        row = self.db.execute("SELECT nickname,style FROM profiles WHERE owner=?",
                              (self.profile_key,)).fetchone()
        return {k: value for k, value in dict(row).items() if value} if row else {}

    def set_profile(self, nickname="", style=""):
        if not isinstance(nickname, str) or not isinstance(style, str):
            raise ValueError("记忆字段必须是文字")
        nickname = nickname.strip()
        if len(nickname) > 24 or any(not (c.isalnum() or c in " _-·") for c in nickname):
            raise ValueError("昵称限 24 字，可用中英文、数字、空格和 _ - ·")
        if style not in ("", "简洁", "详细", "分步骤"):
            raise ValueError("回答风格可选简洁、详细或分步骤")
        with self.db:
            if nickname or style:
                self.db.execute("INSERT INTO profiles(owner,nickname,style) VALUES(?,?,?) "
                                "ON CONFLICT(owner) DO UPDATE SET nickname=excluded.nickname, style=excluded.style",
                                (self.profile_key, nickname, style))
            else:
                self.db.execute("DELETE FROM profiles WHERE owner=?", (self.profile_key,))

    def active(self):
        return self.db.execute("SELECT * FROM turns WHERE scope=? AND state='active'",
                               (self.scope,)).fetchone()

    def start(self, text):
        with self.db:
            self.db.execute("INSERT INTO turns(id,scope,messages) VALUES(?,?,?)",
                            (uuid4().hex, self.scope, encode([{"role": "user", "content": text}])))
        return self.active()

    def history(self):
        rows = self.db.execute("SELECT messages FROM turns WHERE scope=? AND state='done' ORDER BY rowid",
                               (self.scope,))
        return [json.loads(row[0]) for row in rows]

    def display_turns(self):
        """网页可以展开实际工具记录。后续模型请求仍只读 history()。"""
        rows = self.db.execute(
            "SELECT t.messages,p.snapshot FROM turns t LEFT JOIN plans p ON p.turn=t.id "
            "WHERE t.scope=? AND t.state='done' ORDER BY t.rowid", (self.scope,))
        for messages, snapshot in rows:
            turn = json.loads(messages)
            batches = [t["messages"] for t in json.loads(snapshot)["tasks"]] if snapshot else [turn]
            yield turn, batches

    def load_plan(self, turn):
        row = self.db.execute("SELECT snapshot FROM plans JOIN turns ON turns.id=plans.turn "
                              "WHERE turns.scope=? AND turns.id=?", (self.scope, turn)).fetchone()
        return json.loads(row[0]) if row else None

    def save(self, turn, messages, steps, state="active", *, plan=None):
        with self.db:
            changed = self.db.execute(
                "UPDATE turns SET messages=?,steps=?,state=? WHERE scope=? AND id=? AND state='active'",
                (encode(messages), steps, state, self.scope, turn))
            if changed.rowcount != 1:
                raise ValueError("当前轮次已失效")
            if plan is not None:
                self.db.execute("INSERT INTO plans(turn,snapshot) VALUES(?,?) "
                                "ON CONFLICT(turn) DO UPDATE SET snapshot=excluded.snapshot",
                                (turn, encode(plan)))

    def todos(self):
        rows = self.db.execute("SELECT id,content,status FROM todos WHERE scope=? ORDER BY id",
                               (self.scope,))
        return [dict(row) for row in rows]

    def write(self, turn, call, args):
        """仅对短暂锁冲突重试。每次重试先按原调用编号查回执。"""
        for attempt in range(3):
            try:
                return self._write(turn, call, encode(args))
            except sqlite3.OperationalError as exc:
                if getattr(exc, "sqlite_errorcode", None) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) or attempt == 2:
                    raise
                time.sleep(0.05 * (2 ** attempt))

    def _write(self, turn, call, payload):
        key = (self.scope, turn, call)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            old = self.db.execute("SELECT * FROM operations WHERE scope=? AND turn=? AND call=?", key).fetchone()
            if old and old["args"] != payload:
                return {"ok": False, "error": "operation_conflict"}
            if old and old["result"]:
                return json.loads(old["result"])
            active = self.active()
            if not active or active["id"] != turn:
                raise ValueError("找不到当前轮次")
            if not old:
                duplicate = self.db.execute(
                    "SELECT id FROM operations WHERE scope=? AND turn=? AND args=?",
                    (self.scope, turn, payload)).fetchone()
                if duplicate:
                    return {"ok": False, "error": "possible_duplicate",
                            "operation_id": duplicate["id"]}
                op = uuid4().hex
                self.db.execute("INSERT INTO operations(id,scope,turn,call,args) VALUES(?,?,?,?,?)",
                                (op, *key, payload))
            else:
                op = old["id"]

        # 空回执表示已登记、尚未确认。写入和回执一起提交，崩溃后可用原编号恢复。
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            receipt = self.db.execute("SELECT result FROM operations WHERE id=?", (op,)).fetchone()[0]
            if receipt:
                return json.loads(receipt)
            result = self._mutate(json.loads(payload))
            result["operation_id"] = op
            self.db.execute("UPDATE operations SET result=? WHERE id=?", (encode(result), op))
            return result

    def _mutate(self, args):
        if args["action"] == "add":
            cursor = self.db.execute("INSERT INTO todos(scope,content) VALUES(?,?)",
                                     (self.scope, args["content"]))
            target, expected = cursor.lastrowid, "pending"
        else:
            target, expected = args["id"], args["status"]
            changed = self.db.execute(
                "UPDATE todos SET status=?, updated_at=CURRENT_TIMESTAMP WHERE scope=? AND id=? AND status='pending'",
                (expected, self.scope, target))
            if not changed.rowcount:
                return {"ok": False, "error": "not_found_or_closed"}
        row = self.db.execute("SELECT id,content,status FROM todos WHERE scope=? AND id=?",
                              (self.scope, target)).fetchone()
        if not row or row["status"] != expected or (args["action"] == "add" and row["content"] != args["content"]):
            raise ValueError("待办回读验证失败，已回滚")
        return {"ok": True, "data": dict(row)}
