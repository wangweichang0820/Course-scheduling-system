"""启动期基础数据初始化：账号、班级、学期、场地、节假日。

只保留 `main.py` 实际调用的播种函数；各类历史数据回填 / 演示数据生成已移除。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Building, Campus, ClassRoom, Semester, User, Venue
from app.models.schedule import DEFAULT_CAMPUS
from app.security import hash_password


def seed_users(db: Session) -> None:
    if db.execute(select(User).limit(1)).scalars().first():
        return
    db.add_all(
        [
            User(username="admin", full_name="系统管理员", role="admin",
                 hashed_password=hash_password("admin123"), email="admin@school.edu.cn"),
            User(username="teacher", full_name="陈志远（教师）", role="teacher",
                 hashed_password=hash_password("teacher123"), email="chen@school.edu.cn"),
        ]
    )
    db.commit()


# 排课对象预置的 8 个班级（可在页面上增删改）
DEFAULT_CLASSES: list[tuple[str, str, str, str]] = [
    # (代码, 名称, 学习方式, 授课形式)
    ("C01", "全日制工程管理", "全日制", "全日制"),
    ("C02", "全日制工业工程管理", "全日制", "全日制"),
    ("C03", "全日制物流工程管理", "全日制", "全日制"),
    ("C04", "全日制物流工程管理（国际交流）", "全日制", "全日制"),
    ("C05", "非全日制周末1班", "非全日制", "非全日制周末班"),
    ("C06", "非全日制周末2班", "非全日制", "非全日制周末班"),
    ("C07", "非全日制集中1班", "非全日制", "非全日制集中班"),
    ("C08", "非全日制集中2班", "非全日制", "非全日制集中班"),
]


def seed_default_classes(db: Session) -> int:
    """首次使用时写入 8 个预置班级（已存在则跳过，不覆盖用户的修改）。"""
    existing = {c.code for c in db.execute(select(ClassRoom)).scalars().all()}
    count = 0
    for code, name, study_mode, class_form in DEFAULT_CLASSES:
        if code in existing:
            continue
        db.add(ClassRoom(
            code=code, name=name, study_mode=study_mode, class_form=class_form,
            capacity=60,
        ))
        count += 1
    if count:
        db.commit()
    return count


# 依据 2026-2027 学年校历预置学期
# 标识 code = 「学年 季节」，由 academic_year 与 term_name 拼接而成
DEFAULT_SEMESTERS: list[dict] = [
    {"code": "2026-2027 秋季", "academic_year": "2026-2027", "term_name": "秋季", "term_no": 1,
     "start_date": "2026-09-07", "end_date": "2027-01-17", "weeks": 19, "is_current": 1},
    {"code": "2026-2027 春季", "academic_year": "2026-2027", "term_name": "春季", "term_no": 2,
     "start_date": "2027-03-01", "end_date": "2027-06-20", "weeks": 16, "is_current": 0},
    {"code": "2026-2027 夏季", "academic_year": "2026-2027", "term_name": "夏季", "term_no": 3,
     "start_date": "2027-07-05", "end_date": "2027-09-05", "weeks": 9, "is_current": 0},
]


def seed_default_semesters(db: Session) -> int:
    """仅首次使用（学期表为空）时预置 2026-2027 学年学期。

    已有任何学期数据时不再写入，避免用户删除的学期在重启后又出现。
    """
    if db.execute(select(Semester).limit(1)).scalars().first():
        return 0
    db.add_all(Semester(**item) for item in DEFAULT_SEMESTERS)
    db.commit()
    return len(DEFAULT_SEMESTERS)


def seed_venues(db: Session) -> None:
    """教室场地三级结构：校区 → 楼栋 → 教室。"""
    if db.execute(select(Venue).limit(1)).scalars().first():
        return
    db.add(Campus(name=DEFAULT_CAMPUS, short_name="主"))
    db.commit()
    campus = db.execute(select(Campus).where(Campus.name == DEFAULT_CAMPUS)).scalars().one()
    db.add_all(
        [
            Building(campus_id=campus.id, name="思源楼", short_name="思源"),
            Building(campus_id=campus.id, name="思源东楼", short_name="思源东"),
        ]
    )
    db.commit()
    buildings = {
        b.name: b.id
        for b in db.execute(select(Building).where(Building.campus_id == campus.id)).scalars()
    }
    db.add_all(
        [
            Venue(building_id=buildings["思源东楼"], room_no="SD105", is_available=1),
            Venue(building_id=buildings["思源东楼"], room_no="SD106", is_available=1),
            Venue(building_id=buildings["思源东楼"], room_no="SD107", is_available=1),
            Venue(building_id=buildings["思源东楼"], room_no="SD108", is_available=1),
            Venue(building_id=buildings["思源楼"], room_no="SY201", is_available=1),
            Venue(building_id=buildings["思源楼"], room_no="外语楼C-101", is_available=1),
            Venue(building_id=buildings["思源楼"], room_no="实验楼B-301", is_available=1),
            Venue(building_id=buildings["思源楼"], room_no="实验楼B-302", is_available=1),
        ]
    )
    db.commit()


def seed_holidays_if_needed(db: Session) -> int:
    """写入内置法定节假日（委托给模型层实现）。"""
    from app.models.holiday import seed_holidays

    return seed_holidays(db)


def seed_all(db: Session) -> None:
    """按顺序写入全部启动期基础数据（AUTO_SEED 开启时调用）。"""
    seed_users(db)
    seed_default_classes(db)
    seed_default_semesters(db)
    seed_venues(db)
    seed_holidays_if_needed(db)
