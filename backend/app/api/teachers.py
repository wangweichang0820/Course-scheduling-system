"""任课老师模块专属接口：登录账号的开通与密码重置。

用户即任课老师：教师登录账号按工号开通（用户名 = 工号，初始密码 = 工号），
原独立「用户管理」模块已删除，账号操作合并为任课老师页的行内操作。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.database import get_db
from app.models import Teacher, User
from app.security import hash_password
from app.services.teachers import ensure_account

router = APIRouter(prefix="/teachers", tags=["任课老师"])


@router.post("/{teacher_id}/reset-password")
def reset_teacher_password(
    teacher_id: int,
    db: Session = Depends(get_db),
    current: User = Depends(require_admin),
):
    """按工号开通账号 / 重置密码（任课老师页行内操作）。

    - 账号不存在（该教师不是由教学任务带入、没自动开通过）：先按工号开通；
    - 账号已存在：把密码重置为工号，并提醒教师下次登录修改。
    """
    t = db.get(Teacher, teacher_id)
    if t is None:
        raise HTTPException(status_code=404, detail="教师不存在")
    no = (t.teacher_no or "").strip()
    if not no:
        raise HTTPException(
            status_code=400, detail="该教师还没有工号，请先在编辑里补充工号"
        )
    if no == current.username:
        raise HTTPException(status_code=400, detail="不能重置自己的密码")
    u = db.query(User).filter(User.username == no).first()
    if u is None:
        ensure_account(db, t)
        db.commit()
        return {
            "ok": True,
            "created": True,
            "username": no,
            "message": f"登录账号已开通，用户名和初始密码均为工号 {no}",
        }
    u.hashed_password = hash_password(no)
    # 停用过的账号重置密码即恢复登录资格（用户管理已并入本页，不再有单独的启停入口）
    u.is_active = True
    # 重置后提醒该教师下次登录修改
    u.must_change_password = 1
    db.commit()
    return {"ok": True, "created": False, "username": no, "message": f"密码已重置为工号 {no}"}
