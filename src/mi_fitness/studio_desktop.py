"""Windows desktop shell for the existing Mi Fitness Studio dashboard."""

from __future__ import annotations

import argparse
import asyncio
import base64
import ctypes
import io
import secrets
import shutil
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from mi_fitness import MiHealthClient, XiaomiAuth
from mi_fitness.studio import StudioServer, save_config
from mi_fitness.studio_store import db_connect, default_db, demo_data

if TYPE_CHECKING:
    from webview import Window


class AccountBridge:
    def __init__(self, database: Path, origin: str, demo: bool) -> None:
        self._database = database
        self._origin = origin
        self._demo = demo
        self._window: Window | None = None
        self._lock = threading.Lock()
        self._state: dict[str, object] = {"phase": "idle"}
        self._candidate: Path | None = None
        self._pending: Path | None = None
        self._members: list[dict[str, str]] = []
        self._live = True

    def _trusted(self) -> bool:
        current = self._window.get_current_url() if self._window else None
        return bool(
            current and current.startswith(self._origin + "/") and self._live and not self._demo
        )

    def _update(self, phase: str, **details: object) -> None:
        with self._lock:
            self._state = {"phase": phase, **details}

    def _begin(self) -> bool:
        with self._lock:
            if self._state["phase"] in ("loading", "scan", "saving"):
                return False
            self._state = {"phase": "loading"}
            self._candidate = None
            self._members = []
            self._discard_pending()
            return True

    def _discard_pending(self) -> None:
        if self._pending:
            self._pending.unlink(missing_ok=True)
            self._pending = None

    async def _read_members(self, path: Path) -> None:
        async with MiHealthClient.from_token(path) as client:
            people = await client.get_relatives()
        self._members = [
            {"uid": str(p.relative_uid), "label": p.relative_note or "未设置备注"} for p in people
        ]
        if not self._members:
            self._update(
                "error",
                message="没有共享记录。先在小米运动健康中，把自己的数据共享给登录用的账号。",
            )
            return
        self._candidate = path
        self._update("choose", members=self._members)

    def account_state(self) -> dict[str, object]:
        if not self._trusted():
            return {"phase": "error", "message": "当前窗口不能操作账户。"}
        with self._lock:
            return self._state.copy()

    def choose_token(self) -> dict[str, object]:
        import webview

        if not self._trusted() or not self._window or not self._begin():
            return {"ok": False}
        path = None
        try:
            paths = self._window.create_file_dialog(
                webview.FileDialog.OPEN,
                directory=str(self._database.parent),
                file_types=("小米登录凭证 (*.json)",),
            )
            if paths:
                path = Path(paths[0])
        except Exception:
            self._update("error", message="无法打开文件选择器。")
            return {"ok": False}
        if not path:
            self._update("idle")
            return {"ok": True}

        def worker() -> None:
            try:
                asyncio.run(self._read_members(path))
            except Exception as exc:
                self._update(
                    "error",
                    message=f"无法读取共享列表（{type(exc).__name__}）。请检查凭证或重新扫码。",
                )

        threading.Thread(target=worker, daemon=True).start()
        return {"ok": True}

    def start_qr(self) -> dict[str, object]:
        if not self._trusted() or not self._begin():
            return {"ok": False}
        threading.Thread(target=self._qr_worker, daemon=True).start()
        return {"ok": True}

    def _qr_worker(self) -> None:
        try:
            asyncio.run(self._login())
        except Exception as exc:
            self._update(
                "error", message=f"扫码连接未完成（{type(exc).__name__}）。可重试或选择已有凭证。"
            )

    async def _login(self) -> None:
        import qrcode
        from qrcode.image.svg import SvgPathImage

        async def display(_image_url: str, login_url: str) -> None:
            url = urlsplit(login_url)
            host = url.hostname or ""
            if url.scheme != "https" or not (
                host == "xiaomi.com"
                or host.endswith(".xiaomi.com")
                or host == "mi.com"
                or host.endswith(".mi.com")
            ):
                raise ValueError("Unexpected Xiaomi login URL")
            png_buffer = io.BytesIO()
            qrcode.make(login_url, image_factory=SvgPathImage, border=4).save(png_buffer)
            encoded = base64.b64encode(png_buffer.getvalue()).decode("ascii")
            self._update("scan", qr=f"data:image/svg+xml;base64,{encoded}")

        async with XiaomiAuth() as auth:
            await auth.login_qr(qr_callback=display, max_wait=120)
            if not self._live:
                return
            self._update("loading")
            path = self._database.parent / f".desktop-{secrets.token_hex(8)}.token.json"
            self._pending = path
            auth.save_token(path)
        await self._read_members(path)

    def confirm_owner(self, uid: str) -> dict[str, object]:
        if not self._trusted():
            return {"ok": False, "message": "当前窗口不能操作账户。"}
        with self._lock:
            if (
                self._state["phase"] != "choose"
                or not self._candidate
                or uid not in {member["uid"] for member in self._members}
            ):
                return {"ok": False, "message": "请选中你自己的那条共享记录。"}
            self._state = {"phase": "saving"}
            try:
                token = self._candidate
                if token == self._pending:
                    token = self._database.parent / f"desktop-{secrets.token_hex(8)}.token.json"
                    shutil.copyfile(self._candidate, token)
                try:
                    save_config(self._database, int(uid), token)
                except Exception:
                    if token != self._candidate:
                        token.unlink(missing_ok=True)
                    raise
                self._discard_pending()
                self._state = {"phase": "complete"}
                return {"ok": True}
            except ValueError as exc:
                self._state = {"phase": "error", "message": str(exc)}
            except OSError:
                self._state = {
                    "phase": "error",
                    "message": "无法保存本机连接设置。请检查目录写入权限。",
                }
            return {"ok": False, "message": self._state["message"]}

    def _close(self) -> None:
        with self._lock:
            self._live = False
            self._discard_pending()


def main(argv: list[str] | None = None) -> int:
    if sys.platform != "win32":
        return 2
    parser = argparse.ArgumentParser(prog="MiHealthStudio")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true")
    mode.add_argument("--connect", action="store_true")
    parser.add_argument("--db", type=Path)
    args = parser.parse_args(argv)
    db_path = args.db or default_db()
    if args.demo and args.db is None:
        db_path = db_path.with_name("demo.sqlite3")
    try:
        import webview

        with db_connect(db_path) as db:
            if args.demo:
                demo_data(db)
        secret = secrets.token_urlsafe(32)
        with StudioServer(db_path, args.demo, 0, desktop_key=secret) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            origin = f"http://{server.host_header}"
            bridge = AccountBridge(db_path, origin, args.demo)
            try:
                webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
                header = "脉间 · 演示预览" if args.demo else "脉间 · 健康仪表盘"
                section = "&section=sync" if args.connect else ""
                bridge._window = webview.create_window(
                    header,
                    f"{origin}/?desktop={secret}{section}",
                    js_api=bridge,
                    width=1240,
                    height=860,
                    min_size=(620, 480),
                    text_select=True,
                )
                webview.start(gui="edgechromium", private_mode=True)
            finally:
                bridge._close()
                server.shutdown()
                thread.join(timeout=3)
        return 0
    except Exception as exc:
        ctypes.windll.user32.MessageBoxW(
            None,
            f"客户端未能启动（{type(exc).__name__}）。请确认 Windows 已安装 Microsoft Edge WebView2 Runtime。",
            "脉间 · 启动失败",
            0x10,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
