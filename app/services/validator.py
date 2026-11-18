import math
import json
import re
from datetime import datetime, time
from decimal import Decimal, ROUND_HALF_UP

from app.config import COLUMN_ALIASES


def text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def minutes(value):
    if isinstance(value, (datetime, time)):
        return value.hour * 60 + value.minute
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(value) or not 0 <= value < 1:
            raise ValueError("Excel 时间小数必须在 0（含）到 1（不含）之间")
        return int((Decimal(str(value)) * 1440).quantize(Decimal("1"), rounding=ROUND_HALF_UP)) % 1440
    value = text(value)
    if not re.fullmatch(r"\d{1,2}:\d{2}", value):
        raise ValueError("时间格式应为 HH:MM，请修正单元格")
    h, m = map(int, value.split(":"))
    if h > 23 or m > 59:
        raise ValueError("时间超出 00:00–23:59，请修正单元格")
    return h * 60 + m


def integer(value):
    number = float(value)
    if not math.isfinite(number) or not number.is_integer() or number < 0:
        raise ValueError("应为非负整数，请修正单元格")
    return int(number)


def coordinate(value, bound):
    number = float(value)
    if not math.isfinite(number) or not -bound <= number <= bound:
        raise ValueError("坐标超出合法范围，请修正单元格")
    return number


def validate(kind, raw_rows, mapping, progress=lambda _: None, existing=(), existing_trips=()):
    rows, issues, seen = [], [], set(existing)
    required = {"name", "shift_start", "shift_end", "start_address"} if kind == "drivers" else {"name", "duration_min"}
    for done, (line, raw) in enumerate(raw_rows, 1):
        row, custom = {}, {}

        def issue(level, field, message):
            issues.append({"row": line, "level": level, "field": field, "message": message})

        for field, source in mapping.items():
            value = raw.get(source)
            if field == "notes2":
                sources = [col for alias in COLUMN_ALIASES[kind][field] for col in raw
                           if col.casefold() == alias.casefold()]
                # ADR-007: automatic primary mapping takes the first nonempty alias;
                # an explicit selection of a different source remains an override.
                if sources and source == sources[0]:
                    value = next((raw[col] for col in sources if text(raw[col])), None)
            if text(value) == "":
                if field in required:
                    issue("blocker", field, "必填值缺失，请填写或修改列映射")
                continue
            try:
                if field.startswith("custom:"):
                    custom[field[7:]] = text(value)
                elif field in ("shift_start", "shift_end", "tw_start", "tw_end", "break_start", "break_end"):
                    row[field] = minutes(value)
                elif field in ("capacity", "duration_min", "load"):
                    row[field] = integer(value)
                elif field in ("lat", "start_lat", "lng", "start_lng", "end_lat", "end_lng"):
                    row[field] = coordinate(value, 90 if field.endswith("lat") else 180)
                elif field in ('speed_kmh', 'driving_speed_ratio'):
                    speed = float(value) * (40 if field == 'driving_speed_ratio' else 1)
                    if not math.isfinite(speed) or not 0 < speed <= 150:
                        raise ValueError('速度应在 0–150km/h；Driving Speed 按 40km/h 的倍率解释')
                    row['speed_kmh'] = speed
                elif field == "types":
                    row[field] = ", ".join(part.strip() for part in text(value).split(",") if part.strip())
                else:
                    row[field] = text(value)
            except (ValueError, TypeError, OverflowError) as exc:
                issue("blocker", field, str(exc))
        for field in required - mapping.keys():
            issue("blocker", field, "未映射必填列，请选择源列")
        if row.get("name") in seen:
            issue("blocker" if kind == "drivers" else "warning", "name", "名称重复，请检查源表或已有数据")
        seen.add(row.get("name"))
        if kind == "visits":
            if row.get("duration_min") == 0:
                issue("blocker", "duration_min", "服务时长必须大于 0，请修正单元格")
            if row.get("tw_start") is not None and row.get("tw_end") is not None and row["tw_start"] > row["tw_end"]:
                issue("blocker", "tw_end", "时间窗起点晚于终点，请修正时间窗")
            has_coords = row.get("lat") is not None and row.get("lng") is not None
            if not has_coords:
                issue("warning" if row.get("address") else "blocker", "lat/lng",
                      "坐标缺失，请在停点编辑中补齐；第一版不提供地理编码" if row.get("address") else "坐标和地址均缺失，请补齐")
            row.update(custom_notes=custom, geocode_state="ok" if has_coords else "pending",
                       location_name=row.get("address", ""))
        else:
            begin, end = row.pop('break_start', None), row.pop('break_end', None)
            if begin is not None or end is not None:
                if begin is None or end is None or end <= begin:
                    issue('blocker', 'breaks', '请填写完整且结束晚于开始的休息时间')
                else:
                    row['breaks'] = json.dumps([{'start':begin, 'end':end}])
            if row.get('end_address') and row['end_address'] != row.get('start_address') and row.get('end_lat') is None:
                issue('warning', 'end_address', '终点不同于起点，请在司机编辑中补终点坐标后求解')
            name = row.get("name", "")
            row["person_key"] = name[:-2] if name.endswith("-2") else name
            row["trip_seq"] = 2 if name.endswith("-2") else 1
        rows.append(row)
        progress(done)
    if kind == "drivers":
        known = list(existing_trips)
        for (line, _), row in zip(raw_rows, rows):
            if "shift_start" not in row or "shift_end" not in row:
                continue
            start, end = row["shift_start"], row["shift_end"]
            end += 1440 if end < start else 0
            for other in known:
                if other.get("person_key") != row["person_key"]:
                    continue
                other_start, other_end = other["shift_start"], other["shift_end"]
                other_end += 1440 if other_end < other_start else 0
                if max(start, other_start) < min(end, other_end):
                    issues.append({"row": line, "level": "warning", "field": "shift_start/shift_end",
                                   "message": f"同人趟次 {other['name']} 与 {row['name']} 班次重叠，请复核班次；当前不阻断导入"})
            known.append(row)
    # ADR-007: solver-stage validation must use actual departure-to-return occupancy;
    # shift availability overlap is only an import warning.
    return rows, issues
