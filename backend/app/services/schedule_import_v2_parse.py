"""「系统导出往年课程」格式的纯解析工具（不访问数据库）。

负责把「上课时间地点」这类合并文本拆成结构化的时段信息，以及把
选课限制说明映射成培养项目名称。导入逻辑见 `schedule_import_v2`。
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

# 线上课堂关键词：命中即认为该时段为「线上」，不占用真实教室
ONLINE_KEYS = ("腾讯会议", "zoom", "网课", "线上", "网络", "直播", "会议")

# [周次] 星期X 第N节[-M节] [地点]
LINE_RE = re.compile(
    r"^(?P<weeks>第[0-9][0-9,\-\s]*周?)\s*"
    r"星期(?P<day>[一二三四五六日])\s+"
    r"第(?P<p1>\d+)(?:-(?P<p2>\d+))?节"
    r"(?:\s+(?P<place>.+))?$"
)
DAY_INDEX = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 7}

# 「专:房间号」缺少楼栋信息，按房号前缀推断（与同文件其它教室保持一致）
BUILDING_HINT = {"SD": "思源东楼", "SY": "思源楼", "SX": "思源西楼", "YF": "逸夫教学楼"}

# 选课限制说明 -> 培养项目（教务原文，精确匹配优先）
PROJECT_EXACT: dict[str, list[str]] = {
    "仅限25级非全周末班全体学生选课": ["非全日制工程管理周末班"],
    "仅限全日制工程管理选课": ["全日制工程管理"],
    "仅限全日制工业工程与管理选课": ["全日制工业工程管理"],
    "仅限25级非全MEM集中班选课": ["非全日制工程管理集中班"],
    "仅限25级非全MEM周末二班选课": ["非全日制工程管理周末班"],
    "仅限25级非全MEM周末一班选课": ["非全日制工程管理周末班"],
    "仅限物流工程与管理留学生选课": ["全日制留学生"],
    "仅限全日制物流工程与管理选课": ["全日制物流工程管理"],
    "仅限全日制工程管理和工业工程与管理选课": ["全日制工程管理", "全日制工业工程管理"],
    "仅限工业工程与管理和物流工程与管理选课": ["全日制工业工程管理", "全日制物流工程管理"],
    "仅限全日制工程管理和物流工程与管理选课": ["全日制工程管理", "全日制物流工程管理"],
    "仅限经管学硕和全日制工程管理选": ["全日制学硕", "全日制工程管理"],
    "仅限经管学硕和全日制物流工程与管理选": ["全日制学硕", "全日制物流工程管理"],
}

TITLE_MAP = {"教授": "教授", "副教授": "副教授", "讲师": "讲师", "助教": "助教",
             "研究员": "研究员", "副研究员": "副研究员"}


def expand_weeks(desc: str) -> set[int]:
    """把「第01-02, 04-09周」展开成 {1,2,4,5,6,7,8,9}。"""
    m = re.search(r"第([0-9][0-9,\-\s]*)周", desc or "")
    if not m:
        return set()
    out: set[int] = set()
    for part in m.group(1).split(","):
        part = part.strip()
        if not part:
            continue
        rng = re.match(r"^(\d+)\s*-\s*(\d+)$", part)
        if rng:
            a, b = int(rng.group(1)), int(rng.group(2))
            out.update(range(min(a, b), max(a, b) + 1))
        elif part.isdigit():
            out.add(int(part))
    return out


def weeks_to_pattern(weeks: set[int], total_weeks: int) -> str:
    """周次集合 -> 位图串，长度固定为学期总周数。"""
    if not weeks:
        return ""
    return "".join("1" if i in weeks else "0" for i in range(1, total_weeks + 1))


def parse_place(place: str) -> dict[str, Any]:
    """地点文本 -> 校区 / 楼栋 / 教室 / 上课形态 / 线上地址。"""
    text = (place or "").strip()
    result = {
        "campus": "", "building": "", "room_name": "",
        "online_url": "", "is_venue": True,
    }
    if not text:
        result["is_venue"] = False
        return result

    if text.startswith("专:"):
        detail = text[2:].strip()
        if any(k in detail for k in ONLINE_KEYS):
            result["online_url"] = detail.split("：")[-1].strip() if "：" in detail else detail
            result["is_venue"] = False
            return result
        if "实践" in detail:
            result["is_venue"] = False
            return result
        # 形如「专:SD302」：没有校区与楼栋，按房号前缀推断楼栋后当作真实教室
        room = detail.upper()
        result["room_name"] = room
        result["building"] = BUILDING_HINT.get(room[:2], "")
        return result

    parts = [p.strip() for p in text.split(",")]
    result["campus"] = parts[0] if len(parts) >= 1 else ""
    result["building"] = parts[1] if len(parts) >= 2 else ""
    result["room_name"] = parts[2] if len(parts) >= 3 else ""
    return result


def parse_slot_line(line: str) -> dict[str, Any] | None:
    """解析「上课时间地点」里的一行。"""
    m = LINE_RE.match(line.strip())
    if not m:
        return None
    weeks = expand_weeks(m.group("weeks"))
    if not weeks:
        return None
    p1 = int(m.group("p1"))
    p2 = int(m.group("p2") or p1)
    if p2 < p1:
        p1, p2 = p2, p1
    return {
        "weeks": weeks,
        "day_of_week": DAY_INDEX.get(m.group("day"), 1),
        "start_period": p1,
        "end_period": p2,
        **parse_place(m.group("place") or ""),
    }


def infer_sessions(slots: list[dict[str, Any]]) -> tuple[int, int]:
    """从时段行推算（每周课次数，每次连排节数）。

    取覆盖时段最多的那一周（同一天相邻节次合并为一次课），
    这样跨周次段的教学班也能得到稳定结果。
    """
    by_week: dict[int, list[tuple[int, int, int]]] = defaultdict(list)
    for s in slots:
        for w in s["weeks"]:
            by_week[w].append((s["day_of_week"], s["start_period"], s["end_period"]))
    if not by_week:
        return 0, 0
    week_items = max(by_week.values(), key=len)

    by_day: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for day, p1, p2 in week_items:
        by_day[day].append((p1, p2))
    sessions = 0
    periods = 0
    for ranges in by_day.values():
        ranges.sort()
        merged: list[list[int]] = []
        for p1, p2 in ranges:
            if merged and p1 <= merged[-1][1] + 1:
                merged[-1][1] = max(merged[-1][1], p2)
            else:
                merged.append([p1, p2])
        sessions += len(merged)
        periods = max(periods, max(e - s + 1 for s, e in merged))
    return sessions, periods


def map_projects(restriction: str) -> list[str]:
    """选课限制说明 -> 培养项目列表（支持一个教学班对应多个项目）。"""
    text = (restriction or "").strip()
    if not text:
        return []
    if text in PROJECT_EXACT:
        return list(PROJECT_EXACT[text])

    hits: list[str] = []

    def add(name: str) -> None:
        if name not in hits:
            hits.append(name)

    if "学硕" in text:
        add("全日制学硕")
    if "留学生" in text:
        add("全日制留学生")
    non_fulltime = any(k in text for k in ("非全", "MEM", "周末", "集中"))
    if "集中" in text:
        add("非全日制工程管理集中班")
    elif non_fulltime:
        add("非全日制工程管理周末班")
    if "工业工程" in text:
        add("全日制工业工程管理")
    if "物流工程" in text:
        add("全日制物流工程管理")
    if "工程管理" in text:
        add("全日制工程管理")
    return hits
