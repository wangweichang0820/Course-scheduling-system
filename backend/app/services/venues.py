"""教室场地三级结构（校区 → 楼栋 → 教室）的公共工具。

往年排课导入会从 Excel 的「校区 / 楼栋 / 教室」列里自动补齐场地资源，
导入时的建校区 / 建楼栋逻辑集中在这里，两个导入器共用。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Building, Campus
from app.models.schedule import DEFAULT_CAMPUS


def ensure_campus(db: Session, name: str) -> Campus | None:
    """按名称取校区，没有则新建；名称为空时用默认校区。"""
    name = (name or "").strip() or DEFAULT_CAMPUS
    obj = db.execute(select(Campus).where(Campus.name == name)).scalars().first()
    if obj is None:
        obj = Campus(name=name)
        db.add(obj)
        db.flush()
    return obj


def ensure_building(db: Session, campus_name: str, building_name: str) -> Building | None:
    """按「校区 + 楼栋名称」取楼栋，没有则连校区一起逐级新建。"""
    name = (building_name or "").strip()
    if not name:
        return None
    campus = ensure_campus(db, campus_name)
    obj = db.execute(
        select(Building).where(Building.campus_id == campus.id, Building.name == name)
    ).scalars().first()
    if obj is None:
        obj = Building(campus_id=campus.id, name=name)
        db.add(obj)
        db.flush()
    return obj
