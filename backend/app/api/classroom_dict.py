"""字典值接口：返回 classrooms 表某字段的 distinct 值，供顶部三级筛选使用。

实际值来源于现有班级数据，无需维护独立字典表。未来部门/专业有了
独立字典表后，再从那里取——前端下拉逻辑不变，只是数据源变了。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import distinct, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.database import get_db
from app.models import ClassRoom, User

router = APIRouter()

# 允许被字典接口查询的字段白名单（防止泄露内部字段）
_ALLOWED_FIELDS = {"department", "major", "study_mode", "class_form"}


@router.get("/classrooms/field-values")
def field_values(
    field: str = Query(..., description="要取字典的字段名：department/major/study_mode/class_form"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[str]:
    """返回 classrooms 表中该字段的 distinct 值（排除空串和 None）。"""
    if field not in _ALLOWED_FIELDS:
        return []
    col = getattr(ClassRoom, field)
    rows = db.execute(
        select(distinct(col)).where(col.isnot(None)).where(col != "")
    ).scalars().all()
    # 过滤 None / '' 并按字母序
    return sorted([str(v) for v in rows if v is not None and str(v).strip()], key=str)
