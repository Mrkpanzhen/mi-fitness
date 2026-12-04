from __future__ import annotations

import json
import sqlite3
import threading
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from mi_fitness.exceptions import DataNotSharedError, DataOutOfSharedTimeScopeError
from mi_fitness.models import SleepData, StepData
from mi_fitness.studio import StudioServer
from mi_fitness.studio_store import (
    TZ,
    bind,
    day_detail,
    db_connect,
    demo_data,
    normalized,
    report,
    sync_from_xiaomi,
    upsert,
)


def test_sleep_keeps_report_day_and_previous_night_timestamp():
    day = date(2026, 12, 4)
    report_time = int(datetime(2026, 12, 4, tzinfo=TZ).timestamp())
    bedtime = int(datetime(2026, 12, 3, 23, 17, tzinfo=TZ).timestamp())
    row = normalized(
        "sleep",
        {
            "time": report_time * 1000,
            "total_duration": 450,
            "segment_details": [{"bedtime": bedtime}],
        },
    )
    assert row is not None
    assert row[:3] == ("sleep", day.isoformat(), 0)
    assert json.loads(row[3])["segment_details"][0]["bedtime"] == bedtime


def test_dedup_explicit_zero_missing_dates_and_read_only(tmp_path):
    path = tmp_path / "history.sqlite3"
    day = date(2026, 12, 4)
    stamp = int(datetime(2026, 12, 4, tzinfo=TZ).timestamp())
    with db_connect(path) as db:
        bind(db, 42)
        record = {"time": stamp, "steps": 0}
        assert upsert(db, "steps", [record], day, day) == 1
        assert upsert(db, "steps", [record], day, day) == 0
        assert upsert(db, "steps", [{**record, "steps": 200}], day, day) == 1
        assert upsert(db, "steps", [{"time": stamp, "steps": 300}], day, day) == 1
        assert upsert(db, "steps", [{"steps": 999}], day, day) == 0
        with pytest.raises(ValueError, match="已经绑定"):
            bind(db, 99)
    with db_connect(path, read_only=True) as db:
        data = report(db, 4, day)
        assert data["days"][-2] == {"day": "2026-12-03"}
        assert data["days"][-1]["avg_bpm"] is None
        assert day_detail(db, day)["steps"]["steps"] == 300
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("DELETE FROM recordings")


async def test_sync_only_selected_uid_and_keeps_shared_history(tmp_path, monkeypatch):
    from mi_fitness import MiHealthClient

    end = date(2026, 12, 4)
    path = tmp_path / "new.sqlite3"
    token = tmp_path / "fake-token.json"
    token.touch()
    with db_connect(path):
        pass
    calls = []

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        @staticmethod
        async def get_relatives():
            return [SimpleNamespace(relative_uid=10), SimpleNamespace(relative_uid=20)]

        def __getattr__(self, method):
            async def get(uid, day, *, days):
                calls.append(uid)
                if method not in ("get_steps", "get_sleep"):
                    raise DataNotSharedError("test")
                if day - timedelta(days=days - 1) < end - timedelta(days=1):
                    raise DataOutOfSharedTimeScopeError("test")
                instant = int(datetime.combine(day, datetime.min.time(), TZ).timestamp())
                if method == "get_steps":
                    return [StepData(time=instant, steps=0)]
                return [SleepData(time=instant, total_duration=432)]

            return get

    monkeypatch.setattr(MiHealthClient, "from_token", lambda fp: Client())
    result = await sync_from_xiaomi(path, token, 20, 4, end=end)
    assert set(result["metrics"]) == {"steps", "sleep"}
    assert len(result["warnings"]) == 9
    assert {w["reason"] for w in result["warnings"]} == {"未共享", "部分日期超出共享范围"}
    assert set(calls) == {20}
    with db_connect(path, read_only=True) as db:
        data = report(db, 4, end)
        assert data["days"][-1]["steps"] == 0
        assert data["days"][-1]["sleep_minutes"] == 432
    again = await sync_from_xiaomi(path, token, 20, 4, end=end)
    assert again["changes"] == 0


def test_local_server_assets_report_and_origin_guard(tmp_path):
    path = tmp_path / "demo.sqlite3"
    with db_connect(path) as db:
        demo_data(db)
    with StudioServer(path, True, 0) as server:
        url = f"http://{server.host_header}"
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with urlopen(url, timeout=5) as res:
                assert "frame-ancestors 'none'" in res.headers["Content-Security-Policy"]
                assert "脉间" in res.read().decode()
            with urlopen(url + "/studio.js", timeout=5) as res:
                assert b"drawChart" in res.read()
            with urlopen(url + "/api/report?days=30", timeout=5) as res:
                data = json.load(res)
                assert data["demo"]
                assert len(data["days"]) == 30
                assert data["days"][-1]["steps"] == 8426
            with pytest.raises(HTTPError) as rejected:
                urlopen(
                    Request(
                        url + "/api/sync", data=b"{}", headers={"Origin": "https://example.test"}
                    ),
                    timeout=5,
                )
            assert rejected.value.code == 403
        finally:
            server.shutdown()
            worker.join(5)


def test_desktop_server_requires_a_private_launch_session(tmp_path):
    from http.cookiejar import CookieJar
    from urllib.request import HTTPCookieProcessor, build_opener

    database = tmp_path / "demo.sqlite3"
    with db_connect(database) as db:
        demo_data(db)
    with StudioServer(database, True, 0, desktop_key="temporary-test-key") as server:
        url = f"http://{server.host_header}"
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with pytest.raises(HTTPError) as rejected:
                urlopen(url + "/api/report", timeout=5)
            assert rejected.value.code == 403
            with pytest.raises(HTTPError) as rejected:
                urlopen(url + "/?desktop=incorrect", timeout=5)
            assert rejected.value.code == 403
            opener = build_opener(HTTPCookieProcessor(CookieJar()))
            with opener.open(url + "/?desktop=temporary-test-key", timeout=5) as response:
                cookie = response.headers.get("Set-Cookie", "")
                assert "SameSite=Strict" in cookie
                assert "HttpOnly" in cookie
            with opener.open(url + "/api/report", timeout=5) as response:
                assert json.load(response)["demo"] is True
        finally:
            server.shutdown()
            worker.join(5)


def test_desktop_bridge_never_selects_for_owner(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from mi_fitness import MiHealthClient
    from mi_fitness.studio import load_config
    from mi_fitness.studio_desktop import AccountBridge

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        @staticmethod
        async def get_relatives():
            return [
                SimpleNamespace(relative_uid=10, relative_note="test one"),
                SimpleNamespace(relative_uid=20, relative_note="test two"),
            ]

    monkeypatch.setattr(MiHealthClient, "from_token", lambda path: Client())
    database = tmp_path / "health.sqlite3"
    token = tmp_path / "fake.json"
    token.write_text("{}", encoding="utf-8")
    origin = "http://127.0.0.1:9999"
    bridge = AccountBridge(database, origin, False)
    monkeypatch.setattr(bridge, "_trusted", lambda: True)
    import asyncio

    asyncio.run(bridge._read_members(token))
    assert bridge.account_state()["phase"] == "choose"
    assert load_config(database) == {}
    assert bridge.confirm_owner("30")["ok"] is False
    assert load_config(database) == {}
    assert bridge.confirm_owner("20")["ok"] is True
    assert load_config(database)["uid"] == 20
    owner = AccountBridge(database, origin, True)
    assert owner.confirm_owner("20")["ok"] is False
