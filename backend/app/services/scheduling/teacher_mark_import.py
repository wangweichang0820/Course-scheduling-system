"""外部课表导入：把教务系统导出的教师课表 xlsx 解析成「其他」标注预览行。

这类课程（本科/学硕等）不在本校教学任务里，不能走教学任务/排课单导入，
以免污染排课数据；这里只解析成标注预览，管理员在弹窗里审核编辑后
才落 `teacher_week_marks`（label=其他，课程明细存 extra JSON）。

文件格式约定（与样例 1078.xlsx 一致）：
- 文件名主干 = 教师工号；
- 首行标题含「XXXX-XXXX学年第N学期」；
- 表头行含「星期一…星期日」；首列「第N节」+ 时间区间；
- 课程格文本：课号 课序号 / 课程名 / 第XX-YY周 地点，一格可含多个课程块。

节次按时间匹配系统节次配置（样例与系统完全一致），匹配不上退回节次号；
周次解析支持「第01-08周」「第1-8、10-16周」等多段写法，解析不出则标错误行，
由管理员在审核弹窗用周次选择器补齐，不做过度猜测。
"""

from __future__ import annotations

import io
import re
from typing import Any

from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Semester, Teacher, TeacherWeekMark

from .timeslots import get_timeslots

# 导入课程统一标签与配色（琥珀色，区别于本科课程紫 / 学硕课程青）
IMPORT_LABEL = "其他"
IMPORT_COLOR = "#d97706"
IMPORT_PRESET = "import"

_DAY_CHARS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 7, "天": 7}
_HEADER_RE = re.compile(r"^(?:星期|周)\s*([一二三四五六日天])$")
_PERIOD_RE = re.compile(r"第\s*(\d+)\s*节")
_TIME_RE = re.compile(r"(\d{1,2}:\d{2})\s*[-–~至]\s*(\d{1,2}:\d{2})")
# 课号 + 课序号，如「M303279B 01」
_CODE_RE = re.compile(r"^([A-Za-z][A-Za-z0-9]*)\s+(\d{1,3})$")
# 周次段：第01-08周 / 第3周 / 第1-8、10-16周，以及教务常见的
# 单「第」字 + 逗号列举：第02, 04, 06, 08, 10, 12, 14, 16周
_WEEK_SEG_RE = re.compile(
    r"第\s*(\d{1,2}(?:\s*[-–~至]\s*\d{1,2})?"
    r"(?:\s*[,，、;；]\s*\d{1,2}(?:\s*[-–~至]\s*\d{1,2})?)*)\s*周"
)
# 列举里的单项：数字或区间
_WEEK_ITEM_RE = re.compile(r"(\d{1,2})(?:\s*[-–~至]\s*(\d{1,2}))?")
_SEMESTER_RE = re.compile(r"(\d{4}\s*[-–]\s*\d{4})\s*学年\s*第\s*([一二三123])\s*学期")
_TERM_NO = {"一": 1, "二": 2, "三": 3, "1": 1, "2": 2, "3": 3}
# 教务导出里的占位地点文本，视同没有地点
_LOC_PLACEHOLDERS = {"未设置地点", "无", "没有", "-", "—", "待定"}


def _clean_location(text: str) -> str:
    text = (text or "").strip()
    return "" if text in _LOC_PLACEHOLDERS else text


def _norm_time(text: str) -> str:
    """「8:00」→「08:00」，与节次配置的 HH:MM 口径对齐。"""
    parts = text.strip().split(":")
    if len(parts) != 2:
        return text.strip()
    return f"{int(parts[0]):02d}:{int(parts[1]):02d}"


def _map_period(file_start: str, file_end: str, period_no: int, slots: list[dict]) -> tuple[int, int]:
    """文件节次 → 系统节次区间：时间精确匹配优先，区间重叠兜底，再退回节次号。"""
    if file_start and file_end:
        for t in slots:
            if _norm_time(str(t.get("start") or "")) == file_start and _norm_time(str(t.get("end") or "")) == file_end:
                return int(t["period"]), int(t["period"])
        covered = [
            int(t["period"]) for t in slots
            if str(t.get("start") or "") < file_end and str(t.get("end") or "") > file_start
        ]
        if covered:
            return min(covered), max(covered)
    return period_no, period_no


def _weeks_to_pattern(weeks: list[int], total: int) -> str:
    length = max(total, max(weeks) if weeks else 0)
    bits = ["0"] * length
    for w in weeks:
        if 1 <= w <= length:
            bits[w - 1] = "1"
    return "".join(bits)


def _parse_week_line(line: str) -> tuple[list[int], str]:
    """从「第01-08周 海淀西校区, 思源西楼, SX501」或
    「第02, 04, …, 16周 地点」里取周次集合与剩余地点文本。"""
    weeks: set[int] = set()
    for m in _WEEK_SEG_RE.finditer(line):
        for part in re.split(r"[,，、;；]", m.group(1)):
            im = _WEEK_ITEM_RE.search(part)
            if not im:
                continue
            a = int(im.group(1))
            b = int(im.group(2) or a)
            weeks.update(range(min(a, b), max(a, b) + 1))
    location = _WEEK_SEG_RE.sub("", line).strip(" ,，、;；\t")
    return sorted(weeks), location


def _parse_cell_blocks(text: str) -> list[dict[str, Any]]:
    """把一个课程格拆成课程块：课号行起头、周次行收尾，空行也作块边界。

    地点兼容两种排版：跟周次同行（「第1-8周 地点」），或周次行后独立成行；
    独立地点行回填到上一块，不另起新课程块（避免产生「未解析出周次」垃圾行）。
    地点缺失不影响解析，留空即可。
    """
    blocks: list[dict[str, Any]] = []
    cur: dict[str, Any] = {"course_code": "", "section_no": "", "name_parts": [], "weeks": [], "location": ""}
    # 周次行收尾且地点为空的上一块：等待可能的独立地点行回填
    pending_loc: dict[str, Any] | None = None

    def close() -> None:
        nonlocal cur
        name = "".join(cur["name_parts"]).strip()
        if name or cur["course_code"] or cur["weeks"]:
            blocks.append({
                "course_code": cur["course_code"],
                "section_no": cur["section_no"],
                "course_name": name,
                "weeks": cur["weeks"],
                "location": cur["location"],
            })
        cur = {"course_code": "", "section_no": "", "name_parts": [], "weeks": [], "location": ""}

    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            close()
            pending_loc = None
            continue
        code_m = _CODE_RE.match(line)
        if code_m:
            # 新课号意味着新课程块（上一块可能缺周次行，先收尾保留待人工补）
            if cur["course_code"] or cur["name_parts"]:
                close()
            pending_loc = None
            cur["course_code"] = code_m.group(1)
            cur["section_no"] = code_m.group(2)
            continue
        if _WEEK_SEG_RE.search(line):
            weeks, location = _parse_week_line(line)
            cur["weeks"] = weeks
            cur["location"] = _clean_location(location)
            close()
            pending_loc = blocks[-1] if blocks and not blocks[-1]["location"] else None
            continue
        if pending_loc is not None and not cur["course_code"] and not cur["name_parts"]:
            # 独立地点行：回填上一块地点
            pending_loc["location"] = _clean_location(f"{pending_loc['location']} {line}")
            continue
        cur["name_parts"].append(line)
    close()
    return blocks


def _guess_semester(db: Session, title: str) -> tuple[str, str, int]:
    """标题 → (学期原文, 系统学期 code, 学期周数)；查不到学期时 code 留空。"""
    m = _SEMESTER_RE.search(title or "")
    if not m:
        return title or "", "", 24
    year = re.sub(r"\s+", "", m.group(1)).replace("–", "-")
    term = _TERM_NO[m.group(2)]
    row = db.execute(
        select(Semester).where(Semester.academic_year == year, Semester.term_no == term)
    ).scalars().first()
    if row is None:
        return title, "", 24
    return title, row.code, int(row.weeks or 24)


def parse_timetable_workbook(
    filename: str, content: bytes, db: Session, *, file_index: int = 0
) -> dict[str, Any]:
    """解析一份外部课表，返回文件摘要 + 预览行（不落库）。"""
    stem = re.sub(r"\.(xlsx|xls)$", "", (filename or "").strip(), flags=re.I)
    meta: dict[str, Any] = {
        "file": filename, "file_index": file_index,
        "teacher_no": stem, "teacher_id": 0, "teacher_name": "",
        "semester_raw": "", "semester_guess": "", "rows": [], "errors": [],
    }
    teacher = db.execute(select(Teacher).where(Teacher.teacher_no == stem)).scalars().first()
    if teacher is None:
        meta["errors"].append(f"工号「{stem}」未匹配到教师，请在审核列表里手动指定")
    else:
        meta["teacher_id"] = teacher.id
        meta["teacher_name"] = teacher.name

    try:
        wb = load_workbook(io.BytesIO(content), data_only=True)
    except Exception:
        meta["errors"].append("文件无法读取，请确认是 .xlsx 格式")
        return meta
    ws = wb.worksheets[0]
    grid = [[("" if c is None else str(c).strip()) for c in row]
            for row in ws.iter_rows(values_only=True)]

    # 标题：表头行之前第一个非空文本
    header_ri, day_cols = -1, {}
    for ri, row in enumerate(grid[:12]):
        cols = {ci: _DAY_CHARS[m.group(1)] for ci, cell in enumerate(row)
                if (m := _HEADER_RE.match(cell))}
        if len(cols) >= 2:
            header_ri, day_cols = ri, cols
            break
        for cell in row:
            if cell and not meta["semester_raw"]:
                meta["semester_raw"] = cell
    if header_ri < 0:
        meta["errors"].append("未找到「星期X」表头行，无法识别课表结构")
        return meta

    raw_title, guess, total_weeks = _guess_semester(db, meta["semester_raw"])
    meta["semester_raw"], meta["semester_guess"] = raw_title, guess
    slots = get_timeslots(db)

    # 已有「其他」标注：同学期 + 教师 + 星期 + 节次 + 位图 + 课号 视为重复
    existing: list[TeacherWeekMark] = []
    if teacher is not None and guess:
        existing = list(db.execute(
            select(TeacherWeekMark).where(
                TeacherWeekMark.teacher_id == teacher.id,
                TeacherWeekMark.semester == guess,
                TeacherWeekMark.label == IMPORT_LABEL,
            )
        ).scalars().all())

    def is_dup(day: int, start: int, end: int, pattern: str, code: str) -> bool:
        for r in existing:
            if (r.day_of_week == day and r.start_period == start and r.end_period == end
                    and r.week_pattern == pattern
                    and str((r.extra or {}).get("course_code") or "") == code):
                return True
        return False

    period_rows = 0
    for row in grid[header_ri + 1:]:
        first = row[0] if row else ""
        pm = _PERIOD_RE.search(first)
        if not pm:
            continue
        period_rows += 1
        period_no = int(pm.group(1))
        tm = _TIME_RE.search(first)
        f_start, f_end = (_norm_time(tm.group(1)), _norm_time(tm.group(2))) if tm else ("", "")
        start, end = _map_period(f_start, f_end, period_no, slots)
        for ci, day in day_cols.items():
            cell = row[ci] if ci < len(row) else ""
            if not cell:
                continue
            for block in _parse_cell_blocks(cell):
                weeks = block["weeks"]
                pattern = _weeks_to_pattern(weeks, total_weeks) if weeks else ""
                errors = []
                if not weeks:
                    errors.append("未解析出周次，请手动选择")
                if not block["course_name"]:
                    errors.append("未解析出课程名，请手动填写")
                meta["rows"].append({
                    "file_index": file_index, "file": filename,
                    "teacher_id": meta["teacher_id"], "teacher_no": stem,
                    "teacher_name": meta["teacher_name"],
                    "semester": guess, "semester_raw": raw_title,
                    "course_name": block["course_name"],
                    "course_code": block["course_code"],
                    "section_no": block["section_no"],
                    "day_of_week": day, "start_period": start, "end_period": end,
                    "week_pattern": pattern, "location": block["location"],
                    "remark": "", "duplicate": is_dup(day, start, end, pattern, block["course_code"]),
                    "errors": errors,
                })
    if not period_rows:
        meta["errors"].append("未找到「第N节」节次行，没有可导入的课程")
    elif not meta["rows"]:
        meta["errors"].append("课表里没有解析到课程文本")
    return meta