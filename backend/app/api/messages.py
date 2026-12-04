"""课表留言板接口。

可见性规则（服务端强制，前端只做展示）：
- 教师：列表只返回本人主留言，以及挂在这些留言下的管理员回复；
- 管理员：返回全部留言，可回复、改状态、删除；
- 只读账号：能看自己的历史留言（一般为空），不能发表。

留言的上下文（学期 / 班型）由前端在「我的课表」页面提交时带上，方便管理员核对。
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin
from app.database import get_db
from app.models import User
from app.models.message import (
    CATEGORY_OPTIONS,
    CONTENT_MAX_LEN,
    STATUS_LABELS,
    STATUS_OPEN,
    STATUS_OPTIONS,
    STATUS_REPLIED,
    BoardMessage,
)

router = APIRouter(prefix="/messages", tags=["课表留言板"])


class MessageIn(BaseModel):
    content: str
    category: str = "意见"
    semester: str = ""
    class_form: str = ""


class ReplyIn(BaseModel):
    content: str


class MessagePatch(BaseModel):
    status: str


def _out(m: BoardMessage, **extra) -> dict:
    data = {
        "id": m.id,
        "parent_id": m.parent_id,
        "semester": m.semester,
        "class_form": m.class_form,
        "author_user": m.author_user,
        "author_name": m.author_name,
        "author_role": m.author_role,
        "category": m.category,
        "content": m.content,
        "status": m.status,
        "status_label": STATUS_LABELS.get(m.status, m.status),
        "replied_at": m.replied_at,
        "created_at": m.created_at,
        "updated_at": m.updated_at,
    }
    data.update(extra)
    return data


def _clean_content(text: str) -> str:
    content = (text or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="内容不能为空")
    if len(content) > CONTENT_MAX_LEN:
        raise HTTPException(status_code=400, detail=f"内容不能超过 {CONTENT_MAX_LEN} 字")
    return content


@router.get("")
def list_messages(
    semester: str = Query("", description="学期筛选，留空为全部"),
    category: str = Query(""),
    status: str = Query("", description="open / replied / closed"),
    keyword: str = Query("", description="按内容或留言人姓名模糊匹配"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """留言列表：管理员看全部，教师只看本人留言 + 管理员回复。"""
    is_admin = user.role == "admin"
    query = db.query(BoardMessage)
    if not is_admin:
        # 教师（含只读账号）只能命中自己的账号，杜绝看到他人留言
        query = query.filter(BoardMessage.author_user == user.username)
    if semester:
        query = query.filter(BoardMessage.semester == semester)
    if category:
        query = query.filter(BoardMessage.category == category)
    if status:
        query = query.filter(BoardMessage.status == status)
    if keyword:
        like = f"%{keyword.strip()}%"
        query = query.filter(
            BoardMessage.content.like(like) | BoardMessage.author_name.like(like)
        )

    parents = query.filter(BoardMessage.parent_id == 0).order_by(
        BoardMessage.id.desc()
    ).all()

    replies_by_parent: dict[int, list[BoardMessage]] = {}
    if parents:
        replies = (
            db.query(BoardMessage)
            .filter(BoardMessage.parent_id.in_([p.id for p in parents]))
            .order_by(BoardMessage.id)
            .all()
        )
        for r in replies:
            replies_by_parent.setdefault(r.parent_id, []).append(r)

    items = [
        _out(
            p,
            reply_count=len(replies_by_parent.get(p.id or 0, [])),
            replies=[_out(r) for r in replies_by_parent.get(p.id or 0, [])],
        )
        for p in parents
    ]
    return {
        "items": items,
        "total": len(items),
        # 待管理员回复的数量：管理员页签角标 / 教师端提示都用它
        "waiting": sum(1 for it in items if it["status"] == STATUS_OPEN),
        "is_admin": is_admin,
        "categories": CATEGORY_OPTIONS,
        "status_labels": STATUS_LABELS,
    }


@router.get("/summary")
def summary(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """轻量统计：教师端课表页的「留言板」角标用（最新回复时间 + 待回复数）。"""
    query = db.query(BoardMessage).filter(BoardMessage.parent_id == 0)
    if user.role != "admin":
        query = query.filter(BoardMessage.author_user == user.username)
    mine = query.all()
    # replied_at 记在主留言上（回复只是子记录），所以直接取本人留言里最晚的回复时间
    replied = [m.replied_at for m in mine if m.replied_at is not None]
    waiting = db.query(BoardMessage).filter(
        BoardMessage.parent_id == 0, BoardMessage.status == STATUS_OPEN).count()
    return {"mine": len(mine), "latest_reply_at": max(replied) if replied else None,
            "waiting": waiting}


@router.post("")
def create_message(
    payload: MessageIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """教师发表留言（管理员请使用回复，只读账号不能发言）。"""
    if user.role != "teacher":
        raise HTTPException(status_code=403, detail="仅任课教师可以在留言板发言")
    msg = BoardMessage(
        content=_clean_content(payload.content),
        category=payload.category if payload.category in CATEGORY_OPTIONS else "意见",
        semester=(payload.semester or "").strip(),
        class_form=(payload.class_form or "").strip(),
        author_user=user.username,
        author_name=user.full_name or user.username,
        author_role=user.role,
        parent_id=0,
        status=STATUS_OPEN,
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return _out(msg, reply_count=0, replies=[])


@router.post("/{msg_id}/reply")
def reply_message(
    msg_id: int,
    payload: ReplyIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """管理员回复某条主留言；回复本身不进入教师的独立留言列表，只作为该留言的回复。"""
    msg = db.get(BoardMessage, msg_id)
    if msg is None or msg.parent_id != 0:
        raise HTTPException(status_code=404, detail="留言不存在")
    reply = BoardMessage(
        content=_clean_content(payload.content),
        category=msg.category,
        semester=msg.semester,
        class_form=msg.class_form,
        author_user=admin.username,
        author_name=admin.full_name or admin.username,
        author_role=admin.role,
        parent_id=msg.id,
        status=STATUS_REPLIED,
    )
    db.add(reply)
    msg.status = STATUS_REPLIED
    msg.replied_at = datetime.now()
    db.commit()
    db.refresh(msg)
    replies = (
        db.query(BoardMessage)
        .filter(BoardMessage.parent_id == msg.id)
        .order_by(BoardMessage.id)
        .all()
    )
    return _out(msg, reply_count=len(replies), replies=[_out(r) for r in replies])


@router.put("/{msg_id}")
def patch_message(
    msg_id: int,
    payload: MessagePatch,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """管理员调整处理状态（结案后不再出现在「待回复」里）。"""
    msg = db.get(BoardMessage, msg_id)
    if msg is None or msg.parent_id != 0:
        raise HTTPException(status_code=404, detail="留言不存在")
    if payload.status not in STATUS_OPTIONS:
        raise HTTPException(status_code=400, detail="状态不合法")
    msg.status = payload.status
    if payload.status == STATUS_OPEN:
        msg.replied_at = None
    elif msg.replied_at is None:
        msg.replied_at = datetime.now()
    db.commit()
    db.refresh(msg)
    return _out(msg)


@router.delete("/{msg_id}")
def delete_message(
    msg_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """删除留言及其回复。管理员可删任意条；教师只能撤回本人尚未被回复的留言。"""
    msg = db.get(BoardMessage, msg_id)
    if msg is None or msg.parent_id != 0:
        raise HTTPException(status_code=404, detail="留言不存在")
    if user.role != "admin":
        if msg.author_user != user.username:
            raise HTTPException(status_code=403, detail="只能撤回本人的留言")
        replied = (
            db.query(BoardMessage)
            .filter(BoardMessage.parent_id == msg.id)
            .count()
        )
        if replied:
            raise HTTPException(status_code=400, detail="已有管理员回复，不能撤回")
    db.query(BoardMessage).filter(
        (BoardMessage.id == msg.id) | (BoardMessage.parent_id == msg.id)
    ).delete(synchronize_session=False)
    db.commit()
    return {"ok": True, "id": msg_id}
