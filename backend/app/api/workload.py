"""Teacher workload statistics — read-only aggregated views, no new tables."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, and_
from sqlalchemy.orm import Session

from app.api.deps import require_staff
from app.database import get_db
from app.models import Course, Student, Teacher, TeachingTask

router = APIRouter(prefix="/workload", tags=["workload"])


@router.get("/summary")
def workload_summary(
    semester: Optional[str] = Query(None, description="学期，如 2026-2027 秋季；不传则返回所有教师聚合"),
    keyword: Optional[str] = Query(None, description="教师姓名/工号/课程名/学生 搜索"),
    page: int = 1,
    page_size: int = 20,
    db: Session = Depends(get_db),
    _user=Depends(require_staff),
):
    """Summary list — one row per teacher, with aggregated course hours & mentor students."""

    # --- base teachers ---
    q = select(Teacher).order_by(Teacher.id)
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar()
    kw = (keyword or "").strip()
    teachers_all = db.execute(select(Teacher).order_by(Teacher.id)).scalars().all()

    # --- teaching tasks grouped by teacher + class_form ---
    task_q = select(
        TeachingTask.teacher_id,
        TeachingTask.class_form,
        func.sum(TeachingTask.total_hours).label("hours"),
        func.count(TeachingTask.id).label("course_count"),
    )
    task_conds = []
    if semester:
        task_conds.append(TeachingTask.semester == semester)
    if kw:
        # match by teacher name/no OR course name
        course_match_teachers = set()
        c_rows = db.execute(
            select(TeachingTask.teacher_id)
            .join(Course, Course.id == TeachingTask.course_id, isouter=True)
            .where(Course.name.contains(kw))
            .distinct()
        ).scalars().all()
        course_match_teachers = set(c_rows)

    if task_conds:
        task_q = task_q.where(and_(*task_conds))
    task_q = task_q.group_by(TeachingTask.teacher_id, TeachingTask.class_form)
    task_rows = db.execute(task_q).all()

    # teacher_id -> {class_form -> {hours, course_count}}
    task_map: dict[int, dict[str, dict]] = {}
    for row in task_rows:
        tid, form, hours, cnt = row
        task_map.setdefault(tid, {})[form or "全日制"] = {
            "hours": float(hours or 0),
            "course_count": int(cnt or 0),
        }

    # --- course list per teacher ---
    course_q = select(
        TeachingTask.teacher_id,
        TeachingTask.class_form,
        TeachingTask.total_hours,
        TeachingTask.student_count,
        TeachingTask.section_no,
        Course.name.label("course_name"),
        Course.code.label("course_code"),
    ).join(Course, Course.id == TeachingTask.course_id, isouter=True)
    if semester:
        course_q = course_q.where(TeachingTask.semester == semester)
    course_rows = db.execute(course_q).all()

    teacher_courses: dict[int, list] = {}
    for row in course_rows:
        tid = row[0]
        teacher_courses.setdefault(tid, []).append({
            "course_name": row[5] or row[6] or "(未命名)",
            "course_code": row[6],
            "section_no": row[4],
            "class_form": row[1],
            "total_hours": float(row[2] or 0),
            "student_count": int(row[3] or 0),
            "adjusted_hours": round(float(row[2] or 0) * int(row[3] or 0) / 70.0, 2),
        })

    # --- mentor student counts + names ---
    mentor_q = select(
        Student.mentor_id,
        func.count(Student.id).label("cnt"),
    ).where(Student.mentor_id.isnot(None)).group_by(Student.mentor_id)
    mentor_rows = db.execute(mentor_q).all()
    mentor_map: dict[int, int] = {r[0]: int(r[1] or 0) for r in mentor_rows}

    # student names per mentor for tooltip display on summary page
    mentor_students_q = select(Student.mentor_id, Student.student_no, Student.name, Student.major).where(
        Student.mentor_id.isnot(None)
    )
    mentor_stu_rows = db.execute(mentor_students_q).all()
    mentor_stu_map: dict[int, list] = {}
    for mid, sno, nm, mj in mentor_stu_rows:
        mentor_stu_map.setdefault(mid, []).append({
            "student_no": sno, "name": nm, "major": mj,
        })

    # --- keyword filter ---
    filtered = []
    for t in teachers_all:
        full = task_map.get(t.id, {})
        ft = full.get("全日制", {"hours": 0, "course_count": 0})
        pt = full.get("非全日制", {"hours": 0, "course_count": 0})
        total_hours = ft["hours"] + pt["hours"]
        mentor_n = mentor_map.get(t.id, 0)

        if kw:
            hit = (
                kw in (t.name or "")
                or kw in (t.teacher_no or "")
                or t.id in course_match_teachers
                or kw in "".join(c.get("course_name", "") for c in teacher_courses.get(t.id, []))
            )
            if not hit:
                continue

        filtered.append({
            "teacher_id": t.id,
            "teacher_no": t.teacher_no,
            "name": t.name,
            "title": t.title,
            "email": t.email,
            "office": t.office,
            "full_time_hours": ft["hours"],
            "part_time_hours": pt["hours"],
            "total_hours": total_hours,
            "full_time_courses": ft["course_count"],
            "part_time_courses": pt["course_count"],
            "course_count": ft["course_count"] + pt["course_count"],
            "courses": teacher_courses.get(t.id, []),
            "mentor_students": mentor_n,
            "mentor_student_list": mentor_stu_map.get(t.id, []),
            "adjusted_total": round(sum(
                c.get("adjusted_hours", 0) for c in teacher_courses.get(t.id, [])
            ), 2),
        })

    total_filtered = len(filtered)
    start = (page - 1) * page_size
    page_items = filtered[start:start + page_size]

    return {
        "total": total_filtered,
        "page": page,
        "page_size": page_size,
        "semester": semester,
        "items": page_items,
    }


@router.get("/teacher/{teacher_id}")
def workload_teacher_detail(
    teacher_id: int,
    semester: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    _user=Depends(require_staff),
):
    """Detail page for one teacher: header + summary row + course list + mentor students."""

    t = db.get(Teacher, teacher_id)
    if not t:
        return {"error": "teacher not found"}

    # --- course tasks ---
    q = select(
        TeachingTask.id,
        TeachingTask.class_form,
        TeachingTask.total_hours,
        TeachingTask.student_count,
        TeachingTask.semester,
        TeachingTask.section_no,
        Course.name.label("course_name"),
        Course.code.label("course_code"),
    ).where(TeachingTask.teacher_id == teacher_id).join(
        Course, Course.id == TeachingTask.course_id, isouter=True
    )
    if semester:
        q = q.where(TeachingTask.semester == semester)
    task_rows = db.execute(q).all()

    courses = []
    ft_hours = pt_hours = 0.0
    for row in task_rows:
        form = row[1] or "全日制"
        h = float(row[2] or 0)
        sc = int(row[3] or 0)
        adj = round(h * sc / 70.0, 2)
        if form == "全日制":
            ft_hours += h
        else:
            pt_hours += h
        courses.append({
            "task_id": row[0],
            "class_form": form,
            "semester": row[4],
            "section_no": row[5],
            "course_name": row[6] or row[7] or "(未命名)",
            "course_code": row[7],
            "total_hours": h,
            "student_count": sc,
            "teacher_hours": h,
            "adjusted_hours": adj,
        })

    # --- mentor students ---
    stu_q = select(Student).where(Student.mentor_id == teacher_id).order_by(Student.student_no)
    stu_rows = db.execute(stu_q).scalars().all()
    students = []
    for s in stu_rows:
        students.append({
            "student_id": s.id,
            "student_no": s.student_no,
            "name": s.name,
            "major": s.major,
            "department": s.department,
            "study_mode": s.study_mode,
            "enroll_date": s.enroll_date,
        })

    summary = {
        "teacher_id": t.id,
        "teacher_no": t.teacher_no,
        "name": t.name,
        "title": t.title,
        "full_time_hours": round(ft_hours, 2),
        "part_time_hours": round(pt_hours, 2),
        "total_hours": round(ft_hours + pt_hours, 2),
        "course_count": len(courses),
        "mentor_students": len(students),
        "adjusted_total": round(sum(c["adjusted_hours"] for c in courses), 2),
    }

    return {
        "teacher": {
            "id": t.id,
            "teacher_no": t.teacher_no,
            "name": t.name,
            "title": t.title,
            "email": t.email,
            "office": t.office,
        },
        "summary": summary,
        "courses": courses,
        "students": students,
    }


@router.get("/semesters")
def workload_semesters(db: Session = Depends(get_db), _user=Depends(require_staff)):
    """Distinct semesters with teaching tasks, for the top filter dropdown."""
    rows = db.execute(
        select(TeachingTask.semester).distinct().where(TeachingTask.semester.isnot(None))
        .order_by(TeachingTask.semester.desc())
    ).scalars().all()
    return [r for r in rows if r]
