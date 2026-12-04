"""排课辅助查询：教学任务列表与学期校历。"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin, staff_department_ids
from app.database import get_db
from app.models import ClassRoom, ScheduleSheet, ScheduleSheetTask, Semester, TeachingTask, User
from app.models.holiday import month_calendar, semester_calendar
from app.services.record_serialize import preload_for_list, serialize
from app.services.scheduling import (
    SEASON_OPTIONS,
    filter_tasks_by_class_form,
    semester_payload,
)
from app.services.scheduling.progress import apply_progress, count_progress
from app.services.scheduling.week_skips import (
    current_week as skip_current_week,
    holiday_candidates,
    normalize_skips,
    parse_skips,
    preview_rows,
    walk_weeks,
)

router = APIRouter()


@router.get("/tasks")
def tasks(
    semester: str = "",
    keyword: str = "",
    class_id: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """排课用的教学任务列表（带排课进度）。

    班级排课页传入 class_id 时，进度只统计该班级的安排（同一门课排给多个班级时，
    每个班级各自有独立的「已排次数」）。
    学院教务员只能看到本院排课单挂载的教学任务（任务本身不带班级，
    通过「排课单 → 班级 → 学院」间接归属）。
    """
    stmt = select(TeachingTask)
    if semester:
        stmt = stmt.where(TeachingTask.semester == semester)
    dept_ids = staff_department_ids(user)
    dept_task_ids: set[int] | None = None
    if dept_ids is not None:
        if not dept_ids:
            return {"items": [], "total": 0, "semester_fallback": False}
        dept_class_ids = db.execute(
            select(ClassRoom.id).where(ClassRoom.department_id.in_(dept_ids))
        ).scalars().all()
        if not dept_class_ids:
            return {"items": [], "total": 0, "semester_fallback": False}
        dept_task_ids = set(db.execute(
            select(ScheduleSheetTask.task_id)
            .join(ScheduleSheet, ScheduleSheetTask.sheet_id == ScheduleSheet.id)
            .where(ScheduleSheet.class_id.in_(dept_class_ids))
        ).scalars().all())
        if not dept_task_ids:
            return {"items": [], "total": 0, "semester_fallback": False}
        stmt = stmt.where(TeachingTask.id.in_(dept_task_ids))
    rows = list(db.execute(stmt).scalars().all())
    rows = filter_tasks_by_class_form(db, rows, class_id)
    # 兜底：按学期过滤后无结果、但指定了班级（多见于排课单绑定的学期与教学任务
    # 实际所在学期不一致），放宽学期限制，回退为该班级的全部教学任务，保证「选择
    # 教学任务」始终可用，而不是给出空列表让人无法选取。
    semester_fallback = False
    if not rows and semester and class_id:
        semester_fallback = True
        fallback = list(db.execute(select(TeachingTask)).scalars().all())
        if dept_task_ids is not None:
            fallback = [r for r in fallback if r.id in dept_task_ids]
        rows = filter_tasks_by_class_form(db, fallback, class_id)
    preload = preload_for_list("teaching_task", db, rows)
    items = [serialize("teaching_task", t, db, preload) for t in rows]
    if class_id and rows:
        _apply_class_progress(db, items, semester, class_id)
    items = _filter_by_keyword(items, keyword)
    items.sort(key=lambda x: x.get("course_name") or "")
    return {"items": items, "total": len(items), "semester_fallback": semester_fallback}


def _apply_class_progress(db: Session, items: list[dict], semester: str, class_id: int) -> None:
    """按班级重算每条教学任务的已排次数、已排课时与排课状态。"""
    sessions, periods = count_progress(
        db, [i["id"] for i in items], semester=semester, class_id=class_id
    )
    apply_progress(items, sessions, periods, with_status=True)


def _filter_by_keyword(items: list[dict], keyword: str) -> list[dict]:
    if not keyword:
        return items
    kw = keyword.lower()
    keys = ("course_name", "teacher_name", "class_name", "task_name")
    return [i for i in items if any(kw in str(i.get(k, "")).lower() for k in keys)]


@router.get("/calendar")
def calendar(
    semester: str = "",
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """学期校历：同时给出学期信息、按月分组的日历与按周展开的视图。

    `months` 供前端渲染月份卡片，`calendar` 保留按周视图，
    每天都带 kind（法定假日 / 调休上班日 / 周末 / 工作日）用于着色。
    学期配置了周次顺延区间时，周次按「每 7 个非顺延天一周」计算。
    """
    if not semester:
        stmt = select(Semester).where(Semester.is_current == 1).order_by(Semester.code.desc())
        rows = db.execute(stmt).scalars().all()
        if not rows:
            rows = db.execute(select(Semester).order_by(Semester.code.desc())).scalars().all()
        semester = rows[0].code if rows else ""
    sem = db.execute(select(Semester).where(Semester.code == semester)).scalars().first()
    weeks = sem.weeks if sem else 20
    start = sem.start_date if sem and sem.start_date else ""
    skips = parse_skips(sem.week_skips if sem else "")
    return {
        "semester": semester,
        "info": semester_payload(sem),
        "start_date": start,
        "end_date": sem.end_date if sem else "",
        "weeks": weeks,
        "current_week": skip_current_week(start, skips),
        "seasons": SEASON_OPTIONS,
        "months": month_calendar(db, start, weeks, sem.end_date if sem else "", skips),
        "calendar": semester_calendar(db, start, weeks, skips),
    }


def _semester_or_404(db: Session, semester: str) -> Semester:
    sem = db.execute(
        select(Semester).where(Semester.code == semester)
    ).scalars().first()
    if sem is None:
        raise HTTPException(status_code=404, detail="学期不存在")
    return sem


def _weeks_payload(db: Session, sem: Semester) -> dict:
    """周次维护弹窗的数据：当前顺延区间、法定假日候选、顺延前后周次对照。"""
    skips = parse_skips(sem.week_skips)
    start = sem.start_date or ""
    if not start:
        return {
            "semester": sem.code,
            "weeks": sem.weeks,
            "start_date": "",
            "end_date": sem.end_date or "",
            "skips": skips,
            "candidates": [],
            "preview": [],
        }
    return {
        "semester": sem.code,
        "weeks": sem.weeks,
        "start_date": start,
        "end_date": sem.end_date or "",
        "skips": skips,
        "candidates": holiday_candidates(db, start, sem.weeks),
        "preview": preview_rows(start, sem.weeks, skips),
    }


class WeeksIn(BaseModel):
    skips: list[dict] = []


@router.get("/weeks")
def weeks_detail(
    semester: str = "",
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """周次维护数据（校历页弹窗用）：顺延区间 + 法定假日候选 + 前后对照。"""
    sem = _semester_or_404(db, semester)
    return _weeks_payload(db, sem)


@router.put("/weeks")
def save_weeks(
    payload: WeeksIn,
    semester: str = "",
    db: Session = Depends(get_db),
    current: User = Depends(require_admin),
):
    """保存周次顺延区间（管理员）。

    区间内的假期不计教学周次、后续周次顺延；学期结束日期同步顺延到
    「第 weeks 周的最后一个非顺延天」，保证「当前学期」判定与校历一致。
    """
    sem = _semester_or_404(db, semester)
    try:
        skips = normalize_skips(payload.skips)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    sem.week_skips = json.dumps(skips, ensure_ascii=False) if skips else ""
    # 顺延后学期结束日期 = 第 weeks 周最后一个非顺延天（未设开学日期时不改）
    if sem.start_date:
        try:
            _, _, term_last = walk_weeks(sem.start_date, sem.weeks, skips)
            sem.end_date = term_last.isoformat()
        except ValueError:
            pass
    db.commit()
    db.refresh(sem)
    return _weeks_payload(db, sem)
