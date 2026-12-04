"""周次位图工具：表达「第01-02, 04-09周」这类不连续周次，并提供重叠判断。

位图串的第 i 位表示第 i 周是否上课；同时兼容旧的
「起始周 / 结束周 + 单双周」写法（无位图时自动展开）。
"""

from __future__ import annotations

from typing import Any

from app.models import ScheduleSlot

from .constants import DEFAULT_TOTAL_WEEKS


def weeks_from_pattern(pattern: str) -> list[int]:
    return [i + 1 for i, c in enumerate(pattern or "") if c == "1"]


def slot_week_count(slot: Any) -> int:
    """一条排课占用的周数：优先按周次位图；位图缺失（旧数据）时按起止周估算，至少 1 周。

    课时统计（已排课时数、总课时拦截）统一用本口径，避免旧数据被计成 0 课时。
    """
    weeks = weeks_from_pattern(getattr(slot, "week_pattern", None) or "")
    if weeks:
        return len(weeks)
    start = int(getattr(slot, "start_week", None) or 1)
    end = int(getattr(slot, "end_week", None) or start)
    return max(1, end - start + 1)


def pattern_from_range(
    start: int, end: int, week_type: str = "全部", total: int = DEFAULT_TOTAL_WEEKS
) -> str:
    bits = ["0"] * max(total, 1)
    for w in range(max(int(start or 1), 1), min(int(end or total), total) + 1):
        if week_type == "单周" and w % 2 == 0:
            continue
        if week_type == "双周" and w % 2 == 1:
            continue
        bits[w - 1] = "1"
    return "".join(bits)


def week_set(item: dict, total: int = DEFAULT_TOTAL_WEEKS) -> set[int]:
    """把一条安排（位图或起始周/结束周）展开成周次集合。"""
    pattern = item.get("week_pattern") or ""
    if pattern:
        return set(weeks_from_pattern(pattern))
    start = int(item.get("start_week") or 1)
    end = int(item.get("end_week") or total)
    wt = item.get("week_type") or "全部"
    out: set[int] = set()
    for w in range(max(start, 1), min(end, total) + 1):
        if wt == "单周" and w % 2 == 0:
            continue
        if wt == "双周" and w % 2 == 1:
            continue
        out.add(w)
    return out


def with_weeks(item: dict, total: int = DEFAULT_TOTAL_WEEKS) -> dict:
    """补齐周次信息：统一带上 week_weeks 集合供冲突检测使用。"""
    d = dict(item)
    d.setdefault("start_week", 1)
    d.setdefault("end_week", total)
    d.setdefault("week_type", "全部")
    d.setdefault("week_pattern", "")
    d["week_weeks"] = week_set(d, total)
    return d


def normalize_slot_weeks(payload: dict, total: int = DEFAULT_TOTAL_WEEKS) -> dict:
    """保存排课时同步 week_pattern 与 start_week / end_week。"""
    pattern = (payload.get("week_pattern") or "").strip()
    if pattern:
        weeks = weeks_from_pattern(pattern)
        payload["week_pattern"] = pattern
        payload["start_week"] = min(weeks) if weeks else 1
        payload["end_week"] = max(weeks) if weeks else 1
        payload["week_type"] = payload.get("week_type") or "全部"
    else:
        payload["week_pattern"] = pattern_from_range(
            payload.get("start_week") or 1,
            payload.get("end_week") or total,
            payload.get("week_type") or "全部",
            total,
        )
    return payload


def weeks_text_from_pattern(pattern: str) -> str:
    """把周次位图转成人可读文本：第01-02, 04-09周。"""
    weeks = weeks_from_pattern(pattern)
    if not weeks:
        return ""
    segs: list[list[int]] = []
    for w in weeks:
        if segs and w == segs[-1][-1] + 1:
            segs[-1].append(w)
        else:
            segs.append([w])
    parts = []
    for seg in segs:
        parts.append(f"{seg[0]:02d}" if len(seg) == 1 else f"{seg[0]:02d}-{seg[-1]:02d}")
    return "第" + ", ".join(parts) + "周"


def weeks_overlap(a: dict, b: dict) -> bool:
    """周次是否重叠：优先用周次位图，缺失时退回起始周/结束周 + 单双周。"""
    sa = a.get("week_weeks")
    sb = b.get("week_weeks")
    if sa is None:
        sa = week_set(a)
    if sb is None:
        sb = week_set(b)
    return bool(sa & sb)


def time_overlap(a: dict, b: dict) -> bool:
    """星期 + 节次 + 周次三段都重叠才算时间冲突。"""
    if a["day_of_week"] != b["day_of_week"]:
        return False
    if a["start_period"] > b["end_period"] or b["start_period"] > a["end_period"]:
        return False
    return weeks_overlap(a, b)


def slot_brief(o: ScheduleSlot) -> dict[str, Any]:
    """排课记录的冲突检测摘要（只保留判断需要的字段）。"""
    return {
        "day_of_week": o.day_of_week,
        "start_period": o.start_period,
        "end_period": o.end_period,
        "start_week": o.start_week,
        "end_week": o.end_week,
        "week_type": o.week_type,
        "week_pattern": getattr(o, "week_pattern", "") or "",
        "class_id": getattr(o, "class_id", None),
    }


def weeks_text(o: ScheduleSlot) -> str:
    """优先用周次位图，兼容旧的起始周/结束周写法。"""
    if getattr(o, "week_pattern", ""):
        return weeks_text_from_pattern(o.week_pattern)
    wt = o.week_type or "全部"
    tail = {"全部": "周", "单周": "(单周)", "双周": "(双周)"}.get(wt, "周")
    if o.start_week == o.end_week:
        return f"第{o.start_week}{tail}"
    return f"{o.start_week}-{o.end_week}{tail}"
