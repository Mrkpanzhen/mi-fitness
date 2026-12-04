"""Start the private dashboard or read the history as JSON."""

from __future__ import annotations

import argparse
import asyncio
import json
import secrets
import sys
import threading
import webbrowser
from datetime import date
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

from mi_fitness.studio_store import (
    bind,
    day_detail,
    db_connect,
    default_db,
    demo_data,
    report,
    sync_from_xiaomi,
    today,
)

ASSETS = {
    "/": ("index.html", "text/html"),
    "/studio.css": ("studio.css", "text/css"),
    "/studio.js": ("studio.js", "text/javascript"),
}


def config_file(db_path: Path) -> Path:
    return db_path.with_suffix(".settings.json")


def load_config(db_path: Path) -> dict[str, Any]:
    path = config_file(db_path)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_config(db_path: Path, uid: int, token: Path) -> None:
    if not token.is_file():
        raise ValueError("没有找到凭证文件。请先扫码，或指定现有文件。")
    with db_connect(db_path) as db:
        bind(db, uid)
        cfg = config_file(db_path)
        temp = cfg.with_suffix(".tmp")
        temp.write_text(json.dumps({"uid": uid, "token": str(token.resolve())}), encoding="utf-8")
        temp.replace(cfg)


class StudioServer(ThreadingHTTPServer):
    def __init__(self, db_path: Path, demo: bool, port: int, *, desktop_key: str = "") -> None:
        super().__init__(("127.0.0.1", port), StudioHandler)
        self.db_path = db_path
        self.demo = demo
        self.desktop_key = desktop_key
        self.host_header = f"127.0.0.1:{self.server_port}"
        self.sync_lock = threading.Lock()


class StudioHandler(BaseHTTPRequestHandler):
    @property
    def studio(self) -> StudioServer:
        return cast(StudioServer, self.server)

    def log_message(self, format: str, *args: object) -> None:
        # Never log query strings, account metadata, or chart values.
        return

    def respond(self, status: int, kind: str, data: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if kind == "text/html" and self._bootstrap():
            self.send_header(
                "Set-Cookie",
                f"studio_desktop={self.studio.desktop_key}; HttpOnly; SameSite=Strict; Path=/",
            )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def as_json(self, status: int, result: dict) -> None:
        self.respond(status, "application/json", json.dumps(result, ensure_ascii=False).encode())

    def _bootstrap(self) -> bool:
        url = urlsplit(self.path)
        value = parse_qs(url.query).get("desktop", [""])[0]
        return bool(
            self.studio.desktop_key
            and self.command == "GET"
            and url.path == "/"
            and value.isascii()
            and secrets.compare_digest(value, self.studio.desktop_key)
        )

    def _desktop_authorized(self) -> bool:
        if not self.studio.desktop_key or self._bootstrap():
            return True
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except CookieError:
            return False
        value = cookie.get("studio_desktop")
        return bool(
            value
            and value.value.isascii()
            and secrets.compare_digest(value.value, self.studio.desktop_key)
        )

    def allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if self.headers.get("Host") != self.studio.host_header or (
            origin is not None and origin != f"http://{self.studio.host_header}"
        ):
            self.as_json(HTTPStatus.FORBIDDEN, {"error": "只接受本机同源请求。"})
            return False
        if not self._desktop_authorized():
            self.as_json(HTTPStatus.FORBIDDEN, {"error": "请从桌面客户端打开。"})
            return False
        return True

    def do_GET(self) -> None:
        if not self.allowed():
            return
        url = urlsplit(self.path)
        if url.path in ASSETS:
            filename, kind = ASSETS[url.path]
            data = files("mi_fitness").joinpath("studio_ui", filename).read_bytes()
            self.respond(HTTPStatus.OK, kind, data)
            return
        q = parse_qs(url.query)
        try:
            with db_connect(self.studio.db_path, read_only=True) as db:
                if url.path == "/api/report":
                    end = date.fromisoformat(q.get("end", [today().isoformat()])[0])
                    payload = report(db, int(q.get("days", ["7"])[0]), end)
                    payload["configured"] = bool(load_config(self.studio.db_path))
                elif url.path == "/api/day":
                    day = date.fromisoformat(q.get("day", [""])[0])
                    payload = day_detail(db, day)
                else:
                    self.as_json(HTTPStatus.NOT_FOUND, {"error": "页面不存在。"})
                    return
        except (ValueError, OverflowError):
            self.as_json(HTTPStatus.BAD_REQUEST, {"error": "日期或范围无效。"})
            return
        self.as_json(HTTPStatus.OK, payload)

    def do_POST(self) -> None:
        if not self.allowed():
            return
        if (
            self.headers.get("Origin") != f"http://{self.studio.host_header}"
            or self.headers.get("X-Mi-Studio") != "local"
        ):
            self.as_json(HTTPStatus.FORBIDDEN, {"error": "只接受应用内操作。"})
            return
        if self.path != "/api/sync":
            self.as_json(HTTPStatus.NOT_FOUND, {"error": "页面不存在。"})
            return
        if self.studio.demo:
            self.as_json(HTTPStatus.CONFLICT, {"error": "演示数据库不会访问小米账号。"})
            return
        if not self.studio.sync_lock.acquire(blocking=False):
            self.as_json(HTTPStatus.CONFLICT, {"error": "已有同步正在进行。"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 256:
                raise ValueError("请求大小无效。")
            data = json.loads(self.rfile.read(length))
            config = load_config(self.studio.db_path)
            if not config:
                raise ValueError("请先按「数据同步」里的说明连接自己的账号。")
            days = data.get("days")
            if type(days) is not int or days not in (7, 30, 90, 365):
                raise ValueError("请选择有效的同步范围。")
            result = asyncio.run(
                sync_from_xiaomi(
                    self.studio.db_path, Path(config["token"]), int(config["uid"]), days
                )
            )
        except ValueError as exc:
            self.as_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception as exc:
            self.as_json(
                HTTPStatus.BAD_GATEWAY,
                {
                    "error": f"同步未完成（{type(exc).__name__}）。"
                    "请检查登录状态与网络，已入库的记录会保留。"
                },
            )
        else:
            self.as_json(HTTPStatus.OK, result)
        finally:
            self.studio.sync_lock.release()


def emit(data: dict) -> None:
    sys.stdout.write(json.dumps(data, ensure_ascii=True, indent=2) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mi-fitness-studio")
    parser.add_argument("--db", type=Path, default=None, help="Override local database path")
    sub = parser.add_subparsers(dest="cmd", required=True)
    serve = sub.add_parser("serve", help="Start local dashboard")
    serve.add_argument("--demo", action="store_true")
    serve.add_argument("--open", action="store_true")
    serve.add_argument("--port", type=int, default=8765)
    connect = sub.add_parser("configure", help="Select the owner's shared Xiaomi UID")
    connect.add_argument("--uid", required=True, type=int)
    connect.add_argument("--token", required=True, type=Path)
    for command in ("query", "sync"):
        p = sub.add_parser(command)
        p.add_argument("--days", type=int, default=30)
        p.add_argument("--end", type=date.fromisoformat, default=None)
    args = parser.parse_args(argv)
    path = args.db or default_db()
    if args.cmd == "serve" and args.demo and args.db is None:
        path = path.with_name("demo.sqlite3")
    try:
        if args.cmd == "query":
            with db_connect(path, read_only=True) as db:
                emit(report(db, args.days, args.end or today()))
            return 0
        with db_connect(path) as db:
            if args.cmd == "serve" and args.demo:
                demo_data(db)
        if args.cmd == "configure":
            save_config(path, args.uid, args.token)
            emit({"configured": True})
            return 0
        if args.cmd == "sync":
            config = load_config(path)
            if not config:
                raise ValueError("请先运行 configure。")
            result = asyncio.run(
                sync_from_xiaomi(
                    path, Path(config["token"]), int(config["uid"]), args.days, end=args.end
                )
            )
            emit(result)
            return 0 if result["metrics"] else 1
        with StudioServer(path, args.demo, args.port) as server:
            url = f"http://{server.host_header}/"
            sys.stdout.write(f"Mi Health Studio: {url}\n")
            sys.stdout.flush()
            if args.open:
                threading.Timer(0.4, webbrowser.open, args=(url,)).start()
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (ValueError, RuntimeError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    except Exception as exc:
        sys.stderr.write(f"{type(exc).__name__}: unable to complete the local operation.\n")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
