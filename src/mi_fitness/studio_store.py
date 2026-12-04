"""Private, local history for Mi Fitness Studio."""

from __future__ import annotations

import asyncio
import json
import math
import os
import random
import sqlite3
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

TZ = timezone(timedelta(hours=8))
DAILY = ("sleep", "steps", "heart_rate", "spo2", "calories", "valid_stand", "intensity")
EVENTS = ("weight", "blood_pressure")
KEYS = DAILY + EVENTS
METHODS = dict(
    zip(
        KEYS,
        (
            "get_sleep",
            "get_steps",
            "get_heart_rate",
            "get_spo2_history",
            "get_calories_history",
            "get_valid_stand_history",
            "get_intensity_history",
            "get_weight_history",
            "get_blood_pressure_history",
        ),
        strict=True,
    )
)
SCHEMA = """
CREATE TABLE IF NOT EXISTS recordings (
  metric TEXT NOT NULL, day TEXT NOT NULL, recorded_at INTEGER NOT NULL,
  payload TEXT NOT NULL CHECK(json_valid(payload)),
  PRIMARY KEY(metric, day, recorded_at)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS studio_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE VIEW IF NOT EXISTS daily_metrics AS
SELECT day,
  max(CASE WHEN metric='sleep' THEN json_extract(payload, '$.total_duration') END) sleep_minutes,
  max(CASE WHEN metric='sleep' THEN json_extract(payload, '$.sleep_score') END) sleep_score,
  max(CASE WHEN metric='sleep' THEN json_extract(payload, '$.sleep_deep_duration') END) deep_minutes,
  max(CASE WHEN metric='sleep' THEN json_extract(payload, '$.sleep_light_duration') END) light_minutes,
  max(CASE WHEN metric='sleep' THEN json_extract(payload, '$.sleep_rem_duration') END) rem_minutes,
  max(CASE WHEN metric='sleep' THEN json_extract(payload, '$.sleep_awake_duration') END) awake_minutes,
  max(CASE WHEN metric='steps' THEN json_extract(payload, '$.steps') END) steps,
  max(CASE WHEN metric='steps' THEN json_extract(payload, '$.goal') END) step_goal,
  max(CASE WHEN metric='steps' THEN json_extract(payload, '$.distance') END) distance_m,
  max(CASE WHEN metric='heart_rate' THEN json_extract(payload, '$.avg_hr') END) avg_bpm,
  max(CASE WHEN metric='heart_rate' THEN json_extract(payload, '$.avg_rhr') END) resting_bpm,
  max(CASE WHEN metric='heart_rate' THEN json_extract(payload, '$.max_hr') END) max_bpm,
  max(CASE WHEN metric='heart_rate' THEN json_extract(payload, '$.min_hr') END) min_bpm,
  max(CASE WHEN metric='spo2' THEN json_extract(payload, '$.avg_spo2') END) avg_spo2,
  max(CASE WHEN metric='calories' THEN json_extract(payload, '$.calories') END) activity_kcal,
  max(CASE WHEN metric='valid_stand' THEN json_extract(payload, '$.count') END) stand_count,
  max(CASE WHEN metric='intensity' THEN json_extract(payload, '$.duration') END) active_minutes
FROM recordings
WHERE recorded_at=0 GROUP BY day;
CREATE VIEW IF NOT EXISTS measurement_events AS
SELECT day, recorded_at AS unix_seconds, metric,
  json_extract(payload, '$.weight') AS weight_kg,
  json_extract(payload, '$.systolic') AS systolic_mmhg,
  json_extract(payload, '$.diastolic') AS diastolic_mmhg,
  json_extract(payload, '$.pulse') AS pulse_bpm
FROM recordings WHERE recorded_at>0;
"""
UPSERT = """
INSERT INTO recordings(metric, day, recorded_at, payload) VALUES (?, ?, ?, ?)
ON CONFLICT(metric, day, recorded_at) DO UPDATE SET payload=excluded.payload
WHERE recordings.payload <> excluded.payload
"""
POSITIVE = {
    "sleep": ("total_duration", "sleep_score"),
    "heart_rate": ("avg_hr", "avg_rhr", "min_hr", "max_hr"),
    "steps": ("goal",),
    "spo2": ("avg_spo2", "max_spo2", "min_spo2"),
    "weight": ("weight", "bmi"),
    "blood_pressure": ("systolic", "diastolic", "pulse"),
}


def today() -> date:
    return datetime.now(TZ).date()


def default_db() -> Path:
    folder = os.getenv("LOCALAPPDATA") if os.name == "nt" else os.getenv("XDG_DATA_HOME")
    root = Path(folder) if folder else Path.home() / ".local" / "share"
    return root / "MiHealthStudio" / "health.sqlite3"


@contextmanager
def db_connect(path: Path, *, read_only: bool = False):
    if read_only:
        connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
        connection.execute("PRAGMA query_only=ON")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path, timeout=10)
        connection.execute("PRAGMA journal_mode=WAL")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, 1):
            connection.close()
            raise RuntimeError("数据库由更新的版本创建。")
        if version == 0:
            connection.executescript(SCHEMA + "PRAGMA user_version=1;")
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def metadata(db: sqlite3.Connection) -> dict[str, str]:
    return dict(db.execute("SELECT key,value FROM studio_meta"))


def meta_set(db: sqlite3.Connection, key: str, value: str) -> None:
    db.execute("INSERT OR REPLACE INTO studio_meta VALUES (?,?)", (key, value))


def bind(db: sqlite3.Connection, uid: int) -> None:
    if uid <= 0:
        raise ValueError("请输入本人的有效共享 UID。")
    db.execute("INSERT OR IGNORE INTO studio_meta VALUES ('source', ?)", (f"uid:{uid}",))
    if metadata(db).get("source") != f"uid:{uid}":
        raise ValueError("此数据库已经绑定其他来源。请改用新的数据库，不混入不同人的记录。")


def stamp(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    value = int(value)
    if value > 10_000_000_000:
        value //= 1_000
    return value if 946684800 <= value <= 7258118400 else None  # 2000–2200


def normalized(metric: str, item: dict[str, Any]):
    instant = stamp(item.get("time"))
    if instant is None or metric not in KEYS:
        return None
    # Daily sleep keeps the SDK's report-day key, not the previous evening's bedtime.
    day = datetime.fromtimestamp(instant, TZ).date().isoformat()
    payload = item.copy()
    for key in POSITIVE.get(metric, ()):
        if payload.get(key) == 0:
            payload.pop(key)
    return (
        metric,
        day,
        instant if metric in EVENTS else 0,
        json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False),
    )


def upsert(db: sqlite3.Connection, metric: str, items, start: date, end: date) -> int:
    rows = []
    for item in items:
        row = normalized(metric, item)
        if row and start.isoformat() <= row[1] <= end.isoformat():
            rows.append(row)
    prior = db.total_changes
    db.executemany(UPSERT, rows)
    return db.total_changes - prior


def report(db: sqlite3.Connection, days: int, end: date) -> dict[str, Any]:
    if not 1 <= days <= 365:
        raise ValueError("天数应为 1–365。")
    start = end - timedelta(days=days - 1)
    low, high = start.isoformat(), end.isoformat()
    daily = {
        r["day"]: dict(r)
        for r in db.execute(
            "SELECT * FROM daily_metrics WHERE day BETWEEN ? AND ? ORDER BY day", (low, high)
        )
    }
    meta = metadata(db)
    return {
        "timezone": "UTC+08:00",
        "from": low,
        "through": high,
        "demo": meta.get("source") == "demo",
        "connected": meta.get("source", "").startswith("uid:"),
        "last_sync": meta.get("last_sync"),
        "sync_warnings": json.loads(meta.get("sync_warnings", "[]")),
        "days": [
            daily.get(day := (start + timedelta(days=i)).isoformat(), {"day": day})
            for i in range(days)
        ],
        "measurements": [
            dict(row)
            for row in db.execute(
                "SELECT * FROM measurement_events WHERE day BETWEEN ? AND ? ORDER BY unix_seconds",
                (low, high),
            )
        ],
    }


def day_detail(db: sqlite3.Connection, day: date) -> dict[str, Any]:
    result = {}
    for row in db.execute(
        "SELECT metric,payload FROM recordings WHERE day=? AND recorded_at=0", (day.isoformat(),)
    ):
        result[row["metric"]] = json.loads(row["payload"])
    return result


def demo_data(db: sqlite3.Connection, end: date | None = None) -> None:
    end = end or today()
    db.execute("INSERT OR IGNORE INTO studio_meta VALUES ('source','demo')")
    if metadata(db).get("source") != "demo":
        raise ValueError("演示数据不可写入你的真实数据库。")
    rng = random.Random(8124)
    start = end - timedelta(days=95)
    for i in range(96):
        day = start + timedelta(days=i)
        instant = int(datetime.combine(day, time(), TZ).timestamp())
        sleep, steps, bpm = rng.randint(365, 515), rng.randint(3900, 11900), rng.randint(62, 77)
        if day == end:
            sleep, steps, bpm = 462, 8426, 68
        if i % 13 != 3:
            upsert(
                db,
                "sleep",
                [
                    {
                        "time": instant,
                        "total_duration": sleep,
                        "sleep_score": 84,
                        "sleep_deep_duration": sleep // 5,
                        "sleep_light_duration": sleep * 3 // 5,
                        "sleep_rem_duration": sleep - sleep // 5 - sleep * 3 // 5,
                        "sleep_awake_duration": 19,
                        "segment_details": [
                            {
                                "bedtime": instant - 3600,
                                "wake_up_time": instant - 3600 + (sleep + 19) * 60,
                                "duration": sleep,
                            }
                        ],
                    }
                ],
                day,
                day,
            )
        if i % 19 != 6:
            upsert(
                db,
                "steps",
                [{"time": instant, "steps": steps, "goal": 8000, "distance": int(steps * 0.71)}],
                day,
                day,
            )
        upsert(
            db,
            "heart_rate",
            [
                {
                    "time": instant,
                    "avg_hr": bpm,
                    "avg_rhr": bpm - 8,
                    "max_hr": bpm + 57,
                    "min_hr": bpm - 16,
                }
            ],
            day,
            day,
        )
    meta_set(db, "last_sync", datetime.now(UTC).isoformat())


async def sync_from_xiaomi(
    path: Path, token: Path, uid: int, days: int, *, end: date | None = None
) -> dict[str, Any]:
    from httpx import HTTPError

    from mi_fitness import MiHealthClient
    from mi_fitness.exceptions import (
        APIError,
        AuthError,
        DataNotSharedError,
        DataOutOfSharedTimeScopeError,
        FamilyMemberNotFoundError,
    )

    if not 1 <= days <= 365 or uid <= 0:
        raise ValueError("请选择本人共享 UID，且天数须为 1–365。")
    if not await asyncio.to_thread(token.is_file):
        raise ValueError("找不到本机小米登录凭证。请先在终端扫码登录。")
    with db_connect(path, read_only=True) as db:
        if metadata(db).get("source") not in (None, f"uid:{uid}"):
            raise ValueError("数据库已绑定其他来源。")
    through = end or today()
    start = through - timedelta(days=days - 1)
    done: dict[str, int] = {}
    warnings: list[dict[str, str]] = []
    async with MiHealthClient.from_token(token) as client:
        members = await client.get_relatives()
        if uid not in {m.relative_uid for m in members}:
            raise ValueError("此 UID 不在登录账号的共享名单里。")
        # No guessing/lateral import: all calls are for the one specified account.
        for metric, method in METHODS.items():
            records = []
            # Daily records are queried in bounded windows; sparse raw measurements use
            # smaller windows so multiple same-day readings are not collapsed by this app.
            cursor = through
            try:
                while cursor >= start:
                    count = min(7 if metric in EVENTS else 30, (cursor - start).days + 1)
                    while True:
                        try:
                            result = await getattr(client, method)(uid, cursor, days=count)
                            break
                        except DataOutOfSharedTimeScopeError:
                            if count == 1:
                                raise
                            count = max(1, count // 2)
                    records.extend(
                        model.model_dump(mode="json", exclude_unset=True) for model in result
                    )
                    cursor -= timedelta(days=count)
            except (AuthError, FamilyMemberNotFoundError):
                raise
            except DataOutOfSharedTimeScopeError:
                warnings.append({"metric": metric, "reason": "部分日期超出共享范围"})
            except DataNotSharedError:
                warnings.append({"metric": metric, "reason": "未共享"})
            except (APIError, HTTPError, ValueError, RuntimeError, OSError) as error:
                warnings.append({"metric": metric, "reason": type(error).__name__})
            if records or not any(w["metric"] == metric for w in warnings):
                with db_connect(path) as db:
                    bind(db, uid)
                    done[metric] = upsert(db, metric, records, start, through)
    with db_connect(path) as db:
        meta_set(db, "sync_warnings", json.dumps(warnings, ensure_ascii=False))
        if done:
            meta_set(db, "last_sync", datetime.now(UTC).isoformat())
    return {"changes": sum(done.values()), "metrics": list(done), "warnings": warnings}
