"""上课地点导入：解析 Excel、按七列严格匹配已排课程，暂存后只回写地点字段。

支持两种表头格式：
1. 「上课地点导入模板」（学年学期/课程号/课程名称/课序号/周次/星期/节次/校区/教学楼/教室号）；
2. 教务系统导出的排课表（含 上课周次位图、上课星期、上课节次、持续节次、校区/教学楼/教室/特殊教室）。

匹配键 = 学年学期 + 课程号 + 课程名称 + 课序号 + 星期 + 节次（按持续节次展开成区间，重叠即命中）。
周次先归一成一致语义：同「学期+课程号+课序号+星期+节次区间」的多行周次取并集（教务会把同一时段
拆成互补的多行，或把多个周次组合并成一行），再按「精确覆盖」严格匹配——命中 slot 的周次须两两不交
（同周次集合的多条 = 合班）且并集恰好等于行组周次，缺一周或多一周都不写（不放宽标准）。
命中多条且同属一个教学任务 = 合班共用时段，全部写入；命中不同教学任务 = 歧义，不写；
未命中 = 不写（严格按匹配规则，宁可漏改不错改）。

确认入库时只回写 venue_id / campus / building / room_name / class_location，
代码层面绝不触碰时间、周次、教师、班级等非地点字段；锁定记录跳过并标注。
教室号统一转大写；匹配不到的教室按「校区+教学楼+教室号」自动补充进教室场地。
"""

from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Any

from openpyxl import load_workbook
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Building, Campus, ClassRoom, Course, ScheduleSlot, TeachingTask, Venue
from app.models.import_batch import (
    BATCH_COMMITTED,
    BATCH_PENDING,
    ROW_COMMITTED,
    ROW_FAILED,
    ROW_PENDING,
)
from app.services.schedule_import import ROOM_PLACEHOLDER
from app.services.schedule_import_common import ONLINE_KEYS, to_int, to_str
from app.services.scheduling import normalize_semester_code, weeks_from_pattern
from app.services.scheduling.serialize import task_teacher_names
from app.services.venues import ensure_building

# 批次 entity 标识：与教学任务导入共用中间表，靠它区分
ENTITY = "location_import"

# 房号前缀 -> 楼栋推断（与「系统导出往年课程」导入保持一致）
BUILDING_HINT = {"SD": "思源东楼", "SY": "思源楼", "SX": "思源西楼", "YF": "逸夫教学楼"}

_DAY_MAP = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 7, "天": 7}
_DAY_LABEL = {1: "周一", 2: "周二", 3: "周三", 4: "周四", 5: "周五", 6: "周六", 7: "周日"}


def _class_label(c: ClassRoom | None) -> str:
    if c is None:
        return ""
    return "-".join([p for p in (c.grade, c.study_mode, c.name) if p]) or (c.name or "")

# 模板表头（按名称定位，列序可调）
TEMPLATE_KEYS = {
    "semester": "学年学期", "code": "课程号", "name": "课程名称", "section": "课序号",
    "weeks": "周次", "day": "星期", "period": "节次", "duration": "持续节次",
    "campus": "校区", "building": "教学楼", "room": "教室号",
}
# 教务导出表头
LEGACY_KEYS = {
    "semester": "学年学期", "code": "课程号", "name": "课程名", "section": "课序号",
    "bitmap": "上课周次", "weeks_note": "周次说明", "day": "上课星期",
    "period": "上课节次", "duration": "持续节次",
    "campus": "校区", "building": "教学楼", "room": "教室", "special": "特殊教室",
}


# ---------------------------------------------------------------- 归一化


def norm_semester(raw: Any) -> str:
    """学期标识归一：`2025-2026-1`（第一学期=秋季）与 `2025-2026 秋季` 都归一为库内 code。"""
    return normalize_semester_code(to_str(raw))


def norm_section(raw: Any) -> str:
    """课序号：纯数字补前导零到两位（8 -> 08），其余原样。"""
    s = to_str(raw)
    return s.zfill(2) if s.isdigit() else s


def norm_room(raw: Any) -> str:
    """教室号统一转大写（sd302 与 SD302 视为同一间）。"""
    return to_str(raw).upper()


def is_placeholder(raw: Any) -> bool:
    """占位地点：不要教室 / 待定 / 无 / 「-」等，视为没有真实教室。"""
    s = to_str(raw)
    if s in ROOM_PLACEHOLDER:
        return True
    return bool(re.match(r"^(不要教室|待定|无教室)", s))


def parse_weeks(raw: Any) -> set[int]:
    """周次：接受 0/1 位图或「第01-08周 / 01-08 / 1,2,4-6」文本，返回周次集合。"""
    text = to_str(raw)
    if not text:
        return set()
    if re.fullmatch(r"[01]{4,}", text):
        return set(weeks_from_pattern(text))
    t = text.replace("第", "").replace("周", "")
    t = t.replace("—", "-").replace("~", "-").replace("－", "-")
    out: set[int] = set()
    for part in re.split(r"[,，、\s;；]+", t):
        if not part:
            continue
        m = re.match(r"^(\d+)\s*-\s*(\d+)$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            out.update(range(min(a, b), max(a, b) + 1))
        elif part.isdigit():
            out.add(int(part))
    return out


def parse_day(raw: Any) -> int:
    """星期：周一 / 星期一 / 1 -> 1..7，识别不了返回 0。"""
    s = to_str(raw)
    if not s:
        return 0
    m = re.search(r"([一二三四五六日天])", s)
    if m and not s.isdigit():
        return _DAY_MAP[m.group(1)]
    n = to_int(s)
    return n if 1 <= n <= 7 else 0


def parse_period(raw: Any) -> int:
    """节次：取起始节（「1」「第1-2节」「1-2」都算 1），识别不了返回 0。"""
    s = to_str(raw)
    m = re.match(r"^\s*(\d+)", s)
    if not m:
        m = re.search(r"第\s*(\d+)", s)
    return int(m.group(1)) if m else 0


def parse_period_end(raw: Any, start: int) -> int:
    """节次区间结束节：「1-2」「第1-2节」取 2；无区间则回退起始节。"""
    m = re.search(r"(\d+)\s*[-—~－]\s*(\d+)", to_str(raw))
    return max(int(m.group(1)), int(m.group(2))) if m else start


def weeks_text(weeks: set[int]) -> str:
    """周次集合 -> 「01-08、10-16」展示文本。"""
    if not weeks:
        return ""
    ws = sorted(weeks)
    parts: list[str] = []
    a = b = ws[0]
    for w in ws[1:]:
        if w == b + 1:
            b = w
        else:
            parts.append(f"{a:02d}" if a == b else f"{a:02d}-{b:02d}")
            a = b = w
    parts.append(f"{a:02d}" if a == b else f"{a:02d}-{b:02d}")
    return "、".join(parts) + "周"


# ---------------------------------------------------------------- 解析


def _find_header(wb) -> tuple[Any, dict[str, str]] | None:
    """在各工作表前几行找表头：需含「课程号」，且带「教室号」（模板）或「上课星期」（教务导出）。"""
    for name in wb.sheetnames:
        ws = wb[name]
        for row in ws.iter_rows(min_row=1, max_row=min(6, ws.max_row or 1)):
            cells = [to_str(c.value) for c in row]
            if "课程号" not in cells:
                continue
            fmt = "legacy" if "上课星期" in cells else ("template" if "教室号" in cells else "")
            if not fmt:
                continue
            keys = LEGACY_KEYS if fmt == "legacy" else TEMPLATE_KEYS
            idx = {k: cells.index(label) for k, label in keys.items() if label in cells}
            # 参考列（仅核对、不参与匹配）：兼容模板「班级（仅核对）/任课教师（仅核对）」
            # 与教务导出的「班级/上课班级」「任课教师/任课老师/教师」等列名。
            for key, candidates in (
                ("ref_class", ("班级（仅核对）", "班级(仅核对)", "上课班级", "班级")),
                ("ref_teacher", ("任课教师（仅核对）", "任课教师(仅核对)", "任课教师", "任课老师", "教师")),
            ):
                for label in candidates:
                    if label in cells:
                        idx[key] = cells.index(label)
                        break
            if fmt == "legacy" and "教室" not in cells:
                continue
            return ws, {"fmt": fmt, "idx": idx, "header_row": row[0].row}
    return None


def read_location_rows(content: bytes) -> list[dict[str, Any]]:
    """读出 Excel 里的地点行（只解析、不校验），行号与 Excel 实际行一致。"""
    wb = load_workbook(io.BytesIO(content), data_only=True, read_only=False)
    try:
        found = _find_header(wb)
        if found is None:
            raise ValueError(
                "未识别到有效表头：请使用「上课地点导入模板」（含 课程号/周次/星期/节次/教室号 列）"
                "或教务导出的排课表（含 课程号/上课星期/教室 列）"
            )
        ws, meta = found
        idx, header_row = meta["idx"], meta["header_row"]

        def cell(r: tuple, key: str):
            pos = idx.get(key)
            return r[pos] if pos is not None and pos < len(r) else None

        rows: list[dict[str, Any]] = []
        for row_no, r in enumerate(
            ws.iter_rows(min_row=header_row + 1, values_only=True), start=header_row + 1
        ):
            if r is None or all(to_str(c) == "" for c in r):
                continue
            raw = {k: cell(r, k) for k in
                   ("semester", "code", "name", "section", "weeks", "bitmap", "weeks_note",
                    "day", "period", "duration", "campus", "building", "room", "special",
                    "ref_class", "ref_teacher")}
            rows.append({"row_no": row_no, "fmt": meta["fmt"], "raw": raw})
        return rows
    finally:
        wb.close()


def normalize_row(raw: dict[str, Any]) -> dict[str, Any]:
    """把一行原始单元格归一成匹配键 + 地点三段；无法解析的字段留空由调用方判错。"""
    weeks = parse_weeks(raw.get("bitmap")) or parse_weeks(raw.get("weeks")) \
        or parse_weeks(raw.get("weeks_note"))
    day = parse_day(raw.get("day"))
    period = parse_period(raw.get("period"))
    # 持续节次：教务导出「上课节次=6、持续节次=2」表示连排 6-7 两节。
    # 非全日制晚上第 6、7 节在系统里是两条独立排课，需按区间整体匹配，
    # 否则只按起始节匹配会漏写第 7 节那条。模板无持续节次列时按「6-7」区间文本兜底。
    duration = to_int(raw.get("duration"))
    if period:
        period_end = (period + duration - 1) if duration and duration >= 1 \
            else parse_period_end(raw.get("period"), period)
    else:
        period_end = 0
    campus = to_str(raw.get("campus"))
    building = to_str(raw.get("building"))
    special = to_str(raw.get("special"))
    room = norm_room(raw.get("room"))
    # 教务表里特殊教室偶尔直接写房号（SD302/sd302），归到教室列
    if (not room or is_placeholder(room)) and re.fullmatch(r"[A-Z]{1,4}\d{2,4}", norm_room(special) or ""):
        room = norm_room(special)
        special = ""
    if is_placeholder(room):
        room = ""
    if is_placeholder(building):
        building = ""
    return {
        "semester": norm_semester(raw.get("semester")),
        "code": to_str(raw.get("code")).upper(),
        "name": to_str(raw.get("name")).replace(" ", ""),
        "section": norm_section(raw.get("section")),
        "weeks": sorted(weeks),
        "day": day,
        "period": period,
        "period_end": period_end,
        "duration": (period_end - period + 1) if period else 0,
        "campus": campus,
        "building": building,
        "room": room,
        "special": special,
        "ref_class": to_str(raw.get("ref_class")),
        "ref_teacher": to_str(raw.get("ref_teacher")),
    }


def classify_place(p: dict[str, Any]) -> dict[str, Any]:
    """地点分类：线上 / 实践 / 实体教室 / 无有效地点。"""
    campus, room, special = p["campus"], p["room"], p["special"]
    building = p["building"]
    text_all = f"{campus}{room}{special}"
    if "线上" in campus or any(k in text_all for k in ONLINE_KEYS):
        note = special or room or "线上"
        return {"kind": "online", "venue": {"campus": campus or "线上", "building": "", "room": note}}
    if special == "实践课堂" or ("实践" in special and not room):
        return {"kind": "practice", "venue": {"campus": campus, "building": "", "room": special}}
    if room:
        building = p["building"]
        if not building:
            building = BUILDING_HINT.get(room[:2], "")
        return {"kind": "venue", "venue": {"campus": campus, "building": building, "room": room}}
    if campus or building or special:
        return {"kind": "text", "venue": {"campus": campus, "building": building, "room": special}}
    return {"kind": "none", "venue": None}


def match_key(p: dict[str, Any]) -> tuple:
    return (p["semester"], p["code"], p["section"], tuple(p["weeks"]), p["day"],
            p["period"], p.get("period_end", p["period"]))


def _period_span_text(p: dict[str, Any]) -> str:
    """节次区间展示：单节「第6节」，连排「第6-7节」。"""
    s = p.get("period") or 0
    if not s:
        return ""
    e = p.get("period_end") or s
    return f"第{s}节" if e == s else f"第{s}-{e}节"


# ---------------------------------------------------------------- 匹配索引


class SlotIndex:
    """按学期加载已排记录，构建七列匹配键 -> 命中记录列表的索引。"""

    def __init__(self, db: Session):
        self.db = db
        self._by_sem: dict[str, dict[tuple, list[dict[str, Any]]]] = {}
        self.class_names: dict[int, str] = {}
        self.task_teachers: dict[int, str] = {}

    def _load(self, semester: str) -> dict[tuple, list[dict[str, Any]]]:
        if semester in self._by_sem:
            return self._by_sem[semester]
        index: dict[tuple, list[dict[str, Any]]] = {}
        rows = self.db.execute(
            select(ScheduleSlot, TeachingTask, Course)
            .join(TeachingTask, ScheduleSlot.task_id == TeachingTask.id)
            .join(Course, TeachingTask.course_id == Course.id)
            .where(ScheduleSlot.semester == semester)
        ).all()
        for slot, task, course in rows:
            weeks = set(weeks_from_pattern(slot.week_pattern or ""))
            if not weeks:
                # 旧数据没有位图：按起止周 + 单双周还原
                start = int(slot.start_week or 1)
                end = int(slot.end_week or start)
                weeks = set(range(start, end + 1))
                if slot.week_type == "单周":
                    weeks = {w for w in weeks if w % 2 == 1}
                elif slot.week_type == "双周":
                    weeks = {w for w in weeks if w % 2 == 0}
            key = (semester, to_str(course.code).upper(), norm_section(task.section_no),
                   int(slot.day_of_week))
            cid = slot.class_id or task.class_id
            if cid and cid not in self.class_names:
                room_cls = self.db.get(ClassRoom, cid)
                self.class_names[cid] = _class_label(room_cls) or f"班级#{cid}"
            if task.id not in self.task_teachers:
                self.task_teachers[task.id] = task_teacher_names(self.db, task)
            index.setdefault(key, []).append({
                "slot_id": slot.id, "task_id": task.id, "class_id": cid,
                "locked": bool(slot.locked), "course_name": to_str(course.name),
                "weeks": weeks,
                "start_period": int(slot.start_period),
                "end_period": int(slot.end_period or slot.start_period),
            })
        self._by_sem[semester] = index
        return index

    def lookup(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        base = (p["semester"], p["code"], p["section"], p["day"])
        candidates = self._load(p["semester"]).get(base, [])
        ps, pe = p["period"], p.get("period_end") or p["period"]
        # 一致语义：用行组（同 学期+课程号+课序号+星期+节次区间 的行周次并集）的规范周次集合。
        weeks = set(p.get("_group_weeks") or p["weeks"])
        period_ok = [h for h in candidates
                     if h["start_period"] <= pe and ps <= h["end_period"]]
        # 按「班级 + 起始节」分组：不同班级（合班共用时段）或不同节次（连排）之间
        # 周次重叠是合法的，只在同一班级同一时段内才要求「精确相等或互不交的精确划分」。
        # 旧逻辑「全局先精确相等、命中即返回」会短路：合班里 A 班整周记录命中后就不再
        # 去看 B 班那组「拆分但并集恰好等于行周次」的记录，导致 B 班教室漏填。
        groups: dict[tuple, list[dict[str, Any]]] = {}
        for h in period_ok:
            groups.setdefault((h["class_id"], h["start_period"]), []).append(h)
        hits: list[dict[str, Any]] = []
        for hs in groups.values():
            # 1) 组内有整周精确记录 → 用它（忽略同组冗余的拆分记录）。
            exact = [h for h in hs if h["weeks"] == weeks]
            if exact:
                hits.extend(exact)
                continue
            # 2) 组内无整周记录 → 精确划分兜底（仍不放宽）：候选周次须是行组子集，
            #    按周次集合分组后两两不交、并集恰好等于行组周次（缺一周/多一周都不写）。
            cover = [h for h in hs if h["weeks"] <= weeks]
            by_weeks: dict[frozenset, list[dict[str, Any]]] = {}
            for h in cover:
                by_weeks.setdefault(frozenset(h["weeks"]), []).append(h)
            union: set = set()
            ok = True
            for ws in by_weeks:
                if union & ws:
                    ok = False  # 组内不同周次组重叠 → 非精确划分，该组不写
                    break
                union |= ws
            if ok and union == weeks:
                hits.extend(cover)
        return hits


def resolve_venue(db: Session, place: dict[str, Any], *, create: bool) -> dict[str, Any]:
    """解析 / 落实场地三级：匹配到教室返回 venue_id；缺失时按开关决定是否补建。"""
    v = place["venue"] or {}
    result = {"venue_id": None, "created": [], "new_venue": False, "campus": v.get("campus", ""),
              "building": v.get("building", ""), "room_name": v.get("room", "")}
    if place["kind"] != "venue":
        return result
    campus, building, room = v.get("campus", ""), v.get("building", ""), v.get("room", "")
    if not (campus and building and room):
        result["note"] = "缺校区或教学楼，仅按文本记录"
        return result
    if create:
        building_obj = ensure_building(db, campus, building)
    else:
        campus_obj = db.execute(select(Campus).where(Campus.name == campus.strip())).scalars().first()
        building_obj = db.execute(
            select(Building).where(Building.campus_id == campus_obj.id, Building.name == building.strip())
        ).scalars().first() if campus_obj else None
    if building_obj is None:
        result["created"] = [f"{campus}/{building}"]
        return result
    venue = db.execute(
        select(Venue).where(Venue.building_id == building_obj.id, Venue.room_no == room)
    ).scalars().first()
    if venue is None:
        # 大小写兜底：历史数据可能存的是小写房号
        venue = db.execute(
            select(Venue).where(
                Venue.building_id == building_obj.id, func.upper(Venue.room_no) == room
            )
        ).scalars().first()
    if venue is None:
        result["created"] = result["created"] + [f"{building}-{room}"]
        if create:
            venue = Venue(building_id=building_obj.id, room_no=room, is_available=1)
            db.add(venue)
            db.flush()
            result["new_venue"] = True
    if venue is not None:
        result["venue_id"] = venue.id
    return result


# ---------------------------------------------------------------- 暂存


def _row_labels(p: dict[str, Any], hits: list[dict[str, Any]], place: dict[str, Any],
                venue_res: dict[str, Any], class_names: dict[int, str],
                task_teachers: dict[int, str]) -> dict[str, Any]:
    names = [class_names.get(h["class_id"], f"班级#{h['class_id']}") for h in hits if h["class_id"]]
    teachers = [task_teachers.get(h["task_id"], "") for h in hits]
    return {
        "kind": "location",
        "semester": p["semester"],
        "course": f"{p['code']} {p['name']}".strip(),
        "section_no": p["section"],
        "weeks": weeks_text(set(p["weeks"])),
        "day": _DAY_LABEL.get(p["day"], ""),
        "period": _period_span_text(p),
        "campus": venue_res["campus"],
        "building": venue_res["building"],
        "room": venue_res["room_name"],
        "place_kind": place["kind"],
        "hits": len(hits),
        "hit_classes": "、".join(dict.fromkeys(names)),
        "hit_teachers": "、".join(dict.fromkeys(t for t in teachers if t)),
        "ref_class": to_str(p.get("ref_class")),
        "ref_teacher": to_str(p.get("ref_teacher")),
        "auto_venues": venue_res["created"],
        "note": venue_res.get("note", ""),
    }


def stage_location_import(
    db: Session, content: bytes, *, file_name: str = "", uploader: str = "",
) -> dict[str, Any]:
    """解析 + 严格匹配后写入中间表；正式表一律不碰，确认后只回写地点字段。"""
    raw_rows = read_location_rows(content)
    if not raw_rows:
        raise ValueError("文件里没有可导入的数据行")

    index = SlotIndex(db)
    class_names = index.class_names
    # 周次归一成一致语义：教务可能把同一时段拆成多行（周次互补，如 1-7 周 + 8 周），
    # 也可能把多个周次组合并成一行（如 1-2 周 + 5-8 周）。先把同
    # 「学期+课程号+课序号+星期+节次区间+地点」的行周次取并集，作为该行组的规范匹配周次，
    # 再交给 lookup 做精确覆盖匹配（不放宽）。
    # 关键：并集必须限定在「相同地点」内。同一星期+节次但不同周次换教室（如某课第 1、7 周
    # 在 SY201、第 17 周换 SY105）是不同次课，绝不能跨教室合并周次——否则不同教室的行会
    # 命中同一批 slot，确认入库时后写的教室把先写的盖掉（曾导致第 1、7 周被误写成 SY105）。
    normalized = [(item, normalize_row(item["raw"])) for item in raw_rows]

    def _group_key(p: dict[str, Any]) -> tuple:
        return (p["semester"], p["code"], p["section"], p["day"],
                p["period"], p.get("period_end") or p["period"],
                _place_text(classify_place(p)))

    group_weeks: dict[tuple, set] = {}
    for _, p in normalized:
        group_weeks.setdefault(_group_key(p), set()).update(p["weeks"])
    for _, p in normalized:
        p["_group_weeks"] = sorted(group_weeks[_group_key(p)])
    seen: dict[tuple, tuple[int, str]] = {}
    staged: list[dict[str, Any]] = []
    semesters: list[str] = []
    for item, p in normalized:
        row_no = item["row_no"]
        problem = ""
        locked_n = 0
        if not p["semester"]:
            problem = "缺少或无法识别学年学期（如 2025-2026-1 / 2026-2027 秋季）"
        elif not p["code"]:
            problem = "缺少课程号"
        elif not p["weeks"]:
            problem = "缺少或无法识别周次"
        elif not p["day"] or not p["period"]:
            problem = "缺少或无法识别星期 / 节次"
        place = classify_place(p) if not problem else {"kind": "none", "venue": None}
        hits: list[dict[str, Any]] = []
        venue_res = {"venue_id": None, "created": [], "campus": "", "building": "", "room_name": ""}
        if not problem:
            if place["kind"] == "none":
                problem = "地点列为空或均为占位值，无需导入"
            else:
                hits = index.lookup(p)
                tasks = {h["task_id"] for h in hits}
                if not hits:
                    problem = "未找到精确匹配的排课记录（学期+课程号+课序号+星期+节次区间+周次精确覆盖）"
                elif len(tasks) > 1:
                    problem = f"歧义：同一键命中 {len(tasks)} 个不同教学任务，不写入"
                else:
                    # 课程名称也要一致，防止课程号复用/填错导致写错地点
                    names = {to_str(h["course_name"]).replace(" ", "") for h in hits}
                    if p["name"] and names and p["name"] not in names:
                        problem = f"课程名称与系统不一致（系统：{'、'.join(sorted(names))}）"
                if not problem:
                    unlocked = [h for h in hits if not h["locked"]]
                    if not unlocked:
                        problem = "命中的排课记录全部已锁定，跳过"
                    dup = seen.get(match_key(p))
                    if dup is not None:
                        prev_no, prev_text = dup
                        cur_text = _place_text(place)
                        if cur_text == prev_text:
                            problem = f"与第 {prev_no} 行重复"
                        else:
                            problem = f"与第 {prev_no} 行地点不一致，请核对文件"
                if not problem:
                    seen[match_key(p)] = (row_no, _place_text(place))
                    venue_res = resolve_venue(db, place, create=False)
                    locked_n = len(hits) - len(unlocked)
                    hits = unlocked
        if problem:
            staged.append({
                "row_no": row_no, "payload": {**item["raw"], "_norm": _norm_json(p)},
                "labels": _failed_loc_labels(p, item["raw"]),
                "action": "updated", "target_id": None,
                "status": ROW_FAILED, "error": problem[:400],
            })
        else:
            payload = {**item["raw"], "_norm": _norm_json(p),
                       "_slot_ids": [h["slot_id"] for h in hits]}
            labels = _row_labels(p, hits, place, venue_res, class_names, index.task_teachers)
            if locked_n:
                labels["note"] = (labels.get("note") or "") + f"另有 {locked_n} 条锁定记录未写入"
            staged.append({
                "row_no": row_no, "payload": payload, "labels": labels,
                "action": "updated", "target_id": hits[0]["slot_id"],
                "status": ROW_PENDING, "error": "",
            })
            semesters.append(p["semester"])

    valid = [s for s in staged if s["status"] == ROW_PENDING]
    invalid = [s for s in staged if s["status"] == ROW_FAILED]
    batch = _new_batch(db, staged, valid, invalid, semesters, file_name, uploader)
    from app.models import TaskImportRow
    for s in staged:
        db.add(TaskImportRow(
            batch_id=batch.id, row_no=s["row_no"], raw=s["payload"], labels=s["labels"],
            action=s["action"], target_id=s["target_id"], status=s["status"], error=s["error"],
        ))
    db.commit()

    parts = [f"解析 {len(staged)} 行"]
    if valid:
        parts.append(f"{len(valid)} 行匹配成功待确认")
    if invalid:
        parts.append(f"{len(invalid)} 行未入库（未匹配 / 歧义 / 地点为空）")
    auto_venues = {v for s in valid for v in (s["labels"].get("auto_venues") or [])}
    if auto_venues:
        parts.append(f"确认后将自动补充教室场地 {len(auto_venues)} 处")
    return {
        "ok": True,
        "staged": True,
        "entity": ENTITY,
        "batch_id": batch.id,
        "total_rows": len(staged),
        "valid_rows": len(valid),
        "invalid_rows": len(invalid),
        "errors": [{"row": s["row_no"], "message": s["error"]} for s in invalid][:200],
        "message": "，".join(parts) + "。请到「上课地点导入」页核对后入库",
    }


def _place_text(place: dict[str, Any]) -> str:
    v = place.get("venue") or {}
    return "|".join([to_str(v.get("campus")), to_str(v.get("building")), to_str(v.get("room"))])


def _norm_json(p: dict[str, Any]) -> dict[str, Any]:
    d = dict(p)
    d["weeks"] = list(p["weeks"])
    return d


def _failed_loc_labels(p: dict[str, Any], raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "location",
        "semester": p["semester"] or to_str(raw.get("semester")),
        "course": f"{p['code']} {p['name']}".strip() or to_str(raw.get("code")),
        "section_no": p["section"],
        "weeks": weeks_text(set(p["weeks"])),
        "day": {1: "周一", 2: "周二", 3: "周三", 4: "周四", 5: "周五", 6: "周六", 7: "周日"}.get(p["day"], ""),
        "period": _period_span_text(p),
        "campus": p["campus"], "building": p["building"], "room": p["room"],
        "hit_classes": "",
        "hit_teachers": "",
        "ref_class": to_str(p.get("ref_class")),
        "ref_teacher": to_str(p.get("ref_teacher")),
    }


def _new_batch(db: Session, staged: list[dict[str, Any]], valid: list[dict[str, Any]],
               invalid: list[dict[str, Any]], semesters: list[str],
               file_name: str, uploader: str):
    from app.models import TaskImportBatch
    batch = TaskImportBatch(
        entity=ENTITY,
        class_form="",
        file_name=file_name[:255],
        semester=next((s for s in semesters if s), ""),
        uploader=uploader[:64],
        status=BATCH_PENDING if valid else BATCH_COMMITTED,
        total_rows=len(staged),
        valid_rows=len(valid),
        invalid_rows=len(invalid),
        committed_rows=0,
        message="" if valid else "全部行未通过匹配，没有可确认入库的数据",
        confirmed_at=None if valid else datetime.now(),
    )
    db.add(batch)
    db.flush()
    return batch


# ---------------------------------------------------------------- 确认入库


def commit_location_batch(
    db: Session, batch, targets: list,
) -> dict[str, Any]:
    """把选中的地点行写入排课记录的地点字段；单行失败不影响其它行。"""
    from app.services.import_staging import _batch_dict, _pending_count
    stat = {"rows": 0, "slots": 0, "failed": 0, "venues_created": 0}
    errors: list[dict[str, Any]] = []
    for row in targets:
        norm = (row.raw or {}).get("_norm") or {}
        p = {**norm, "weeks": set(norm.get("weeks") or [])}
        place = classify_place(p)
        try:
            venue_res = resolve_venue(db, place, create=True)
            if venue_res["new_venue"]:
                stat["venues_created"] += 1
            written = 0
            for slot_id in (row.raw or {}).get("_slot_ids") or []:
                slot = db.get(ScheduleSlot, slot_id)
                if slot is None:
                    continue  # 排课记录可能已被删除：只跳过，不算失败
                if slot.locked:
                    continue
                slot.venue_id = venue_res["venue_id"]
                slot.campus = venue_res["campus"]
                slot.building = venue_res["building"]
                slot.room_name = venue_res["room_name"]
                parts = [x for x in (venue_res["campus"], venue_res["building"], venue_res["room_name"]) if x]
                slot.class_location = " ".join(parts)
                written += 1
            if written == 0:
                raise ValueError("命中的排课记录已不存在或全部锁定")
            labels = row.labels or {}
            labels["auto_venues"] = [v for v in labels.get("auto_venues") or []]
            labels["hits"] = written
            row.labels = labels
            row.status = ROW_COMMITTED
            row.error = ""
            row.committed_at = datetime.now()
            db.commit()
            stat["rows"] += 1
            stat["slots"] += written
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            row.status = ROW_FAILED
            row.error = str(getattr(exc, "orig", exc))[:400]
            db.commit()
            stat["failed"] += 1
            errors.append({"row": row.row_no, "message": row.error})

    from app.services.import_staging import _refresh_batch
    _refresh_batch(db, batch)
    batch.message = (
        f"地点入库：更新 {stat['rows']} 行 / {stat['slots']} 条排课"
        + (f"，新建教室 {stat['venues_created']} 间" if stat["venues_created"] else "")
        + (f"，失败 {stat['failed']}" if stat["failed"] else "")
    )
    db.commit()

    parts = [f"入库完成：更新 {stat['rows']} 行、{stat['slots']} 条排课记录"]
    if stat["venues_created"]:
        parts.append(f"自动补充教室场地 {stat['venues_created']} 处")
    if stat["failed"]:
        parts.append(f"失败 {stat['failed']} 行")
    return {
        "ok": True,
        "batch": _batch_dict(batch, pending_rows=_pending_count(db, batch.id)),
        "created": 0,
        "updated": stat["rows"],
        "failed": stat["failed"],
        "accounts_created": 0,
        "errors": errors[:200],
        "message": "，".join(parts),
    }


# ---------------------------------------------------------------- 模板下载


TEMPLATE_SHEET = "导入模板"
TEMPLATE_HEADERS = ["学年学期", "课程号", "课程名称", "课序号", "周次", "星期", "节次",
                    "校区", "教学楼", "教室号", "班级（仅核对）", "任课教师（仅核对）"]


def build_template_xlsx() -> bytes:
    """生成「上课地点导入模板」：填写说明 + 空模板（含示例行注释）。"""
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = _Wb()
    ws1 = wb.sheet("填写说明")
    notes = [
        "上课地点导入模板 · 使用说明",
        "1. 匹配键 = 学年学期 + 课程号 + 课程名称 + 课序号 + 周次 + 星期 + 节次（起始节），七列必须与系统内已排记录完全一致；",
        "2. 严格匹配：匹配不到或存在歧义的行不会入库，只会出现在「上课地点导入」页的未入库行里；",
        "3. 学期写法：2026-2027 秋季，或教务编码 2026-2027-1（第一学期=秋季，第二学期=春季）；",
        "4. 周次写法：第01-08周；不连续周次用逗号，如 第01-02, 04-09周；星期填「周一」或数字 1-7；节次填起始节数字，连排可写「6-7」或另加「持续节次」列填 2（非全日制晚上第 6、7 节两条排课会一并写入）；",
        "5. 地点填「校区 / 教学楼 / 教室号」三级；教室号大小写不敏感（导入时统一转大写）；",
        "6. 系统里没有的教室会自动补充进「教室场地」（按校区+教学楼+教室号新建）；",
        "7. 纯线上课：校区填「线上」，教室号填会议信息（如 腾讯会议：773-9391-2699）；",
        "8. 地点三列全空的行会被跳过，不会清空系统里已有的地点；",
        "9. 合班课程同一时段的多条记录会一起写入相同地点；已锁定（locked）的排课记录默认跳过；",
        "10. 只回写地点相关字段，不会改动上课时间、周次、教师、班级等信息；重复导入同一文件结果不变。",
    ]
    for i, text in enumerate(notes, start=1):
        ws1.cell(row=i, column=1, value=text)
    ws1.column_dimensions["A"].width = 110
    ws1["A1"].font = Font(bold=True, size=13)

    ws = wb.sheet(TEMPLATE_SHEET)
    fill_key = PatternFill("solid", fgColor="DCE6F1")
    fill_place = PatternFill("solid", fgColor="FFF6DD")
    for col, name in enumerate(TEMPLATE_HEADERS, start=1):
        c = ws.cell(row=1, column=col, value=name)
        c.font = Font(bold=True)
        c.alignment = Alignment(horizontal="center")
        if col <= 7:
            c.fill = fill_key
        elif col <= 10:
            c.fill = fill_place
        ws.column_dimensions[get_column_letter(col)].width = 16 if col <= 10 else 22
    examples = [
        ["2026-2027 秋季", "A203005B", "工程伦理", "08", "第01-08周", "周一", "1",
         "海淀西校区", "思源楼", "105", "工程管理", "郭婧娟、刘菁"],
        ["2026-2027 秋季", "M503378B", "物流供应链建模与仿真", "08", "第09-16周", "周一", "2",
         "线上", "", "腾讯会议：773-9391-2699", "工程管理", "赵翠"],
    ]
    for r, row_vals in enumerate(examples, start=2):
        for col, val in enumerate(row_vals, start=1):
            ws.cell(row=r, column=col, value=val)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(TEMPLATE_HEADERS))}1"

    buf = io.BytesIO()
    wb.wb.save(buf)
    return buf.getvalue()


class _Wb:
    """openpyxl Workbook 的极简封装（模板生成用）。"""

    def __init__(self):
        from openpyxl import Workbook
        self.wb = Workbook()
        self.wb.remove(self.wb.active)

    def sheet(self, name: str):
        return self.wb.create_sheet(name)
