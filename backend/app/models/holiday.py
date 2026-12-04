from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import Integer, String, UniqueConstraint, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.database import Base

HOLIDAY_TYPES = ["法定假日", "调休上班日", "周末", "工作日"]

# 内置法定节假日：年 -> [(日期, 名称, 类型)]
# 2026-2027 学年依据当年校历；其余为参考值，页面可编辑修正。
# 启动时按此年份同步内置校历（依据学校校历图）
SYNC_YEARS = [2026, 2027]

CN_HOLIDAYS: dict[int, list[tuple[str, str, str]]] = {
    2026: [
        ("2026-09-25", "中秋节", "法定假日"),
        ("2026-10-01", "国庆节", "法定假日"),
        ("2026-10-02", "国庆节", "法定假日"),
        ("2026-10-03", "国庆节", "法定假日"),
        ("2026-10-04", "国庆节", "法定假日"),
        ("2026-10-05", "国庆节", "法定假日"),
        ("2026-10-06", "国庆节", "法定假日"),
        ("2026-10-07", "国庆节", "法定假日"),
    ],
    2027: [
        ("2027-01-01", "元旦", "法定假日"),
        ("2027-04-05", "清明节", "法定假日"),
        ("2027-05-01", "劳动节", "法定假日"),
        ("2027-06-09", "端午节", "法定假日"),
    ],
}

# 中国传统节日（农历节日对应的公历日期，仅供校历展示，不影响上课安排）。
# 数据为公开资料整理，如有出入请以当年日历为准；清明节为节气，已含在法定假日里。
TRADITIONAL_FESTIVALS: dict[str, str] = {
    "2025-05-31": "端午节",
    "2025-08-29": "七夕节",
    "2025-09-06": "中元节",
    "2025-10-06": "中秋节",
    "2025-10-29": "重阳节",
    "2026-02-16": "除夕",
    "2026-02-17": "春节",
    "2026-03-03": "元宵节",
    "2026-06-19": "端午节",
    "2026-08-19": "七夕节",
    "2026-08-27": "中元节",
    "2026-09-25": "中秋节",
    "2026-10-18": "重阳节",
    "2027-01-15": "腊八节",
    "2027-02-05": "除夕",
    "2027-02-06": "春节",
    "2027-02-20": "元宵节",
    "2027-06-09": "端午节",
    "2027-08-08": "七夕节",
    "2027-08-16": "中元节",
    "2027-09-15": "中秋节",
    "2027-10-09": "重阳节",
}


class Holiday(Base):
    """法定节假日 / 调休上班日。"""

    __tablename__ = "holidays"
    __table_args__ = (UniqueConstraint("day", name="uq_holiday_day"),)

    day: Mapped[str] = mapped_column(String(10), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), default="", server_default="")
    kind: Mapped[str] = mapped_column(String(16), default="工作日", server_default="工作日")
    year: Mapped[int] = mapped_column(Integer, default=0, server_default="0", index=True)
    remark: Mapped[str] = mapped_column(String(255), default="", server_default="")


def year_of_day(day: str) -> int:
    """从 ISO 日期取年份；取不到返回 0。"""
    try:
        return int(str(day)[:4])
    except (TypeError, ValueError):
        return 0


def sync_year_from_day(row: Holiday) -> bool:
    """把 `year` 对齐到 `day` 的年份（新增 / 改日期后调用）。

    `year` 只是节假日管理列表的筛选列，日历着色按 `day` 命中：
    两者不一致时会出现「校历标了红、管理列表里找不到这一天」的记录。
    """
    year = year_of_day(row.day)
    if year and row.year != year:
        row.year = year
        return True
    return False


def sync_holiday_years(db: Session) -> int:
    """把全部节假日记录的 `year` 按日期对齐，返回修正条数。

    历史数据 / 早期接口写入时 year 可能留 0（字段定义里没有 year，模型默认值是 0），
    这类记录在管理列表的任何年份下都筛不出来，却仍会被校历按日期着色。
    """
    fixed = 0
    for row in db.execute(select(Holiday)).scalars().all():
        if sync_year_from_day(row):
            fixed += 1
    if fixed:
        db.commit()
    return fixed


def seed_holidays(db: Session, years: list[int] | None = None) -> int:
    """写入内置法定节假日。

    先把已有记录的 `year` 按日期对齐（见 `sync_holiday_years`），
    再对 SYNC_YEARS 中的年份清掉旧的内置记录（`remark` 含「内置」）并重新写入，
    这样校历更新后重启即可生效；手动新增的记录 remark 不含「内置」，不会被清。
    """
    sync_holiday_years(db)

    count = 0
    deleted = 0
    for year in SYNC_YEARS:
        if years and year not in years:
            continue
        stale = db.execute(
            select(Holiday).where(Holiday.year == year, Holiday.remark.like("%内置%"))
        ).scalars().all()
        for row in stale:
            db.delete(row)
        if stale:
            deleted += len(stale)
            db.flush()
    for year, items in CN_HOLIDAYS.items():
        if years and year not in years:
            continue
        for day, name, kind in items:
            if db.execute(select(Holiday).where(Holiday.day == day)).scalars().first():
                continue
            db.add(Holiday(day=day, name=name, kind=kind, year=year_of_day(day), remark="内置"))
            count += 1
    if count or deleted:
        db.commit()
    return count


def holiday_map(db: Session) -> dict[str, Holiday]:
    return {h.day: h for h in db.execute(select(Holiday)).scalars().all()}


def is_teaching_day(day: date, holidays: dict[str, Holiday]) -> bool:
    """法定假日不上课，调休上班日要上课，其余按周一至周五。

    只用于校历着色展示：排课与课表的周次筛选不看日历（见 blocked_weeks 的说明）。
    """
    h = holidays.get(day.isoformat())
    if h is not None:
        if h.kind == "法定假日":
            return False
        if h.kind == "调休上班日":
            return True
    return day.weekday() < 5


def semester_calendar(
    db: Session, start_date: str, weeks: int,
    skips: list[dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """按周生成校历（第 1 周周一起每 7 个「非顺延」天为一周）。

    `skips` 为周次顺延区间（见 services/scheduling/week_skips.py）；
    传入顺延区间后，跨假期的前后日期会拼进同一周（周次顺延口径）。
    """
    holidays = holiday_map(db)
    from app.services.scheduling.week_skips import walk_weeks

    _, week_days, _ = walk_weeks(start_date, weeks, skips)
    out: list[dict[str, Any]] = []
    for w in range(1, max(int(weeks or 1), 1) + 1):
        week_span = week_days.get(w) or []
        if not week_span:
            continue
        days = []
        for d in week_span:
            h = holidays.get(d.isoformat())
            days.append({
                "day": d.isoformat(),
                "weekday": d.weekday(),
                "date_label": f"{d.month}/{d.day}",
                "name": h.name if h else "",
                "festival": TRADITIONAL_FESTIVALS.get(d.isoformat(), ""),
                "kind": h.kind if h else ("周末" if d.weekday() >= 5 else "工作日"),
                "teaching": is_teaching_day(d, holidays),
            })
        out.append({
            "week": w,
            "start": week_span[0].isoformat(),
            "end": week_span[-1].isoformat(),
            "days": days,
        })
    return out


def month_calendar(
    db: Session, start_date: str, weeks: int, end_date: str = "",
    skips: list[dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """按月份分组的校历，供前端以「月份卡片」形式展示。

    每一天带 `kind`（法定假日 / 调休上班日 / 周末 / 工作日）与 `week`（教学周次），
    前端据此着色；`in_term=false` 表示该日期不在本学期范围内，用于弱化显示。
    学期结束日期（end_date）优先于周数换算；整月都不在学期内的月份不会返回。
    `skips` 传入顺延区间时，周次按「每 7 个非顺延天一周」计算（假期顺延口径）。
    """
    holidays = holiday_map(db)
    from app.services.scheduling.week_skips import walk_weeks

    try:
        first = date.fromisoformat(start_date)
    except (TypeError, ValueError):
        first = date.today()
    base = first - timedelta(days=first.weekday())
    week_of, _, term_last = walk_weeks(start_date, weeks, skips)
    last = term_last
    if end_date:
        try:
            last = min(last, date.fromisoformat(end_date))
        except (TypeError, ValueError):
            pass

    out: list[dict[str, Any]] = []
    cur = first.replace(day=1)
    tail = last.replace(day=1)
    while cur <= tail:
        year, month = cur.year, cur.month
        days: list[dict[str, Any]] = []
        d = cur
        while d.month == month:
            h = holidays.get(d.isoformat())
            days.append({
                "day": d.isoformat(),
                "date_label": f"{d.month}/{d.day}",
                "weekday": d.weekday(),
                "week": week_of.get(d.isoformat(), 0),
                "in_term": base <= d <= last,
                "is_today": d == date.today(),
                "name": h.name if h else "",
                "festival": TRADITIONAL_FESTIVALS.get(d.isoformat(), ""),
                "kind": h.kind if h else ("周末" if d.weekday() >= 5 else "工作日"),
                "teaching": is_teaching_day(d, holidays),
            })
            d += timedelta(days=1)
        # 整月不在学期范围内则不返回该月
        if not any(x["in_term"] for x in days):
            cur = (cur + timedelta(days=32)).replace(day=1)
            continue
        out.append({
            "year": year,
            "month": month,
            "label": f"{year}年{month}月",
            "holiday_count": sum(1 for x in days if x["kind"] == "法定假日"),
            "days": days,
        })
        cur = (cur + timedelta(days=32)).replace(day=1)
    return out