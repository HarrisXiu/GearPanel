"""按设备保存最近一次观测到的充电结束时间；不根据电量变化猜测充电。"""
from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile

from device_io import named_lock
from paths import ROOT

HISTORY_PATH = os.path.join(ROOT, "charge-history.json")


def _timestamp(value):
    return (type(value) in (int, float) and math.isfinite(value) and value > 0)


def _load(path):
    try:
        with open(path, encoding="utf-8") as stream:
            data = json.load(stream)
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError("充电记录格式错误")
    records = {}
    for key, record in data.items():
        if (isinstance(record, dict) and type(record.get("charging")) is bool
                and _timestamp(record.get("observed_at"))
                and (record.get("ended_at") is None or _timestamp(record["ended_at"]))):
            records[key] = record
    return records


def _save(path, records):
    fd, temporary = tempfile.mkstemp(prefix=".charge-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(records, stream, ensure_ascii=False, indent=2, allow_nan=False)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def update(readings, path=None):
    """新鲜且明确的充电状态才参与转换；扫描乱序时保留较新的观测。

    面板与托盘每次在同一命名锁下重新读取、合并、原子保存，避免互相覆盖。
    返回错误文字供调用者展示，记录故障不影响电量读取。
    """
    path = os.path.abspath(path or HISTORY_PATH)
    digest = hashlib.sha256(os.path.normcase(path).encode()).hexdigest()[:24]
    try:
        with named_lock(f"Local\\BatteryMonitor-Charge-{digest}"):
            records = _load(path)
            changed = False
            for r in readings:
                record = records.get(r.key)
                if (r.ok and not r.stale and type(r.charging) is bool and _timestamp(r.ts)
                        and (record is None or r.ts > record["observed_at"])):
                    end = record.get("ended_at") if record else None
                    if record and record["charging"] and not r.charging:
                        end = r.ts
                    record = {"charging": r.charging, "observed_at": r.ts, "ended_at": end}
                    records[r.key] = record
                    changed = True
                r.last_charge_end = record.get("ended_at") if record else None
            if changed:
                _save(path, records)
        return ""
    except (OSError, ValueError) as exc:
        for r in readings:
            r.charge_history_error = f"充电记录不可用：{exc}"
        return f"充电记录不可用：{exc}"
