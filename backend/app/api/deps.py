from __future__ import annotations

import re

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Teacher, User
from app.security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="未登录")
    payload = decode_access_token(credentials.credentials)
    if not payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录已过期")
    user = db.query(User).filter(User.username == payload.get("sub")).first()
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户不存在或已停用")
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要管理员权限")
    return user


def require_staff(user: User = Depends(get_current_user)) -> User:
    """教务人员：管理员或学院教务员（排课业务接口用）。

    学院教务员的写操作要求已绑定学院；未绑定的回落只读语义。
    """
    if user.role == "admin":
        return user
    if user.role == "dept_admin" and user.department_id:
        return user
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要教务管理权限")


def staff_department_ids(user: User) -> list[int] | None:
    """教务人员的数据范围：admin 不限（None），学院教务员返回本院 id 列表。"""
    if user.role == "admin":
        return None
    if user.role == "dept_admin" and user.department_id:
        return [user.department_id]
    return []


def resolve_teacher(db: Session, user: User | None) -> Teacher | None:
    """把登录账号映射到教师实体，失败返回 None。

    课程导入时会按工号自动创建账号（用户名 = 工号），因此优先用工号匹配；
    早期手工建的演示账号退化为按姓名匹配（full_name 里括号后的说明会被忽略）。
    管理员不绑定教师，返回 None。
    """
    if user is None or user.role == "admin":
        return None
    teacher = db.execute(
        select(Teacher).where(Teacher.teacher_no == user.username)
    ).scalars().first()
    if teacher is not None:
        return teacher
    name = re.split(r"[（(]", user.full_name or "")[0].strip()
    if not name:
        return None
    return db.execute(select(Teacher).where(Teacher.name == name)).scalars().first()
