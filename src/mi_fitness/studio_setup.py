"""Interactive configuration on the owner's computer; does not upload credentials."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

from mi_fitness import MiHealthClient
from mi_fitness.studio import main
from mi_fitness.studio_store import default_db


async def available(token: Path):
    async with MiHealthClient.from_token(token) as client:
        return await client.get_relatives()


def run() -> int:
    db = default_db()
    db.parent.mkdir(parents=True, exist_ok=True)
    original = db.parent / "token.json"
    sys.stdout.write("脉间 · 首次连接\n只导入你本人的记录。请勿选择其他亲友。\n\n")
    value = input("已有凭证可输入文件路径，直接回车使用默认路径：").strip().strip('"')
    token = Path(value).expanduser() if value else original
    if value and not token.is_file():
        sys.stderr.write("找不到指定文件；没有更改本地设置。\n")
        return 2
    if not token.is_file():
        status = subprocess.run(
            [sys.executable, "-m", "mi_fitness.cli", "qr-login", "--token", str(token)], check=False
        ).returncode
        if status or not token.is_file():
            return 2
    try:
        members = asyncio.run(available(token))
    except Exception as exc:
        sys.stderr.write(f"无法读取共享列表（{type(exc).__name__}）。请检查网络或重新扫码。\n")
        return 2
    if not members:
        sys.stderr.write("没有共享对象。请先在小米运动健康把你自己的数据共享给登录用的账号。\n")
        return 2
    for i, member in enumerate(members, 1):
        sys.stdout.write(
            f"  {i}. {member.relative_note or '未设置备注'} （UID {member.relative_uid}）\n"
        )
    idx = input("输入你自己的那一行序号；回车退出：").strip()
    if not idx:
        return 0
    if not idx.isdecimal() or not 1 <= int(idx) <= len(members):
        sys.stderr.write("序号无效，没有更改本地设置。\n")
        return 2
    uid = str(members[int(idx) - 1].relative_uid)
    status = main(["configure", "--uid", uid, "--token", str(token)])
    if status:
        return status
    sys.stdout.write("已连接。在仪表盘点「数据同步」即可拉取历史。\n")
    import webbrowser
    from urllib.error import URLError
    from urllib.request import urlopen

    try:
        with urlopen("http://127.0.0.1:8765/api/report?days=1", timeout=2) as response:
            already_running = response.status == 200
    except (URLError, TimeoutError):
        already_running = False
    if already_running:
        webbrowser.open("http://127.0.0.1:8765/")
        return 0
    return main(["serve", "--open"])


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except (KeyboardInterrupt, EOFError):
        raise SystemExit(0) from None
