"""用户与角色管理：学院教务员等账号的创建 / 编辑 / 重置密码 / 停用。

仅管理员可用。教师账号不在这里管理（走任课老师页的账号开通），
本模块只管 admin / dept_admin / viewer 三类账号。
"""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, require_admin
from app.models import Department, User
from app.security import hash_password

router = APIRouter()

# 用户管理页可分配的角色（教师账号走任课老师页，不在此列）
ASSIGNABLE_ROLES = {"admin": "管理员", "dept_admin": "学院教务员", "viewer": "只读"}


def _random_password(length: int = 10) -> str:
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _serialize_user(db: Session, u: User) -> dict:
    dept = db.get(Department, u.department_id) if u.department_id else None
    return {
        "id": u.id,
        "username": u.username,
        "full_name": u.full_name,
        "role": u.role,
        "role_label": ASSIGNABLE_ROLES.get(u.role, u.role),
        "department_id": u.department_id,
        "department_name": dept.name if dept else "",
        "email": u.email,
        "phone": u.phone,
        "is_active": bool(u.is_active),
        "must_change_password": u.must_change_password,
    }


class UserIn(BaseModel):
    username: str
    full_name: str = ""
    role: str = "dept_admin"
    department_id: int | None = None
    password: str = ""  # 留空则生成随机初始密码
    email: str = ""
    phone: str = ""


class UserUpdateIn(BaseModel):
    full_name: str = ""
    role: str = ""
    department_id: int | None = None
    email: str = ""
    phone: str = ""
    is_active: bool | None = None


class ResetPwdIn(BaseModel):
    password: str = ""  # 留空则随机生成


@router.get("/users")
def list_users(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """用户列表（不含教师账号，教师账号即任课老师）。"""
    rows = db.execute(
        select(User).where(User.role.in_(list(ASSIGNABLE_ROLES)))
        .order_by(User.role, User.username)
    ).scalars().all()
    return {"items": [_serialize_user(db, u) for u in rows]}


@router.post("/users")
def create_user(payload: UserIn, db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """创建管理类账号：学院教务员 / 只读 / 管理员。

    初始密码留空时自动生成随机密码；must_change_password=1 提示首次改密。
    """
    username = payload.username.strip()
    if not username:
        raise HTTPException(status_code=400, detail="用户名不能为空")
    if payload.role not in ASSIGNABLE_ROLES:
        raise HTTPException(status_code=400, detail=f"不支持的角色：{payload.role}")
    if payload.role == "dept_admin" and not payload.department_id:
        raise HTTPException(status_code=400, detail="学院教务员必须绑定学院")
    exists = db.execute(select(User).where(User.username == username)).scalars().first()
    if exists:
        raise HTTPException(status_code=400, detail=f"用户名已存在：{username}")
    if payload.role == "dept_admin" and payload.department_id:
        dept = db.get(Department, payload.department_id)
        if dept is None:
            raise HTTPException(status_code=400, detail="学院不存在")
    password = payload.password.strip() or _random_password()
    u = User(
        username=username,
        full_name=payload.full_name.strip(),
        hashed_password=hash_password(password),
        role=payload.role,
        department_id=payload.department_id,
        email=payload.email.strip(),
        phone=payload.phone.strip(),
        is_active=True,
        must_change_password=1,
    )
    db.add(u)
    db.commit()
    result = _serialize_user(db, u)
    # 初始密码仅在创建响应里返回一次，由管理员告知本人
    result["initial_password"] = password
    return result


@router.put("/users/{user_id}")
def update_user(
    user_id: int, payload: UserUpdateIn,
    db: Session = Depends(get_db), _: User = Depends(require_admin),
):
    """编辑账号：姓名 / 角色 / 学院 / 联系方式 / 启停用。"""
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    if u.role == "teacher":
        raise HTTPException(status_code=400, detail="教师账号请在任课老师页管理")
    if payload.role and payload.role not in ASSIGNABLE_ROLES:
        raise HTTPException(status_code=400, detail=f"不支持的角色：{payload.role}")
    if payload.role == "dept_admin" and not payload.department_id and not u.department_id:
        raise HTTPException(status_code=400, detail="学院教务员必须绑定学院")
    if payload.full_name:
        u.full_name = payload.full_name.strip()
    if payload.role:
        u.role = payload.role
    if payload.department_id is not None or payload.role != "teacher":
        u.department_id = payload.department_id
    if payload.email:
        u.email = payload.email.strip()
    if payload.phone:
        u.phone = payload.phone.strip()
    if payload.is_active is not None:
        u.is_active = payload.is_active
    db.commit()
    return _serialize_user(db, u)


@router.post("/users/{user_id}/reset-password")
def reset_user_password(
    user_id: int, payload: ResetPwdIn,
    db: Session = Depends(get_db), _: User = Depends(require_admin),
):
    """重置密码：指定新密码或随机生成；重置后提示本人首次登录改密。"""
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    if u.role == "teacher":
        raise HTTPException(status_code=400, detail="教师账号请在任课老师页重置")
    password = payload.password.strip() or _random_password()
    u.hashed_password = hash_password(password)
    u.must_change_password = 1
    db.commit()
    return {"ok": True, "new_password": password}


@router.delete("/users/{user_id}")
def delete_user(user_id: int, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    """删除账号。不能删除自己，避免误删唯一管理员。"""
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    if u.id == user.id:
        raise HTTPException(status_code=400, detail="不能删除当前登录账号")
    if u.role == "teacher":
        raise HTTPException(status_code=400, detail="教师账号请在任课老师页管理")
    db.delete(u)
    db.commit()
    return {"ok": True}
