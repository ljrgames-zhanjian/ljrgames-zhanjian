# -*- coding: utf-8 -*-
"""
migrate_local.py —— 把本地版「小游戏站」的数据导入线上云数据库（Neon）

用法（在部署好 Neon、拿到连接字符串后运行一次即可）：
    set DATABASE_URL=postgresql://user:pass@xxx.neon.tech/dbname?sslmode=require
    python migrate_local.py

会导入：
  - 站点名称
  - 各月密码
  - 缴费列表成员
  - 所有内容（链接 / 笔记 / 文件本体：本地 data/files 里的文件）
  - 访问记录

可以重复运行，不会产生重复数据（已存在的内容自动跳过）。
"""

import os
import json
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOCAL_DIR = os.path.join(os.path.dirname(BASE_DIR), "小游戏站")
LOCAL_DATA = os.path.join(LOCAL_DIR, "data", "data.json")
LOCAL_FILES = os.path.join(LOCAL_DIR, "data", "files")


def main():
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        print("未设置环境变量 DATABASE_URL。请先：")
        print('  set DATABASE_URL=postgresql://...')
        sys.exit(1)

    if not os.path.exists(LOCAL_DATA):
        print("找不到本地数据文件：", LOCAL_DATA)
        sys.exit(1)

    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError:
        print("缺少 psycopg，请先运行： pip install psycopg[binary]")
        sys.exit(1)

    with open(LOCAL_DATA, "r", encoding="utf-8") as f:
        old = json.load(f)

    with psycopg.connect(url, row_factory=dict_row) as conn:
        # 先建表（和 app.py 中的表结构一致）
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

        # 站点名称
        site_name = (old.get("settings") or {}).get("siteName") or "小游戏站"
        conn.execute(
            "INSERT INTO settings(key, value) VALUES('siteName', %s) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            (site_name,),
        )

        # 各月密码
        for month, pwd in (old.get("passwords") or {}).items():
            conn.execute(
                "INSERT INTO passwords(month, password) VALUES(%s, %s) "
                "ON CONFLICT (month) DO UPDATE SET password = EXCLUDED.password",
                (month, pwd),
            )

        # 成员
        for m in old.get("members", []):
            conn.execute(
                "INSERT INTO members(id, name, paid, expire, note, added_at) "
                "VALUES(%s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                (
                    m.get("id"), m.get("name"), bool(m.get("paid", True)),
                    m.get("expire", ""), m.get("note", ""), m.get("addedAt", ""),
                ),
            )

        # 内容
        skipped_files = []
        for it in old.get("items", []):
            itype = it.get("type", "file")
            item_id = it.get("id")
            if itype == "file":
                stored = it.get("storedName") or ""
                fp = os.path.join(LOCAL_FILES, os.path.basename(stored))
                if not stored or not os.path.isfile(fp):
                    skipped_files.append(it.get("title") or stored)
                    continue
                with open(fp, "rb") as f:
                    data = f.read()
                conn.execute(
                    "INSERT INTO items(id, type, title, description, category, filename, size, file_data, created_at) "
                    "VALUES(%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                    (
                        item_id, "file", it.get("title", "未命名"), it.get("description", ""),
                        it.get("category", ""), it.get("filename", stored), len(data), data,
                        it.get("createdAt", ""),
                    ),
                )
            elif itype == "link":
                conn.execute(
                    "INSERT INTO items(id, type, title, description, category, url, created_at) "
                    "VALUES(%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                    (
                        item_id, "link", it.get("title", "未命名"), it.get("description", ""),
                        it.get("category", ""), it.get("url", ""), it.get("createdAt", ""),
                    ),
                )
            elif itype == "note":
                conn.execute(
                    "INSERT INTO items(id, type, title, description, category, content, created_at) "
                    "VALUES(%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                    (
                        item_id, "note", it.get("title", "未命名"), it.get("description", ""),
                        it.get("category", ""), it.get("content", ""), it.get("createdAt", ""),
                    ),
                )

        # 访问记录（只导入最近的，避免重复）
        logs = old.get("logs", [])
        existing = conn.execute("SELECT COUNT(*) AS c FROM logs").fetchone()["c"]
        if existing == 0:
            for l in logs[-500:]:
                conn.execute(
                    "INSERT INTO logs(time, name, action, detail) VALUES(%s, %s, %s, %s)",
                    (l.get("time", ""), l.get("name", ""), l.get("action", ""), l.get("detail", "")),
                )

        conn.commit()

    print("导入完成 ✅")
    print("  成员：%d 个" % len(old.get("members", [])))
    print("  内容：%d 个" % len(old.get("items", [])))
    if skipped_files:
        print("  ⚠️ 以下文件在本地 data/files 里找不到，未导入：", "、".join(skipped_files))


if __name__ == "__main__":
    main()
