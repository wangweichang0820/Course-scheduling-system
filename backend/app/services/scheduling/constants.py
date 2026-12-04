"""排课模块的共享常量（不依赖数据库，可被任意子模块安全引用）。"""

from __future__ import annotations

from typing import Any

# 学期默认总周数（周次位图长度）
DEFAULT_TOTAL_WEEKS = 24

# ---------------------------------------------------------------------------
# 节次配置：默认上午 2 大节 + 下午 2 大节 + 傍晚 1 节 + 晚上 2 节，管理员可自行维护
# ---------------------------------------------------------------------------
DEFAULT_TIMESLOTS: list[dict[str, Any]] = [
    {"period": 1, "label": "第1节", "start": "08:00", "end": "09:50", "section": "上午"},
    {"period": 2, "label": "第2节", "start": "10:10", "end": "12:00", "section": "上午"},
    {"period": 3, "label": "第3节", "start": "12:10", "end": "14:00", "section": "下午"},
    {"period": 4, "label": "第4节", "start": "14:10", "end": "16:00", "section": "下午"},
    {"period": 5, "label": "第5节", "start": "16:20", "end": "18:10", "section": "傍晚"},
    {"period": 6, "label": "第6节", "start": "19:00", "end": "20:50", "section": "晚上"},
    {"period": 7, "label": "第7节", "start": "21:00", "end": "21:50", "section": "晚上"},
]

MAX_PERIOD = DEFAULT_TIMESLOTS[-1]["period"]
DAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
SECTION_OPTIONS = ["上午", "下午", "晚上"]
# 普通教室可由多媒体/阶梯教室替代
ROOM_FALLBACK = {
    "普通教室": ["多媒体教室", "阶梯教室"],
    "实验室": ["机房"],
    "机房": ["实验室"],
}

CONFLICT_LABEL = {
    "teacher": "教师时间冲突",
    "class": "班级时间冲突",
    "venue": "教室占用冲突",
}


def period_text(start: Any, end: Any) -> str:
    """节次区间文案：单节只写「第N节」，连排才写「第N-M节」。"""
    s = int(start or 0)
    e = int(end or start or 0)
    return f"第{s}节" if s == e else f"第{s}-{e}节"
