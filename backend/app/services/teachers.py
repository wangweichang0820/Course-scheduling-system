"""任课老师相关逻辑：账号自动开通与工号解析。

任课关系维护在教学班（教学任务）上：排课时选择「课程 + 任课老师」确定；
教师登录账号在教学班保存时按工号自动开通（用户名 = 工号，初始密码 = 工号）。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Teacher, TeachingTaskTeacher, User
from app.security import hash_password


def ensure_accounts(db: Session, teachers: list[Teacher]) -> int:
    """批量按工号开通教师登录账号；已存在则跳过（不重置密码）。"""
    candidates = [
        (t, (t.teacher_no or "").strip())
        for t in teachers
        if (t.teacher_no or "").strip()
    ]
    if not candidates:
        return 0
    usernames = {no for _, no in candidates}
    existing = set(
        db.execute(select(User.username).where(User.username.in_(usernames))).scalars().all()
    )
    created = 0
    for teacher, no in candidates:
        if no in existing:
            continue
        db.add(User(
            username=no,
            full_name=teacher.name,
            role="teacher",
            hashed_password=hash_password(no),
            email=f"{no}@school.edu.cn",
            # 初始密码即工号，登录时提示教师自行修改（非强制）
            must_change_password=1,
        ))
        existing.add(no)
        created += 1
    return created


def ensure_account(db: Session, teacher: Teacher) -> bool:
    """按工号开通单个教师账号，返回是否新建。"""
    return ensure_accounts(db, [teacher]) > 0


def cleanup_account(db: Session, teacher: Teacher) -> bool:
    """删除教师时联动删除其登录账号（用户名 = 工号的教师角色账号）。

    只删 role=teacher 的账号，管理员等其他账号不受影响；
    没有工号或没有对应账号时不做任何事。用户管理已并入任课老师页，
    若不联动删除会留下无法从界面移除的孤儿登录入口。
    """
    no = (teacher.teacher_no or "").strip()
    if not no:
        return False
    u = db.execute(
        select(User).where(User.username == no, User.role == "teacher")
    ).scalars().first()
    if u is None:
        return False
    db.delete(u)
    return True


def find_or_create(db: Session, teacher_no: str, name: str) -> tuple[Teacher | None, bool]:
    """按工号找老师；没有则按工号+姓名新建。返回 (老师, 是否新建)。"""
    no = (teacher_no or "").strip()
    nm = (name or "").strip()
    if no:
        obj = db.execute(select(Teacher).where(Teacher.teacher_no == no)).scalars().first()
        if obj is not None:
            return obj, False
    if nm:
        obj = db.execute(select(Teacher).where(Teacher.name == nm)).scalars().first()
        if obj is not None:
            if no and not obj.teacher_no:
                obj.teacher_no = no
            return obj, False
    if not no and not nm:
        return None, False
    # 先落库拿到自增 id，再生成稳定的系统工号（避免使用会随进程变化的 hash()）
    obj = Teacher(teacher_no="", name=nm or no)
    db.add(obj)
    db.flush()
    obj.teacher_no = f"T{obj.id:05d}"
    db.flush()
    return obj, True


def ensure_accounts_for_tasks(db: Session, tasks: list[Any]) -> int:
    """为教学班上的任课老师补开通账号（含关联表里的全部任课老师）。"""
    task_ids = [t.id for t in tasks if getattr(t, "id", None)]
    if not task_ids:
        return 0
    teacher_ids = {int(tid) for task in tasks if (tid := getattr(task, "teacher_id", None))}
    teacher_ids |= {
        int(tid) for task in tasks if (tid := getattr(task, "teacher2_id", None))
    }
    teacher_ids |= {
        int(link.teacher_id)
        for link in db.execute(
            select(TeachingTaskTeacher).where(TeachingTaskTeacher.task_id.in_(task_ids))
        ).scalars().all()
        if link.teacher_id
    }
    if not teacher_ids:
        return 0
    teachers = db.execute(
        select(Teacher).where(Teacher.id.in_(teacher_ids))
    ).scalars().all()
    return ensure_accounts(db, list(teachers))


def sync_task_teachers(db: Session, task: Any, teacher_ids: Any) -> list[int]:
    """同步教学任务的任课老师（最多 2 位，至少 1 位）。

    第一位写任务的 teacher_id（负责教师）；全部写入 TeachingTaskTeacher 关联表
    （role=授课，按提交顺序排序）。返回最终生效的教师 id 列表。
    """
    ids: list[int] = []
    raw = teacher_ids if isinstance(teacher_ids, list) else ([teacher_ids] if teacher_ids else [])
    for item in raw:
        try:
            tid = int(item)
        except (TypeError, ValueError):
            continue
        if tid > 0 and tid not in ids and db.get(Teacher, tid):
            ids.append(tid)
    # 上限兜底：最多 2 位（取提交顺序的前 2 位）
    ids = ids[:2]
    if not ids:
        return []
    task.teacher_id = ids[0]
    existing = {
        link.teacher_id: link for link in db.execute(
            select(TeachingTaskTeacher).where(TeachingTaskTeacher.task_id == task.id)
        ).scalars().all()
    }
    for tid in set(existing) - set(ids):
        db.delete(existing[tid])
    for i, tid in enumerate(ids):
        link = existing.get(tid)
        if link is None:
            db.add(TeachingTaskTeacher(task_id=task.id, teacher_id=tid, role="授课", sort_order=i))
        else:
            link.sort_order = i
    return ids
