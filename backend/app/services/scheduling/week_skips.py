"""校历周次顺延：假期不计入教学周次，后续周次整体后移。

管理员在「学年学期与校历」页的「周次维护」弹窗里，把某段假期
（如国庆 2026-10-01 ~ 10-07）声明为「顺延区间」：区间内的日期不占用任何
教学周，教学周 = 开学周一起，每 7 个「非顺延」天为一周，跨假期的前后日期
拼成同一周（如第 4 周 = 09-28~09-30 + 10-08~10-11），学期结束日期也随之顺延。

未声明任何区间时，周次仍按自然周计算（开学周一起每 7 个自然日一周），
与历史口径完全一致——`walk_weeks` 在无顺延区间时的输出就是原来的公式。
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Holiday, Semester

# 单个顺延区间最长跨度：防止手滑选错年份把整个学期吞掉
MAX_SKIP_SPAN_DAYS = 60


def parse_skips(raw: str | None) -> list[dict[str, str]]:
    """把 `semesters.week_skips` 的 JSON 文本解析成区间列表。

    空串 / 坏数据一律返回空列表（= 不顺延，按自然周口径），绝不让坏数据炸掉校历。
    """
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    out: list[dict[str, str]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        try:
            s = date.fromisoformat(str(item.get("start") or ""))
            e = date.fromisoformat(str(item.get("end") or ""))
        except ValueError:
            continue
        if s > e:
            s, e = e, s
        out.append({"start": s.isoformat(), "end": e.isoformat(),
                    "name": str(item.get("name") or "")})
    return out


def normalize_skips(skips: list[dict[str, Any]] | None) -> list[dict[str, str]]:
    """校验并规范化前端提交的顺延区间：排序 + 合并重叠/相接区间。

    非法输入直接抛 ValueError（接口层转 400），与「坏数据静默忽略」的读取口径不同——
    保存时要让管理员当场看到错误，而不是存进去一个被悄悄改过的结果。
    """
    items: list[tuple[date, date, str]] = []
    for item in skips or []:
        if not isinstance(item, dict):
            raise ValueError("顺延区间格式不正确")
        try:
            s = date.fromisoformat(str(item.get("start") or ""))
            e = date.fromisoformat(str(item.get("end") or ""))
        except ValueError:
            raise ValueError(f"顺延区间日期不合法：{item.get('start')} ~ {item.get('end')}")
        if s > e:
            s, e = e, s
        if (e - s).days + 1 > MAX_SKIP_SPAN_DAYS:
            raise ValueError(f"顺延区间最长 {MAX_SKIP_SPAN_DAYS} 天，请检查 {s} ~ {e}")
        items.append((s, e, str(item.get("name") or "").strip()))
    items.sort(key=lambda x: x[0])
    merged: list[dict[str, str]] = []
    for s, e, name in items:
        if merged:
            prev = merged[-1]
            ps, pe = date.fromisoformat(prev["start"]), date.fromisoformat(prev["end"])
            if s <= pe + timedelta(days=1):
                if e > pe:
                    prev["end"] = e.isoformat()
                if name and prev["name"] and name not in prev["name"]:
                    prev["name"] = f"{prev['name']}等"
                elif name and not prev["name"]:
                    prev["name"] = name
                continue
        merged.append({"start": s.isoformat(), "end": e.isoformat(), "name": name})
    return merged


def skipped_dates(skips: list[dict[str, str]]) -> set[str]:
    """顺延区间展开成 ISO 日期集合。"""
    out: set[str] = set()
    for item in skips:
        d = date.fromisoformat(item["start"])
        end = date.fromisoformat(item["end"])
        while d <= end:
            out.add(d.isoformat())
            d += timedelta(days=1)
    return out


def walk_weeks(
    start_date: str, weeks: int, skips: list[dict[str, str]] | None = None
) -> tuple[dict[str, int], dict[int, list[date]], date]:
    """顺延口径下的周次推进。

    从开学那周的周一起逐天推进，每 7 个「非顺延」天记为一周：
    - 返回 `{iso日期: 周次}`（仅学期内日期）、`{周次: 该周的 7 个日期}`、学期最后一天。
    - 无顺延区间时输出与原「自然周」公式完全一致（第 w 周 = 开学周一 + 7(w-1) 天起 7 天）。
    """
    try:
        first = date.fromisoformat(start_date)
    except (TypeError, ValueError):
        first = date.today()
    base = first - timedelta(days=first.weekday())
    total = max(int(weeks or 1), 1)
    blocked = skipped_dates(skips or [])

    week_of: dict[str, int] = {}
    week_days: dict[int, list[date]] = {}
    pos = 0
    d = base
    # 兜底上限：即便顺延区间异常巨大也不会死循环
    horizon = base + timedelta(weeks=total + 4, days=MAX_SKIP_SPAN_DAYS)
    term_last = base + timedelta(weeks=total - 1, days=6)
    while d <= horizon:
        if d.isoformat() not in blocked:
            pos += 1
            w = (pos - 1) // 7 + 1
            week_of[d.isoformat()] = w
            week_days.setdefault(w, []).append(d)
            if pos >= 7 * total:
                term_last = d
                break
        d += timedelta(days=1)
    return week_of, week_days, term_last


def current_week(start_date: str, skips: list[dict[str, str]] | None = None) -> int:
    """今天在顺延口径下是第几教学周（开学日期为空返回 0，今天早于开学返回 0）。"""
    if not start_date:
        return 0
    try:
        base = date.fromisoformat(start_date)
    except (TypeError, ValueError):
        return 0
    base -= timedelta(days=base.weekday())
    today = date.today()
    if today < base:
        return 0
    blocked = skipped_dates(skips or [])
    n = 0
    d = base
    while d <= today:
        if d.isoformat() not in blocked:
            n += 1
        d += timedelta(days=1)
    return (n - 1) // 7 + 1


def holiday_candidates(
    db: Session, start_date: str, weeks: int
) -> list[dict[str, str]]:
    """从节假日表找出学期范围内的「法定假日」连续段，作为可勾选的顺延候选。

    调休上班日不算（那是补班、要上课）；跨周末断开的假日段不强行合并
    （如 10-01~10-07 在 2026 年是自然连续的，直接成段）。
    """
    try:
        base = date.fromisoformat(start_date)
        base -= timedelta(days=base.weekday())
    except (TypeError, ValueError):
        return []
    _, _, term_last = walk_weeks(start_date, weeks)
    holidays = {
        h.day: h
        for h in db.execute(select(Holiday)).scalars().all()
        if h.kind == "法定假日"
    }
    days = sorted(
        date.fromisoformat(day)
        for day in holidays
        if base <= date.fromisoformat(day) <= term_last
    )
    out: list[dict[str, str]] = []
    for d in days:
        name = (holidays[d.isoformat()].name or "") or "法定假日"
        if out and (d - date.fromisoformat(out[-1]["end"])).days == 1:
            out[-1]["end"] = d.isoformat()
            out[-1]["days"] = str(int(out[-1]["days"]) + 1)
            continue
        out.append({"start": d.isoformat(), "end": d.isoformat(), "name": name, "days": "1"})
    return out


def preview_rows(
    start_date: str, weeks: int, skips: list[dict[str, str]] | None
) -> list[dict[str, Any]]:
    """顺延前后的周次对照表：每行 {week, current_start, current_end, new_start, new_end}。"""
    _, naive_days, _ = walk_weeks(start_date, weeks)
    _, skip_days, _ = walk_weeks(start_date, weeks, skips)
    rows: list[dict[str, Any]] = []
    for w in range(1, max(int(weeks or 1), 1) + 1):
        nd = naive_days.get(w) or []
        sd = skip_days.get(w) or []
        rows.append({
            "week": w,
            "current_start": nd[0].isoformat() if nd else "",
            "current_end": nd[-1].isoformat() if nd else "",
            "new_start": sd[0].isoformat() if sd else "",
            "new_end": sd[-1].isoformat() if sd else "",
            "changed": bool(nd and sd and (nd[0], nd[-1]) != (sd[0], sd[-1])),
        })
    return rows
