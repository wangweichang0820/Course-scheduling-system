"""排课导入的公共工具：单元格取值转换与线上课堂关键词。

教务排课表（`schedule_import`）与「系统导出往年课程」（`schedule_import_v2`）
两套解析逻辑共用这里的基础函数。
"""

from __future__ import annotations

import io
from typing import Any

from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Course, Department, Program, Teacher, Venue
from app.services.venues import ensure_building

# 线上课堂关键词：命中即认为该时段为「线上」，不占用真实教室
ONLINE_KEYS = ("腾讯会议", "zoom", "网课", "线上", "网络", "直播", "会议")


def to_str(v: Any) -> str:
    return "" if v is None else str(v).strip()


def to_int(v: Any, default: int = 0) -> int:
    try:
        return default if v is None or v == "" else int(float(v))
    except (TypeError, ValueError):
        return default


def to_float(v: Any, default: float = 0.0) -> float:
    try:
        return default if v is None or v == "" else float(v)
    except (TypeError, ValueError):
        return default


def is_blank_row(row: tuple) -> bool:
    return row is None or all(to_str(c) == "" for c in row)


def read_sheet(content: bytes) -> tuple[list[str], list[tuple]]:
    """读取 xlsx 第一个工作表，返回（表头, 数据行）。"""
    wb = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    try:
        ws = wb[wb.sheetnames[0]]
        raw_rows = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()
    if not raw_rows:
        return [], []
    header = [to_str(c) for c in raw_rows[0]]
    return header, [r for r in raw_rows[1:] if not is_blank_row(r)]


class ImportRefs:
    """排课导入期的关联对象缓存。

    两套导入格式共用：部门 / 教师 / 课程 / 场地 / 培养项目按需查询与创建，
    dry_run 时用负数假 id 占位、不写库。统计数据累积在 `stats` 中。
    """

    def __init__(self, db: Session, dry_run: bool = False, teacher_prefix: str = "T"):
        self.db = db
        self.dry_run = dry_run
        self.teacher_prefix = teacher_prefix
        self._fake_ids = iter(range(-1, -100000, -1))
        self.departments: dict[str, Department] = {}
        self.teachers: dict[str, Teacher] = {}
        self.courses: dict[str, Course] = {}
        self.venues: dict[tuple[int, str], Venue] = {}
        self.programs: dict[str, Program] = {}
        self.used_teacher_ids: set[int] = set()
        self.stats = {
            "course_count": 0, "teacher_count": 0,
            "venue_count": 0, "program_count": 0,
        }

    def _new(self, obj):
        if self.dry_run:
            obj.id = next(self._fake_ids)
        else:
            self.db.add(obj)
            self.db.flush()
        return obj

    def _unique_code(self, model, prefix: str, start: int = 1) -> str:
        n = start
        while True:
            code = f"{prefix}{n:03d}"
            if not self.db.execute(
                select(model).where(model.code == code)
            ).scalars().first():
                return code
            n += 1

    def department(self, name: Any) -> Department | None:
        name = to_str(name)
        if not name:
            return None
        if name in self.departments:
            return self.departments[name]
        obj = self.db.execute(
            select(Department).where(Department.name == name)
        ).scalars().first()
        if obj is None:
            obj = Department(
                code=self._unique_code(Department, "D", len(self.departments) + 1),
                name=name, type="学院",
            )
            self._new(obj)
        self.departments[name] = obj
        return obj

    def teacher(
        self, no: Any, name: Any, title: Any = "", college: Any = ""
    ) -> Teacher | None:
        no, name, title, college = (
            to_str(no), to_str(name), to_str(title), to_str(college)
        )
        key = no or name
        if not key:
            return None
        obj = self.teachers.get(key)
        if obj is None:
            if no:
                obj = self.db.execute(
                    select(Teacher).where(Teacher.teacher_no == no)
                ).scalars().first()
            if obj is None and name:
                obj = self.db.execute(
                    select(Teacher).where(Teacher.name == name)
                ).scalars().first()
            if obj is None:
                self.stats["teacher_count"] += 1
                teacher_no = no
                if not teacher_no:
                    n = len(self.teachers) + 1
                    teacher_no = f"{self.teacher_prefix}{n:04d}"
                    while self.db.execute(
                        select(Teacher).where(Teacher.teacher_no == teacher_no)
                    ).scalars().first():
                        n += 1
                        teacher_no = f"{self.teacher_prefix}{n:04d}"
                dept = self.department(college) if college else None
                obj = Teacher(
                    teacher_no=teacher_no,
                    name=name or no,
                    title=title,
                    department=college,
                    department_id=dept.id if dept else None,
                )
                self._new(obj)
            elif not self.dry_run:
                # 补齐缺失信息，便于后续按工号建账号
                if no and not obj.teacher_no:
                    obj.teacher_no = no
                if title and not obj.title:
                    obj.title = title
                if college and obj.department_id is None:
                    dept = self.department(college)
                    if dept:
                        obj.department_id = dept.id
            self.teachers[key] = obj
        if obj.id:
            self.used_teacher_ids.add(obj.id)
        return obj

    def course(
        self, code: Any, name: Any, semester: str = "", **fields: Any
    ) -> Course | None:
        code = to_str(code)
        if not code:
            return None
        obj = self.courses.get(code)
        if obj is not None:
            return obj
        obj = self.db.execute(select(Course).where(Course.code == code)).scalars().first()
        if obj is None:
            self.stats["course_count"] += 1
            obj = Course(
                code=code, name=to_str(name) or code, semester=semester, **fields
            )
            self._new(obj)
        self.courses[code] = obj
        return obj

    def venue(
        self, campus: Any, building: Any, room: Any,
        placeholders: tuple[str, ...] = (),
    ) -> Venue | None:
        campus, building, room = to_str(campus), to_str(building), to_str(room)
        if not room or room in placeholders or building in placeholders:
            return None
        target = ensure_building(self.db, campus, building)
        if target is None:
            return None
        key = (target.id, room)
        obj = self.venues.get(key)
        if obj is not None:
            return obj
        obj = self.db.execute(
            select(Venue).where(
                Venue.building_id == target.id, Venue.room_no == room
            )
        ).scalars().first()
        if obj is None:
            self.stats["venue_count"] += 1
            obj = Venue(building_id=target.id, room_no=room, is_available=1)
            self._new(obj)
        self.venues[key] = obj
        return obj

    def program(self, name: Any, dept: Department | None, **fields: Any) -> Program | None:
        name = to_str(name)
        if not name:
            return None
        obj = self.programs.get(name)
        if obj is not None:
            return obj
        obj = self.db.execute(select(Program).where(Program.name == name)).scalars().first()
        if obj is None:
            self.stats["program_count"] += 1
            obj = Program(
                code=self._unique_code(Program, "P", len(self.programs) + 1),
                name=name, type="项目", edu_level="硕士",
                department_id=dept.id if dept else None, **fields,
            )
            self._new(obj)
        self.programs[name] = obj
        return obj
