# -*- coding: utf-8 -*-
"""
小游戏站 —— 线上版（部署到 Render + Neon 云数据库）

和本地版功能完全一致，只是：
  1. 数据存进云数据库（PostgreSQL），重启/更新都不会丢；
  2. 上传的游戏文件也存进数据库（单个文件上限 20MB）；
  3. 登录状态用签名 Cookie（不用内存，支持多实例）。

本地电脑不再需要跑服务器，别人通过网址就能访问。
"""

import os
import time
import secrets
import urllib.parse
import mimetypes

from flask import Flask, request, jsonify, session, Response

# ---------------- 配置 ----------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INDEX_FILE = os.path.join(BASE_DIR, "index.html")

# 管理员名单从环境变量读取，不写死在代码里；管理员按你的要求免密登录
ADMIN_NAMES = [n.strip() for n in os.environ.get("ADMIN_NAMES", "").split(",") if n.strip()]
PWD_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
MAX_FILE_SIZE = 20 * 1024 * 1024  # 单个文件最大 20MB

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-me")
DATABASE_URL = os.environ.get("DATABASE_URL", "")

# ---------------- 数据库（PostgreSQL） ----------------
import psycopg
from psycopg.rows import dict_row


def get_conn():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL 未配置，请在 Render 的环境变量里设置")
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def init_db():
    with get_conn() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS members ("
            "id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, paid BOOLEAN NOT NULL DEFAULT TRUE, "
            "expire TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', added_at TEXT NOT NULL DEFAULT '')"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS items ("
            "id TEXT PRIMARY KEY, type TEXT NOT NULL, title TEXT NOT NULL, "
            "description TEXT NOT NULL DEFAULT '', category TEXT NOT NULL DEFAULT '', "
            "filename TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', "
            "content TEXT NOT NULL DEFAULT '', size INTEGER NOT NULL DEFAULT 0, "
            "file_data BYTEA, created_at TEXT NOT NULL DEFAULT '')"
        )
        conn.execute("CREATE TABLE IF NOT EXISTS passwords (month TEXT PRIMARY KEY, password TEXT NOT NULL)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS logs ("
            "id SERIAL PRIMARY KEY, time TEXT NOT NULL, name TEXT NOT NULL, "
            "action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '')"
        )
        conn.commit()


# ---------------- 工具函数 ----------------
def now_str():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def month_key():
    return time.strftime("%Y-%m")


def month_label():
    return time.strftime("%Y年%m月")


def gen_password():
    return "".join(secrets.choice(PWD_CHARS) for _ in range(6))


def get_setting(key, default=""):
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = %s", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key, value):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES(%s, %s) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            (key, value),
        )
        conn.commit()


def _add_log(conn, name, action, detail=""):
    conn.execute(
        "INSERT INTO logs(time, name, action, detail) VALUES(%s, %s, %s, %s)",
        (now_str(), name, action, detail),
    )
    conn.execute("DELETE FROM logs WHERE id IN (SELECT id FROM logs ORDER BY id DESC OFFSET 500)")


def add_log(name, action, detail=""):
    with get_conn() as conn:
        _add_log(conn, name, action, detail)
        conn.commit()


def current_password():
    mk = month_key()
    with get_conn() as conn:
        row = conn.execute("SELECT password FROM passwords WHERE month = %s", (mk,)).fetchone()
        if row:
            return row["password"]
        pwd = gen_password()
        conn.execute("INSERT INTO passwords(month, password) VALUES(%s, %s)", (mk, pwd))
        _add_log(conn, "系统", "自动生成密码", mk + " 月密码已自动生成")
        conn.commit()
        return pwd


def find_member(name):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM members WHERE name = %s", (name,)).fetchone()
    return dict(row) if row else None


def find_item(item_id):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, type, title, description, category, filename, url, content, size, created_at "
            "FROM items WHERE id = %s", (item_id,)).fetchone()
    return dict(row) if row else None


def get_members():
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, name, paid, expire, note, added_at FROM members ORDER BY added_at DESC, name"
        ).fetchall()
    return [dict(r) for r in rows]


def get_items():
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, type, title, description, category, filename, url, content, size, created_at "
            "FROM items ORDER BY created_at DESC, id DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def get_logs():
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT time, name, action, detail FROM logs ORDER BY id DESC LIMIT 200"
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------- 权限 ----------------
def logged_in():
    return bool(session.get("name"))


def is_admin():
    return session.get("role") == "admin"


def require_login():
    if not logged_in():
        return jsonify({"ok": False, "error": "未登录"}), 401
    return None


def require_admin():
    err = require_login()
    if err:
        return err
    if not is_admin():
        return jsonify({"ok": False, "error": "无权限，仅管理员可操作"}), 403
    return None


# ---------------- 页面 ----------------
@app.route("/")
def index():
    if os.path.exists(INDEX_FILE):
        with open(INDEX_FILE, "rb") as f:
            body = f.read()
    else:
        body = "<h1>缺少 index.html</h1>".encode("utf-8")
    resp = Response(body, content_type="text/html; charset=utf-8")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/api/info")
def api_info():
    return jsonify({"ok": True, "siteName": get_setting("siteName", "小游戏站")})


@app.route("/api/session")
def api_session():
    if logged_in():
        return jsonify({"ok": True, "loggedIn": True, "name": session.get("name"), "role": session.get("role")})
    return jsonify({"ok": True, "loggedIn": False})


# ---------------- 登录 ----------------
@app.route("/api/checkname", methods=["POST"])
def api_checkname():
    body = request.get_json(silent=True) or {}
    name = str(body.get("username", "")).strip()
    if not name:
        return jsonify({"ok": False, "error": "请输入用户名"}), 400
    if name in ADMIN_NAMES:
        return jsonify({"ok": True, "kind": "admin"})
    member = find_member(name)
    if not member:
        return jsonify({"ok": True, "kind": "unknown"})
    if not member["paid"]:
        return jsonify({"ok": True, "kind": "unpaid"})
    return jsonify({"ok": True, "kind": "member"})


@app.route("/api/login", methods=["POST"])
def api_login():
    body = request.get_json(silent=True) or {}
    name = str(body.get("username", "")).strip()
    password = str(body.get("password", "")).strip()
    if not name:
        return jsonify({"ok": False, "error": "请输入用户名"}), 400

    if name in ADMIN_NAMES:
        session.clear()
        session["name"] = name
        session["role"] = "admin"
        add_log(name, "登录", "管理员免密登录")
        return jsonify({"ok": True, "role": "admin", "name": name})

    member = find_member(name)
    if not member:
        return jsonify({"ok": False, "error": "用户名不在缴费列表里，请联系管理员"}), 404
    if not member["paid"]:
        return jsonify({"ok": False, "error": "你尚未缴费，请联系管理员缴费后再登录"}), 403
    if not password:
        return jsonify({"ok": False, "error": "请输入本月密码"}), 400
    if password != current_password():
        add_log(name, "登录失败", "密码错误")
        return jsonify({"ok": False, "error": "密码错误，请重试"}), 401

    session.clear()
    session["name"] = name
    session["role"] = "member"
    add_log(name, "登录", "登录成功")
    return jsonify({"ok": True, "role": "member", "name": name})


@app.route("/api/logout", methods=["POST"])
def api_logout():
    if logged_in():
        add_log(session.get("name"), "退出登录")
    session.clear()
    return jsonify({"ok": True})


# ---------------- 数据 ----------------
@app.route("/api/state")
def api_state():
    err = require_login()
    if err:
        return err
    items = get_items()
    cats = []
    for it in items:
        c = (it.get("category") or "").strip()
        if c and c not in cats:
            cats.append(c)
    state = {
        "ok": True,
        "role": session.get("role"),
        "name": session.get("name"),
        "siteName": get_setting("siteName", "小游戏站"),
        "monthKey": month_key(),
        "monthLabel": month_label(),
        "items": items,
        "categories": cats,
    }
    if is_admin():
        state["members"] = get_members()
        state["password"] = current_password()
        state["logs"] = get_logs()
    return jsonify(state)


@app.route("/api/logs")
def api_logs():
    err = require_admin()
    if err:
        return err
    return jsonify({"ok": True, "logs": get_logs()})


@app.route("/api/password", methods=["GET"])
def api_password_get():
    err = require_admin()
    if err:
        return err
    return jsonify({"ok": True, "monthKey": month_key(), "monthLabel": month_label(),
                    "password": current_password()})


@app.route("/api/password", methods=["POST"])
def api_password_set():
    err = require_admin()
    if err:
        return err
    body = request.get_json(silent=True) or {}
    pwd = str(body.get("password", "")).strip()
    mk = month_key()
    if not pwd:
        pwd = gen_password()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO passwords(month, password) VALUES(%s, %s) "
            "ON CONFLICT (month) DO UPDATE SET password = EXCLUDED.password",
            (mk, pwd),
        )
        _add_log(conn, session.get("name"), "修改密码", mk + " 月密码已" + ("手动设置" if body.get("password") else "重新生成"))
        conn.commit()
    return jsonify({"ok": True, "password": pwd})


@app.route("/api/settings", methods=["POST"])
def api_settings():
    err = require_admin()
    if err:
        return err
    body = request.get_json(silent=True) or {}
    site_name = str(body.get("siteName", "")).strip()
    if site_name:
        set_setting("siteName", site_name)
        add_log(session.get("name"), "修改站点名称", site_name)
    return jsonify({"ok": True, "siteName": get_setting("siteName", "小游戏站")})


# ---------------- 内容管理 ----------------
@app.route("/api/items", methods=["POST"])
def api_add_item():
    err = require_admin()
    if err:
        return err
    body = request.get_json(silent=True) or {}
    itype = str(body.get("type", "")).strip()
    title = str(body.get("title", "")).strip()
    description = str(body.get("description", "")).strip()
    category = str(body.get("category", "")).strip()
    if itype not in ("link", "note"):
        return jsonify({"ok": False, "error": "类型错误"}), 400
    if not title:
        return jsonify({"ok": False, "error": "请填写标题"}), 400

    item_id = secrets.token_hex(6)
    url = ""
    content = ""
    if itype == "link":
        url = str(body.get("url", "")).strip()
        if not url:
            return jsonify({"ok": False, "error": "请填写网址"}), 400
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
    else:
        content = str(body.get("content", ""))

    with get_conn() as conn:
        conn.execute(
            "INSERT INTO items(id, type, title, description, category, url, content, created_at) "
            "VALUES(%s, %s, %s, %s, %s, %s, %s, %s)",
            (item_id, itype, title, description, category, url, content, now_str()),
        )
        conn.commit()
    add_log(session.get("name"), "添加内容", "「%s」(%s)" % (title, "链接" if itype == "link" else "笔记"))
    return jsonify({"ok": True, "item": {"id": item_id}})


@app.route("/api/upload", methods=["POST"])
def api_upload():
    err = require_admin()
    if err:
        return err
    title = request.args.get("title", "").strip()
    category = request.args.get("category", "").strip()
    description = request.args.get("description", "").strip()
    filename = urllib.parse.unquote(request.headers.get("X-Filename", "")).strip()
    raw = request.get_data()

    if not raw:
        return jsonify({"ok": False, "error": "没有收到文件内容"}), 400
    if len(raw) > MAX_FILE_SIZE:
        return jsonify({"ok": False, "error": "文件太大，单个文件不能超过 20MB"}), 400
    if not title:
        title = filename or "未命名文件"

    item_id = secrets.token_hex(6)
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO items(id, type, title, description, category, filename, size, file_data, created_at) "
            "VALUES(%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (item_id, "file", title, description, category, filename, len(raw), raw, now_str()),
        )
        conn.commit()
    add_log(session.get("name"), "上传文件", "「%s」" % (filename or title))
    return jsonify({"ok": True, "item": {
        "id": item_id, "type": "file", "title": title, "description": description,
        "category": category, "filename": filename, "size": len(raw), "createdAt": now_str(),
    }})


@app.route("/api/items/<item_id>", methods=["PUT"])
def api_update_item(item_id):
    err = require_admin()
    if err:
        return err
    item = find_item(item_id)
    if not item:
        return jsonify({"ok": False, "error": "内容不存在"}), 404
    body = request.get_json(silent=True) or {}
    sets = []
    params = []
    if "title" in body:
        sets.append("title = %s")
        params.append(str(body["title"]).strip())
    if "description" in body:
        sets.append("description = %s")
        params.append(str(body["description"]).strip())
    if "category" in body:
        sets.append("category = %s")
        params.append(str(body["category"]).strip())
    if item["type"] == "link" and "url" in body:
        url = str(body["url"]).strip()
        if url and not url.startswith(("http://", "https://")):
            url = "https://" + url
        sets.append("url = %s")
        params.append(url)
    if item["type"] == "note" and "content" in body:
        sets.append("content = %s")
        params.append(str(body["content"]))
    if sets:
        params.append(item_id)
        with get_conn() as conn:
            conn.execute("UPDATE items SET " + ", ".join(sets) + " WHERE id = %s", tuple(params))
            conn.commit()
    add_log(session.get("name"), "修改内容", "「%s」" % item.get("title", ""))
    return jsonify({"ok": True})


@app.route("/api/items/<item_id>", methods=["DELETE"])
def api_delete_item(item_id):
    err = require_admin()
    if err:
        return err
    item = find_item(item_id)
    if not item:
        return jsonify({"ok": False, "error": "内容不存在"}), 404
    with get_conn() as conn:
        conn.execute("DELETE FROM items WHERE id = %s", (item_id,))
        conn.commit()
    add_log(session.get("name"), "删除内容", "「%s」" % item.get("title", ""))
    return jsonify({"ok": True})


# ---------------- 缴费列表 ----------------
@app.route("/api/members", methods=["POST"])
def api_add_member():
    err = require_admin()
    if err:
        return err
    body = request.get_json(silent=True) or {}
    name = str(body.get("name", "")).strip()
    if not name:
        return jsonify({"ok": False, "error": "请填写姓名"}), 400
    if find_member(name):
        return jsonify({"ok": False, "error": "该姓名已存在"}), 400
    member_id = secrets.token_hex(6)
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO members(id, name, paid, expire, note, added_at) VALUES(%s, %s, %s, %s, %s, %s)",
            (member_id, name, bool(body.get("paid", True)),
             str(body.get("expire", "")).strip(), str(body.get("note", "")).strip(), now_str()),
        )
        conn.commit()
    add_log(session.get("name"), "添加成员", name)
    return jsonify({"ok": True, "member": {"id": member_id, "name": name}})


@app.route("/api/members/<member_id>", methods=["PUT"])
def api_update_member(member_id):
    err = require_admin()
    if err:
        return err
    body = request.get_json(silent=True) or {}
    sets = []
    params = []
    if "name" in body:
        sets.append("name = %s")
        params.append(str(body["name"]).strip())
    if "paid" in body:
        sets.append("paid = %s")
        params.append(bool(body["paid"]))
    if "expire" in body:
        sets.append("expire = %s")
        params.append(str(body["expire"]).strip())
    if "note" in body:
        sets.append("note = %s")
        params.append(str(body["note"]).strip())
    if sets:
        params.append(member_id)
        with get_conn() as conn:
            conn.execute("UPDATE members SET " + ", ".join(sets) + " WHERE id = %s", tuple(params))
            conn.commit()
    add_log(session.get("name"), "修改成员", str(body.get("name", "")))
    return jsonify({"ok": True})


@app.route("/api/members/<member_id>", methods=["DELETE"])
def api_delete_member(member_id):
    err = require_admin()
    if err:
        return err
    with get_conn() as conn:
        conn.execute("DELETE FROM members WHERE id = %s", (member_id,))
        conn.commit()
    add_log(session.get("name"), "删除成员", member_id)
    return jsonify({"ok": True})


# ---------------- 文件下载 / 播放 ----------------
@app.route("/files/<item_id>")
def serve_file(item_id):
    err = require_login()
    if err:
        return err
    with get_conn() as conn:
        row = conn.execute(
            "SELECT filename, file_data FROM items WHERE id = %s AND type = 'file'", (item_id,)
        ).fetchone()
    if not row or row["file_data"] is None:
        return jsonify({"ok": False, "error": "文件不存在"}), 404

    filename = row["filename"] or ""
    ext = os.path.splitext(filename)[1].lower()
    if ext in (".html", ".htm"):
        ctype = "text/html; charset=utf-8"
        disposition = "inline"
    else:
        ctype = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        disposition = "attachment"

    resp = Response(bytes(row["file_data"]), content_type=ctype)
    resp.headers["Content-Disposition"] = '%s; filename*=UTF-8\'\'%s' % (disposition, urllib.parse.quote(filename))
    add_log(session.get("name"), "使用内容", filename)
    return resp


# ---------------- 启动 ----------------
@app.before_request
def ensure_ready():
    # 保证数据库表存在（Render 首次部署后自动建表）
    if not getattr(app, "_db_ready", False):
        try:
            init_db()
            app._db_ready = True
        except RuntimeError:
            pass


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)), debug=False)
