"""排课导出：按教务「排课导入」模板的 23 列输出 xlsx。

两个模板（全日制 / 非全日制）列结构完全一致，导出时按教学任务的
授课形式自动填「是否全日制」，因此同一份代码即可覆盖两个模板。

一行 = 一个上课时段。未排课的教学任务不输出（模板本身也是只含已排时段）；
除「上课周次码」「研究生课容量」外各列都相同的记录合并为一行——同一班级单双周
分两条排、以及合班课程出现在多张排课单里，都会并成一行，周次码取并集、
容量按去重后的开课班级人数汇总。
"""

from __future__ import annotations

import io
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.models import (
    Building,
    Campus,
    ClassRoom,
    Course,
    ScheduleSheet,
    ScheduleSlot,
    Teacher,
    TeachingTask,
    TeachingTaskClass,
    TeachingTaskTeacher,
    Venue,
)

# 导出列：严格按教务「排课导入」模板表头顺序
EXPORT_HEADERS = [
    "课程号", "课程名", "课序号", "是否全日制", "授课总学时",
    "教师号1", "教师名1", "教师号2", "教师名2", "排课批次",
    "研究生课容量", "本科生课容量",
    "上课星期", "上课节次", "持续节次", "上课周次码",
    "上课地点", "备注", "校区", "选课限制说明",
    "优先级", "是否可选", "是否可退",
]

# 排课批次默认值（导出弹窗可改，不落库）
DEFAULT_BATCH = "20研究生专业课（海淀专硕）"

# 未指定场地/校区时的兜底校区（教务模板要求「校区」列非空）
DEFAULT_CAMPUS = "海淀西校区"

# 教务模板固定按 24 个教学周给「上课周次码」留位，不足 24 位尾部补 0
WEEK_CODE_LENGTH = 24

# 合并口径：除「上课周次码」「研究生课容量」外各列都相同（课程/教师/星期/节次/
# 持续节次/地点/校区…）时视为同一节课，周次码取并集、容量按去重班级人数汇总。
# 覆盖两种情况：同一班级单双周分两条排、合班课程出现在多张排课单里。
WEEK_CODE_INDEX = EXPORT_HEADERS.index("上课周次码")
CAPACITY_INDEX = EXPORT_HEADERS.index("研究生课容量")
MERGE_EXCLUDE_INDEXES = {WEEK_CODE_INDEX, CAPACITY_INDEX}

HEADER_FILL = PatternFill("solid", fgColor="DDEBF7")
HEADER_FONT = Font(bold=True, color="1F4E78")


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _week_code(pattern: str, slot: ScheduleSlot) -> str:
    """周次码：优先使用位图；缺失时按起止周生成，统一补齐到 24 位（尾部补 0）。"""
    code = _text(pattern)
    if not code:
        start, end = _int(slot.start_week), _int(slot.end_week)
        if start and end:
            code = "".join("1" if start <= w <= end else "0" for w in range(1, WEEK_CODE_LENGTH + 1))
    # 已排周次超出 24 周的历史数据保留原长度，不做截断
    if code and len(code) < WEEK_CODE_LENGTH:
        code = code.ljust(WEEK_CODE_LENGTH, "0")
    return code


def _merge_week_codes(a: str, b: str) -> str:
    """周次码合并：同一节课的多条记录取周次并集（逐位取 1）。"""
    size = max(len(a), len(b))
    a, b = a.ljust(size, "0"), b.ljust(size, "0")
    return "".join("1" if a[i] == "1" or b[i] == "1" else "0" for i in range(size))


def _is_full_time(task: TeachingTask, cls: ClassRoom | None) -> str:
    class_form = _text(task.class_form) or (_text(cls.class_form) if cls else "")
    if class_form:
        return "是" if class_form == "全日制" else "否"
    return "是" if _text(task.study_mode) == "全日制" else "否"


def _remark(task: TeachingTask, slot: ScheduleSlot) -> str:
    """线上课备注写腾讯会议链接（模板写法），线下课取教学任务备注。"""
    url = _text(slot.online_url)
    if url:
        if url.startswith("#"):
            return url
        if "腾讯会议" in url:
            return f"#{url}"
        return f"#腾讯会议：{url}"
    return _text(task.remark)


def _room(slot: ScheduleSlot, venue: Venue | None) -> str:
    return _text(slot.room_name) or (_text(venue.room_no) if venue else "") or _text(slot.class_location)


def _campus(slot: ScheduleSlot, campus: Campus | None) -> str:
    """校区：优先取场地所属楼栋的校区，其次取记录上的校区，都没有时按主校区填充。

    教务导入模板要求「校区」列非空，未选场地的历史记录先统一落到海淀西校区。
    """
    return (_text(campus.name) if campus else "") or _text(slot.campus) or DEFAULT_CAMPUS


def export_schedule_xlsx(
    db: Session, sheet_ids: list[int], batch: str = DEFAULT_BATCH,
) -> bytes:
    """导出指定排课单的排课记录，返回 xlsx 字节流。"""
    batch_text = _text(batch) or DEFAULT_BATCH
    teacher2 = aliased(Teacher)

    stmt = (
        select(
            ScheduleSlot, ScheduleSheet, ClassRoom, TeachingTask, Course,
            Teacher, teacher2, Venue, Building, Campus,
        )
        .join(ScheduleSheet, ScheduleSheet.id == ScheduleSlot.sheet_id)
        .outerjoin(ClassRoom, ClassRoom.id == ScheduleSheet.class_id)
        .join(TeachingTask, TeachingTask.id == ScheduleSlot.task_id)
        .outerjoin(Course, Course.id == TeachingTask.course_id)
        .outerjoin(Teacher, Teacher.id == TeachingTask.teacher_id)
        .outerjoin(teacher2, teacher2.id == TeachingTask.teacher2_id)
        .outerjoin(Venue, Venue.id == ScheduleSlot.venue_id)
        .outerjoin(Building, Building.id == Venue.building_id)
        .outerjoin(Campus, Campus.id == Building.campus_id)
        .where(ScheduleSlot.sheet_id.in_(sheet_ids))
        # 同一排课单内按教学任务成组，便于和教务模板的课程分组保持一致
        .order_by(
            ScheduleSlot.sheet_id, ScheduleSlot.task_id,
            ScheduleSlot.day_of_week, ScheduleSlot.start_period, ScheduleSlot.id,
        )
    )

    rows = db.execute(stmt).all()
    # 旧数据里第二位老师可能只写在授课教师关联表中，这里按任务预取做兜底
    links: dict[int, list[Teacher]] = {}
    task_ids = {row[3].id for row in rows}
    if task_ids:
        for task_id, link_teacher in db.execute(
            select(TeachingTaskTeacher.task_id, Teacher)
            .join(Teacher, Teacher.id == TeachingTaskTeacher.teacher_id)
            .where(TeachingTaskTeacher.task_id.in_(task_ids))
            .order_by(TeachingTaskTeacher.task_id, TeachingTaskTeacher.sort_order,
                      TeachingTaskTeacher.id)
        ).all():
            links.setdefault(task_id, []).append(link_teacher)

    # 课程容量 = 开课班级预设的班级人数之和（与教学任务表单口径一致）；
    # 教学任务表上的 capacity 只有手工保存过表单才会有值，导入数据多为 0
    open_class_capacity: dict[int, int] = {}
    task_class_ids: dict[int, list[int]] = {}
    if task_ids:
        for task_id, total in db.execute(
            select(TeachingTaskClass.task_id, func.sum(ClassRoom.student_count))
            .join(ClassRoom, ClassRoom.id == TeachingTaskClass.class_id)
            .where(TeachingTaskClass.task_id.in_(task_ids))
            .group_by(TeachingTaskClass.task_id)
        ).all():
            open_class_capacity[task_id] = _int(total)
        for task_id, class_id in db.execute(
            select(TeachingTaskClass.task_id, TeachingTaskClass.class_id)
            .where(TeachingTaskClass.task_id.in_(task_ids))
        ).all():
            task_class_ids.setdefault(task_id, []).append(class_id)
    # 合并后按「去重班级」重新汇总容量，避免同一任务出现在多张排课单时被重复累加
    class_counts = {
        cid: _int(count)
        for cid, count in db.execute(select(ClassRoom.id, ClassRoom.student_count)).all()
    }

    def capacity_of(task: TeachingTask) -> int:
        """优先按开课班级人数汇总，其次用教学任务上已存的容量口径。"""
        return (open_class_capacity.get(task.id)
                or _int(task.capacity)
                or _int(task.capacity_pg)
                or _int(task.student_count))

    wb = Workbook()
    ws = wb.active
    ws.title = "排课导出"
    ws.append(EXPORT_HEADERS)
    for idx in range(1, len(EXPORT_HEADERS) + 1):
        cell = ws.cell(row=1, column=idx)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"
    ws.row_dimensions[1].height = 30

    merged: dict[tuple, dict[str, Any]] = {}
    for slot, _sheet, cls, task, course, teacher, teacher2_row, venue, _building, campus in rows:
        # 负责教师缺失时取关联表第一位；教师2缺失时取关联表中另一位
        task_links = links.get(task.id, [])
        primary = teacher or (task_links[0] if task_links else None)
        second = teacher2_row or next(
            (t for t in task_links if primary is None or t.id != primary.id), None
        )
        lessons = _int(slot.end_period) - _int(slot.start_period) + 1
        row = [
            _text(course.code) if course else "",
            _text(course.name) if course else "",
            _text(task.section_no),
            _is_full_time(task, cls),
            _int(task.total_hours) or (_int(course.hours) if course else 0),
            _text(primary.teacher_no) if primary else "",
            _text(primary.name) if primary else "",
            _text(second.teacher_no) if second else "",
            _text(second.name) if second else "",
            batch_text,
            capacity_of(task),
            0,
            _int(slot.day_of_week),
            _int(slot.start_period),
            max(lessons, 0),
            _week_code(slot.week_pattern, slot),
            _room(slot, venue),
            _remark(task, slot),
            _campus(slot, campus),
            _text(task.restriction),
            1,
            True,
            True,
        ]
        # 除「上课周次码」「研究生课容量」外各列一致即视为同一节课（合班/分单双周），
        # 周次码取并集、容量按去重后的开课班级人数汇总
        key = tuple(v for i, v in enumerate(row) if i not in MERGE_EXCLUDE_INDEXES)
        entry = merged.get(key)
        class_ids = set(task_class_ids.get(task.id) or ([cls.id] if cls else []))
        if entry is None:
            merged[key] = {"row": row, "classes": class_ids}
            continue
        entry["row"][WEEK_CODE_INDEX] = _merge_week_codes(
            str(entry["row"][WEEK_CODE_INDEX]), str(row[WEEK_CODE_INDEX])
        )
        entry["classes"] |= class_ids

    for entry in merged.values():
        row = entry["row"]
        total = sum(class_counts.get(cid, 0) for cid in entry["classes"])
        if total:
            row[CAPACITY_INDEX] = total
        ws.append(row)

    widths = {
        "课程号": 14, "课程名": 30, "课序号": 8, "是否全日制": 11, "授课总学时": 11,
        "教师号1": 12, "教师名1": 11, "教师号2": 12, "教师名2": 11, "排课批次": 28,
        "研究生课容量": 13, "本科生课容量": 13, "上课星期": 9, "上课节次": 9,
        "持续节次": 9, "上课周次码": 28, "上课地点": 18, "备注": 32, "校区": 14,
        "选课限制说明": 36, "优先级": 8, "是否可选": 9, "是否可退": 9,
    }
    for idx, header in enumerate(EXPORT_HEADERS, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = widths.get(header, 12)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_filename_label(db: Session, sheet: ScheduleSheet | None, class_form: str, semester: str) -> str:
    """导出文件名主体：单张用「班级_排课单_学期」，合并用「班型_学期」。"""
    if sheet is None:
        return "_".join(x for x in (class_form, semester) if x)
    cls = db.get(ClassRoom, sheet.class_id) if sheet.class_id else None
    parts = [cls.name if cls else "", sheet.name, sheet.semester or ""]
    return "_".join(x for x in parts if x)
