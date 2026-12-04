"""节次配置维护（管理员可改作息时间、增删节次）。"""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ScheduleSlot, TimeSlot

from .constants import DEFAULT_TIMESLOTS, MAX_PERIOD

# 节次配置是全局只读、被高频调用（每条排课序列化都会算课时）的字典数据，
# 这里做进程内缓存：保存时主动失效，另加 TTL 兜底（多进程部署时尽快一致）。
_TIMESLOTS_CACHE: list[dict[str, Any]] | None = None
_TIMESLOTS_CACHE_AT: float = 0.0
_TIMESLOTS_TTL: float = 30.0


def invalidate_timeslots_cache() -> None:
    """节次配置变化后调用（保存 / 重置）。"""
    global _TIMESLOTS_CACHE, _TIMESLOTS_CACHE_AT
    _TIMESLOTS_CACHE = None
    _TIMESLOTS_CACHE_AT = 0.0


def _serialize_timeslot(r: TimeSlot) -> dict[str, Any]:
    return {
        "period": r.period,
        "label": r.label or f"第{r.period}节",
        "start": r.start,
        "end": r.end,
        "section": r.section,
        "sort_order": r.sort_order,
    }


def _hhmm(v: str) -> int | None:
    try:
        h, m = str(v).split(":")
        return int(h) * 60 + int(m)
    except Exception:
        return None


def _normalize_timeslots(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """校验并整理节次配置：节次从 1 连续递增，时间格式合法且开始早于结束。"""
    if not items:
        raise ValueError("节次配置不能为空")
    out: list[dict[str, Any]] = []
    seen: set[int] = set()
    for idx, raw in enumerate(items):
        period = int(raw.get("period") or 0)
        if period <= 0:
            raise ValueError(f"第 {idx + 1} 行的节次序号无效")
        if period in seen:
            raise ValueError(f"节次 {period} 重复")
        seen.add(period)
        start = str(raw.get("start") or "").strip()
        end = str(raw.get("end") or "").strip()
        s, e = _hhmm(start), _hhmm(end)
        if s is None or e is None:
            raise ValueError(f"第{period}节 时间格式不正确（应为 HH:MM）")
        if e <= s:
            raise ValueError(f"第{period}节 结束时间应晚于开始时间")
        section = str(raw.get("section") or "").strip()
        if not section:
            section = "上午" if s < 12 * 60 else ("下午" if s < 18 * 60 else "晚上")
        out.append({
            "period": period,
            "label": str(raw.get("label") or f"第{period}节").strip(),
            "start": start,
            "end": end,
            "section": section,
            "sort_order": idx,
        })
    out.sort(key=lambda x: x["period"])
    if [x["period"] for x in out] != list(range(1, len(out) + 1)):
        raise ValueError("节次序号必须从 1 开始连续排列")
    return out


def ensure_default_timeslots(db: Session) -> list[dict[str, Any]]:
    """首次使用时写入默认作息时间。"""
    for i, item in enumerate(DEFAULT_TIMESLOTS):
        db.add(TimeSlot(**item, sort_order=i))
    db.commit()
    return [dict(item) for item in DEFAULT_TIMESLOTS]


def get_timeslots(db: Session) -> list[dict[str, Any]]:
    """读取节次配置；为空时自动初始化为默认值。命中缓存时不再查库。"""
    global _TIMESLOTS_CACHE, _TIMESLOTS_CACHE_AT
    if _TIMESLOTS_CACHE is not None and (time.monotonic() - _TIMESLOTS_CACHE_AT) < _TIMESLOTS_TTL:
        return _TIMESLOTS_CACHE
    rows = list(db.execute(select(TimeSlot).order_by(TimeSlot.period)).scalars().all())
    data = ensure_default_timeslots(db) if not rows else [_serialize_timeslot(r) for r in rows]
    _TIMESLOTS_CACHE = data
    _TIMESLOTS_CACHE_AT = time.monotonic()
    return _TIMESLOTS_CACHE


def period_credit(timeslots: list[dict[str, Any]], period: int) -> int:
    """单个节次对应的课时：第 1-6 节按 2 课时计，第 7 节及以后按 1 课时计。"""
    return 2 if 1 <= period <= 6 else 1


def slot_hours(timeslots: list[dict[str, Any]], slot) -> int:
    """单个排课跨多个节次的总课时（按节次时长累加）。"""
    end = slot.end_period or slot.start_period
    if end < slot.start_period:
        end = slot.start_period
    return sum(period_credit(timeslots, p) for p in range(slot.start_period, end + 1))


def max_period(db: Session) -> int:
    """当前配置下一天的最大节次。"""
    rows = get_timeslots(db)
    return max(r["period"] for r in rows) if rows else MAX_PERIOD


def save_timeslots(db: Session, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """覆盖保存节次配置。已有排课超出新节次范围时拒绝保存。"""
    normalized = _normalize_timeslots(items)
    top = normalized[-1]["period"]
    conflict = db.execute(
        select(ScheduleSlot).where(ScheduleSlot.end_period > top)
    ).scalars().first()
    if conflict:
        raise ValueError(
            f"已有排课占用到第 {conflict.end_period} 节，无法缩减到 {top} 节，请先调整相关排课"
        )
    for r in db.execute(select(TimeSlot)).scalars().all():
        db.delete(r)
    db.flush()
    for item in normalized:
        db.add(TimeSlot(**item))
    db.commit()
    invalidate_timeslots_cache()
    return get_timeslots(db)


def reset_timeslots(db: Session) -> list[dict[str, Any]]:
    return save_timeslots(db, DEFAULT_TIMESLOTS)
