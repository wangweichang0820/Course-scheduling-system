"""教师周次标注的读写与校验（纯展示层色块，不参与排课计算）。

可见性口径在这里说清楚，API 层只负责按角色传参：
- 管理员：一学期全部标注；
- 教师：只能拿到 `teacher_id = 本人` 的标注，别人的标注在 SQL 层就被过滤掉，
  不依赖前端隐藏。
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Teacher, TeacherMarkTag, TeacherWeekMark
from app.models.teacher_mark import (
    MARK_LABEL_MAX_LEN,
    MARK_PRESETS,
    MARK_REMARK_MAX_LEN,
    TAG_LABEL_MAX_LEN,
)

from . import mark_conflicts
from .timeslots import max_period

_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
# 周次位图只允许 0/1，且至少要有一位是 1（全 0 的标注没有任何展示意义）
_PATTERN = re.compile(r"^[01]+$")

DEFAULT_TAG_COLOR = "#64748b"

# 外部课表导入课程的明细字段（存 extra JSON，不改表结构）；
# 白名单外的键一律丢弃，避免前端杂项进库
IMPORT_EXTRA_KEYS = ("source", "course_name", "course_code", "section_no", "location", "source_file")


def _clean_extra(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    out: dict[str, Any] = {}
    for key in IMPORT_EXTRA_KEYS:
        text = str(value.get(key) if value.get(key) is not None else "").strip()[:200]
        if text:
            out[key] = text
    return out


class MarkError(ValueError):
    """标注入参不合法，API 层换算成 400。"""


def _clean_text(value: Any, limit: int, field: str, required: bool = False) -> str:
    text = str(value if value is not None else "").strip()
    if required and not text:
        raise MarkError(f"{field}不能为空")
    if len(text) > limit:
        raise MarkError(f"{field}最长 {limit} 个字符")
    return text


def normalize_payload(db: Session, payload: dict[str, Any], *, semester: str, teacher_id: int) -> dict[str, Any]:
    """校验并整理一条标注的落库字段。"""
    out: dict[str, Any] = {}
    out["semester"] = _clean_text(semester, 32, "学期", required=True)
    if db.get(Teacher, teacher_id) is None:
        raise MarkError("请选择有效的任课老师")
    out["teacher_id"] = int(teacher_id)

    label = _clean_text(payload.get("label"), MARK_LABEL_MAX_LEN, "标签", required=True)
    color = str(payload.get("color") or "").strip()
    # preset 仅作回溯参考（自定义标签后是标签 id），不再做白名单校验
    preset = _clean_text(payload.get("preset"), 32, "预设项")
    if not _HEX_COLOR.match(color):
        # 颜色缺失/非法时回退：先按标签名取自定义标签色，再退默认灰，避免画不出色块
        tag = db.execute(
            select(TeacherMarkTag).where(TeacherMarkTag.label == label)
        ).scalars().first()
        color = (tag.color if tag else "") or DEFAULT_TAG_COLOR
    out["label"] = label
    out["color"] = color.lower()
    out["preset"] = preset

    try:
        day = int(payload.get("day_of_week") or 0)
        start = int(payload.get("start_period") or 0)
        end = int(payload.get("end_period") or start)
    except (TypeError, ValueError):
        raise MarkError("星期与节次必须是整数") from None
    if not 1 <= day <= 7:
        raise MarkError("星期只能是周一到周日")
    if start < 1:
        raise MarkError("请选择开始节次")
    limit = max_period(db) or 12
    if start > limit or end > limit:
        raise MarkError(f"节次超出节次设置（最多第 {limit} 节）")
    if end < start:
        end = start
    out["day_of_week"], out["start_period"], out["end_period"] = day, start, end

    pattern = str(payload.get("week_pattern") or "").strip()
    if not pattern or not _PATTERN.match(pattern):
        raise MarkError("请选择周次")
    if "1" not in pattern:
        raise MarkError("至少选择一个周次")
    out["week_pattern"] = pattern
    out["remark"] = _clean_text(payload.get("remark"), MARK_REMARK_MAX_LEN, "备注")
    out["extra"] = _clean_extra(payload.get("extra"))
    return out


def list_marks(
    db: Session,
    semester: str = "",
    teacher_id: int | None = None,
    teacher_ids: set[int] | None = None,
) -> list[dict[str, Any]]:
    """按学期 / 教师读标注；`teacher_ids` 用于教师视角的强制收敛。"""
    stmt = select(TeacherWeekMark)
    if semester:
        stmt = stmt.where(TeacherWeekMark.semester == semester.strip())
    if teacher_id:
        stmt = stmt.where(TeacherWeekMark.teacher_id == int(teacher_id))
    if teacher_ids is not None:
        if not teacher_ids:
            return []
        stmt = stmt.where(TeacherWeekMark.teacher_id.in_(teacher_ids))
    rows = list(db.execute(stmt).scalars().all())
    names = {
        t.id: t for t in db.execute(
            select(Teacher).where(Teacher.id.in_({r.teacher_id for r in rows} or {0}))
        ).scalars().all()
    }
    out = []
    ordered = sorted(rows, key=lambda x: (x.teacher_id, x.day_of_week, x.start_period, x.id))
    for r in ordered:
        t = names.get(r.teacher_id)
        out.append({
            # extra 携带导入课程明细（source/course_name/…），前端渲染「其他」标注要用
            **r.to_dict(),
            "teacher_name": t.name if t else "",
            "teacher_no": t.teacher_no if t else "",
        })
    # 教师时间冲突附载：标注/导入课程与系统排课单同教师同时间（星期+节次+周次）重叠
    conflicts = mark_conflicts.mark_conflicts_map(db, rows)
    for item, r in zip(out, ordered):
        item["conflicts"] = conflicts.get(r.id, [])
    return out


def create_mark(db: Session, payload: dict[str, Any], *, operator: str = "") -> dict[str, Any]:
    data = normalize_payload(
        db, payload, semester=payload.get("semester", ""), teacher_id=payload.get("teacher_id", 0)
    )
    # 老师不能同时在两个班级授课：与系统排课单做教师时间冲突校验
    err = mark_conflicts.time_conflict_error(
        db, int(data["teacher_id"]), data["semester"], int(data["day_of_week"]),
        int(data["start_period"]), int(data["end_period"]), data["week_pattern"],
    )
    if err:
        raise MarkError(f"教师时间冲突，无法保存标注：{err}")
    row = TeacherWeekMark(**data, created_by=(operator or "")[:64])
    db.add(row)
    db.commit()
    db.refresh(row)
    return row.to_dict()


def update_mark(db: Session, mark_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    row = db.get(TeacherWeekMark, mark_id)
    if row is None:
        raise MarkError("标注不存在")
    data = normalize_payload(
        db, payload,
        semester=payload.get("semester") or row.semester,
        teacher_id=payload.get("teacher_id") or row.teacher_id,
    )
    # 未传 extra 时保留原明细（手工改标签/周次不应抹掉导入课程信息）；
    # 传了则整体覆盖，让标注管理能清空课号 / 课序 / 地点等字段（合并会留下旧值）
    if payload.get("extra") is None:
        data["extra"] = dict(row.extra or {})
    # 时间位置（教师/学期/星期/节次/周次）变化时才重新做冲突校验，
    # 改标签/配色/备注不受既有冲突牵连
    old_time = (row.teacher_id, row.semester, row.day_of_week,
                row.start_period, row.end_period, row.week_pattern)
    new_time = (data["teacher_id"], data["semester"], data["day_of_week"],
                data["start_period"], data["end_period"], data["week_pattern"])
    if old_time != new_time:
        err = mark_conflicts.time_conflict_error(
            db, int(data["teacher_id"]), data["semester"], int(data["day_of_week"]),
            int(data["start_period"]), int(data["end_period"]), data["week_pattern"],
        )
        if err:
            raise MarkError(f"教师时间冲突，无法保存标注：{err}")
    for key, value in data.items():
        setattr(row, key, value)
    db.commit()
    db.refresh(row)
    return row.to_dict()


def delete_mark(db: Session, mark_id: int) -> bool:
    row = db.get(TeacherWeekMark, mark_id)
    if row is None:
        return False
    db.delete(row)
    db.commit()
    return True


# ---------------------------------------------------------------------------
# 自定义标签：管理员在标注管理弹窗里增删，标注记录存最终 label/color，删标签不动标注
# ---------------------------------------------------------------------------
def _tag_dict(row: TeacherMarkTag) -> dict[str, Any]:
    return {
        "id": row.id,
        "key": str(row.id),
        "label": row.label,
        "color": row.color,
        "sort_order": row.sort_order,
    }


def ensure_default_tags(db: Session) -> None:
    """标签表为空时播种默认两项（与 AUTO_SEED 无关，保证选择器永远有标签可用）。"""
    if db.execute(select(TeacherMarkTag).limit(1)).scalars().first() is not None:
        return
    for i, p in enumerate(MARK_PRESETS):
        db.add(TeacherMarkTag(label=p["label"], color=p["color"], sort_order=i, created_by="system"))
    db.commit()


def list_tags(db: Session) -> list[dict[str, Any]]:
    rows = db.execute(
        select(TeacherMarkTag).order_by(TeacherMarkTag.sort_order, TeacherMarkTag.id)
    ).scalars().all()
    return [_tag_dict(r) for r in rows]


def create_tag(db: Session, payload: dict[str, Any], *, operator: str = "") -> dict[str, Any]:
    label = _clean_text(payload.get("label"), TAG_LABEL_MAX_LEN, "标签名", required=True)
    exists = db.execute(
        select(TeacherMarkTag).where(TeacherMarkTag.label == label)
    ).scalars().first()
    if exists is not None:
        raise MarkError(f"标签「{label}」已存在")
    color = str(payload.get("color") or "").strip().lower()
    if not _HEX_COLOR.match(color):
        color = DEFAULT_TAG_COLOR
    last = db.execute(
        select(TeacherMarkTag.sort_order).order_by(TeacherMarkTag.sort_order.desc())
    ).scalars().first()
    row = TeacherMarkTag(
        label=label, color=color, sort_order=(last or 0) + 1, created_by=(operator or "")[:64]
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _tag_dict(row)


def delete_tag(db: Session, tag_id: int) -> bool:
    row = db.get(TeacherMarkTag, tag_id)
    if row is None:
        return False
    db.delete(row)
    db.commit()
    return True
