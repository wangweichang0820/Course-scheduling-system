"""排课领域服务。

按功能拆分为若干子模块，`__init__` 统一再导出，外部仍可直接
`from app.services.scheduling import xxx`。

- constants：共享常量（节次默认值、星期、冲突文案等）
- weeks     ：周次位图与重叠判断
- timeslots ：作息节次配置维护
- semester  ：学期标识与学期记录
- serialize ：排课记录 / 教学任务序列化
- conflicts ：硬冲突检测
- timetable ：课表查询与排课概览
"""

from .conflicts import (
    detect_conflicts,
    find_all_conflicts,
)
from .constants import (
    CONFLICT_LABEL,
    DAYS,
    DEFAULT_TIMESLOTS,
    DEFAULT_TOTAL_WEEKS,
    MAX_PERIOD,
    ROOM_FALLBACK,
    SECTION_OPTIONS,
)
from .semester import (
    SEASON_OPTIONS,
    SEASON_TERM_NO,
    SEMESTER_REF_MODELS,
    build_semester_code,
    current_semester,
    ensure_semester,
    next_semester,
    normalize_semester_code,
    parse_semester_code,
    prepare_semester_payload,
    rename_semester_references,
    semester_payload,
    semester_weeks,
    upcoming_semester,
)
from .semester import semesters as list_semesters
from .serialize import (
    filter_tasks_by_class_form,
    serialize_slot,
    slot_class_id,
    task_program_names,
    task_teacher_ids,
    task_teacher_names,
)
from .timeslots import (
    get_timeslots,
    max_period,
    reset_timeslots,
    save_timeslots,
)
from .timetable import get_overview, get_timetable
from .weeks import (
    normalize_slot_weeks,
    pattern_from_range,
    slot_brief,
    time_overlap,
    week_set,
    weeks_from_pattern,
    weeks_overlap,
    weeks_text,
    weeks_text_from_pattern,
    with_weeks,
)

__all__ = [
    # constants
    "CONFLICT_LABEL", "DAYS", "DEFAULT_TIMESLOTS",
    "DEFAULT_TOTAL_WEEKS", "MAX_PERIOD", "ROOM_FALLBACK", "SECTION_OPTIONS",
    # weeks
    "normalize_slot_weeks", "pattern_from_range", "slot_brief", "time_overlap",
    "week_set", "weeks_from_pattern", "weeks_overlap", "weeks_text",
    "weeks_text_from_pattern", "with_weeks",
    # timeslots
    "get_timeslots", "max_period", "reset_timeslots", "save_timeslots",
    # semester
    "SEASON_OPTIONS", "SEASON_TERM_NO", "SEMESTER_REF_MODELS", "build_semester_code",
    "current_semester", "ensure_semester", "next_semester", "normalize_semester_code",
    "parse_semester_code", "prepare_semester_payload", "rename_semester_references",
    "semester_payload", "semester_weeks", "upcoming_semester", "list_semesters", "semesters",
    # serialize
    "serialize_slot", "slot_class_id", "task_program_names", "task_teacher_ids",
    "task_teacher_names", "filter_tasks_by_class_form",
    # conflicts
    "detect_conflicts", "find_all_conflicts",
    # timetable
    "get_overview", "get_timetable",
]

# 兼容旧引用：外部按 `semesters` 这个名字从本包取学期列表
semesters = list_semesters
