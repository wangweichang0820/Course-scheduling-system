from __future__ import annotations

from typing import Any, Type

from sqlalchemy import String, Text, inspect, or_, select, update
from sqlalchemy.orm import Session

from app.models import (
    Building,
    Campus,
    ClassRoom,
    Course,
    Department,
    Holiday,
    ScheduleTimeProfile,
    Semester,
    Student,
    Teacher,
    TeachingTask,
    TeachingTaskClass,
    TeachingTaskTeacher,
    Venue,
)

from app.models.holiday import year_of_day
from app.services.module_schema import NON_DATA_FIELD_TYPES


def _rs(value: Any) -> str:
    """空值安全的字符串化，用于文案拼接。"""
    return str(value).strip() if value is not None else ""


# 实体注册表：仅保留排课相关模块，新增模块只需在这里加一行
ENTITY_REGISTRY: dict[str, dict[str, Any]] = {
    "semester": {
        "model": Semester,
        "path": "semesters",
        "label": "学年学期",
        "search": ["code", "academic_year", "term_name"],
        "default_sort": ("code", "desc"),
    },
    "department": {
        "model": Department,
        "path": "departments",
        "label": "学院单位",
        "search": ["code", "name", "type"],
        "default_sort": ("code", "asc"),
    },
    "classroom": {
        "model": ClassRoom,
        "path": "classrooms",
        "label": "班级",
        "search": ["name", "code"],
        "default_sort": ("code", "asc"),
    },
    "teacher": {
        "model": Teacher,
        "path": "teachers",
        "label": "任课老师",
        "search": ["teacher_no", "name", "title"],
        "default_sort": ("teacher_no", "asc"),
    },
    "course": {
        "model": Course,
        "path": "courses",
        "label": "课程",
        "search": ["code", "name"],
        "default_sort": ("code", "asc"),
    },
    "campus": {
        "model": Campus,
        "path": "campuses",
        "label": "校区",
        "search": ["name"],
        # 校区按顺序号升序（页面可编辑），同序号按 id
        "default_sort": ("sort_order", "id"),
    },
    "building": {
        "model": Building,
        "path": "buildings",
        "label": "楼栋",
        "search": ["name", "short_name"],
        # 楼栋按所属校区 → 楼栋名称排序
        "default_sort": ("campus", "name"),
    },
    "venue": {
        "model": Venue,
        "path": "venues",
        "label": "教室",
        "search": ["room_no"],
        # 教室按所属楼栋 → 房间号排序
        "default_sort": ("building", "room_no"),
    },
    "teaching_task": {
        "model": TeachingTask,
        "path": "teaching-tasks",
        "label": "教学任务",
        "search": ["semester", "task_name", "restriction"],
        "default_sort": ("id", "desc"),
    },
    "holiday": {
        "model": Holiday,
        "path": "holidays",
        "label": "节假日",
        "search": ["day", "name", "kind"],
        "default_sort": ("day", "asc"),
    },
    "schedule_time_profile": {
        "model": ScheduleTimeProfile,
        "path": "schedule-time-profiles",
        "label": "时间模板",
        "search": ["name", "description"],
        "default_sort": ("sort_order", "id"),
    },
    "student": {
        "model": Student,
        "path": "students",
        "label": "学生信息",
        "search": ["student_no", "name", "major", "department"],
        "default_sort": ("student_no", "asc"),
    },
}
PATH_TO_ENTITY = {v["path"]: k for k, v in ENTITY_REGISTRY.items()}


def get_model(entity: str) -> Type[Any]:
    if entity not in ENTITY_REGISTRY:
        raise KeyError(entity)
    return ENTITY_REGISTRY[entity]["model"]


def venue_display_name(building: Building | None, room_no: str | None) -> str:
    """教室的完整称呼：楼栋(简称)-房间号，如 SD-101。"""
    where = (building.short_name or building.name) if building is not None else ""
    room = room_no or ""
    return f"{where}-{room}" if where else room


def display_name(obj: Any) -> str:
    """教室对象的显示称呼（楼栋未加载时按关系懒加载）。"""
    return venue_display_name(getattr(obj, "building", None), getattr(obj, "room_no", ""))


def order_by_keys(model: Any, keys: list[str], sort_order: str = "asc") -> list[Any]:
    """按字段列表生成排序表达式（支持多列与关联字段，如楼栋按所属校区排序）。"""
    mapper = inspect(model)
    cols = []
    for k in keys:
        rel = mapper.relationships.get(k)
        if rel is not None:
            # 关联字段：按目标表的同名列排（如楼栋按 campus.name）
            cols.append(rel.mapper.class_.name)
        elif k in mapper.columns:
            cols.append(getattr(model, k))
    desc = sort_order.lower() == "desc"
    return [c.desc() if desc else c.asc() for c in cols]


def order_stmt(stmt: Any, model: Any, keys: list[str], sort_order: str = "asc") -> Any:
    """给查询加上排序；排序键里有关联字段时自动 join 对应表。"""
    mapper = inspect(model)
    for k in keys:
        rel = mapper.relationships.get(k)
        if rel is not None:
            stmt = stmt.join(rel.mapper.class_)
    orders = order_by_keys(model, keys, sort_order)
    return stmt.order_by(*orders) if orders else stmt


def apply_filters(stmt: Any, model: Any, filters: dict | None) -> Any:
    """按字段等值 / IN 追加筛选条件；空值与未知字段忽略。"""
    mapper = inspect(model)
    for key, value in (filters or {}).items():
        if value in (None, "", "all"):
            continue
        if key not in mapper.columns:
            continue
        col = getattr(model, key)
        # 值是数组时按 IN 过滤（如「一次看某校区下所有楼栋的教室」）
        if isinstance(value, list):
            ids = [v for v in value if v not in (None, "")]
            if not ids:
                continue
            stmt = stmt.where(col.in_(ids))
        else:
            stmt = stmt.where(col == value)
    return stmt


def _apply_task_filters(stmt: Any, model: Any, filters: dict) -> tuple[Any, dict]:
    """教学任务专用筛选：课程号/名称、开课班级、授课老师（不区分第 1/2 位）。"""
    course_kw = str(filters.pop("course_keyword", "") or "").strip()
    if course_kw:
        kw = f"%{course_kw}%"
        stmt = stmt.where(
            model.course_id.in_(
                select(Course.id).where(or_(Course.code.like(kw), Course.name.like(kw)))
            )
        )

    class_id = filters.pop("class_id", None)
    if class_id not in (None, "", "all"):
        try:
            cid = int(class_id)
        except (TypeError, ValueError):
            cid = None
        if cid is not None:
            # 兼容旧数据：class_id 可能落在教学任务本身，也可能只在开课班级关联表
            stmt = stmt.where(
                or_(
                    model.class_id == cid,
                    model.id.in_(
                        select(TeachingTaskClass.task_id).where(
                            TeachingTaskClass.class_id == cid
                        )
                    ),
                )
            )

    teacher_id = filters.pop("teacher_id", None)
    if teacher_id not in (None, "", "all"):
        try:
            tid = int(teacher_id)
        except (TypeError, ValueError):
            tid = None
        if tid is not None:
            # 授课老师不分第 1/2 位：同时匹配两个外键和任课老师关联表
            stmt = stmt.where(
                or_(
                    model.teacher_id == tid,
                    model.teacher2_id == tid,
                    model.id.in_(
                        select(TeachingTaskTeacher.task_id).where(
                            TeachingTaskTeacher.teacher_id == tid
                        )
                    ),
                )
            )
    return stmt, filters


def build_query(entity: str, db: Session, keyword: str = "", filters: dict | None = None,
                sort_by: str = "", sort_order: str = "asc"):
    """按关键词 / 筛选 / 排序构造查询。"""
    conf = ENTITY_REGISTRY[entity]
    model = conf["model"]
    stmt = select(model)
    filters = dict(filters or {})

    if keyword:
        conds = [getattr(model, col).like(f"%{keyword}%") for col in conf["search"]]
        # 教学班的课程 / 教师 / 班级是关联字段，需要按关联对象一起搜
        if entity == "teaching_task":
            kw = f"%{keyword}%"
            conds.append(model.course_id.in_(select(Course.id).where(Course.name.like(kw))))
            conds.append(model.teacher_id.in_(
                select(Teacher.id).where(or_(Teacher.name.like(kw), Teacher.teacher_no.like(kw)))
            ))
            conds.append(model.class_id.in_(select(ClassRoom.id).where(ClassRoom.name.like(kw))))
        stmt = stmt.where(or_(*conds))

    if entity == "teaching_task":
        stmt, filters = _apply_task_filters(stmt, model, filters)
    stmt = apply_filters(stmt, model, filters)
    # 未指定排序时按实体注册的默认顺序（可为多列，关联字段会自动 join）
    sort_keys = [sort_by] if sort_by else list(conf["default_sort"])
    return order_stmt(stmt, model, sort_keys, sort_order)


def ref_options(entity: str, db: Session, keyword: str = "", limit: int = 100,
                filters: dict | None = None) -> list[dict]:
    """给前端下拉框用的关联选项（可按字段等值过滤，如课程按全/非全过滤）。"""
    conf = ENTITY_REGISTRY[entity]
    model = conf["model"]
    stmt = select(model)
    if keyword:
        conds = [getattr(model, c).like(f"%{keyword}%") for c in conf["search"]]
        stmt = stmt.where(or_(*conds))
    stmt = apply_filters(stmt, model, filters)
    # 下拉选项与列表保持一致的顺序
    stmt = order_stmt(stmt, model, list(conf["default_sort"]))
    stmt = stmt.limit(limit)
    rows = db.execute(stmt).scalars().all()
    # 楼栋 / 教室下拉需要上级名称，批量取一次，避免逐行 db.get
    buildings: dict[int, Building] = {}
    campuses: dict[int, Campus] = {}
    if entity == "building":
        campus_ids = {r.campus_id for r in rows if r.campus_id}
        if campus_ids:
            campuses = {
                c.id: c for c in db.execute(
                    select(Campus).where(Campus.id.in_(campus_ids))
                ).scalars().all()
            }
    elif entity == "venue":
        building_ids = {r.building_id for r in rows if r.building_id}
        if building_ids:
            buildings = {
                b.id: b for b in db.execute(
                    select(Building).where(Building.id.in_(building_ids))
                ).scalars().all()
            }
            campus_ids = {b.campus_id for b in buildings.values() if b.campus_id}
            if campus_ids:
                campuses = {
                    c.id: c for c in db.execute(
                        select(Campus).where(Campus.id.in_(campus_ids))
                    ).scalars().all()
                }
    out = []
    for r in rows:
        extra = None
        if entity == "teacher":
            label = f"{r.teacher_no} - {r.name}"
        elif entity == "course":
            label = f"{r.code} {r.name}"
        elif entity == "building":
            # 楼栋下拉带上校区与简称，同名楼栋在不同校区下也能区分
            campus = campuses.get(r.campus_id) if r.campus_id else None
            parts = [p for p in ((campus.short_name or campus.name) if campus else "", r.name) if p]
            label = " - ".join(parts)
            if r.short_name:
                label += f"（{r.short_name}）"
        elif entity == "campus":
            label = f"{r.name}（{r.short_name}）" if r.short_name else r.name
        elif entity == "classroom":
            # 班级下拉显示完整信息：学年-学习方式-班级名称（缺失部分自动省略）
            parts = [p for p in (r.grade, r.study_mode, r.name) if p]
            label = "-".join(parts) if parts else (r.name or "")
            # 教学任务表单按所选班级自动填课程容量 / 选课限制，需要附带原始数据
            extra = {
                "name": r.name or "",
                "study_mode": r.study_mode or "",
                "student_count": int(r.student_count or 0),
            }
        elif entity == "venue":
            # 教室文案与课表保持一致：楼栋(简称)-房间号
            label = venue_display_name(buildings.get(r.building_id), r.room_no)
        elif entity == "semester":
            # 标识本身已是「学年 季节」，不再重复季节名
            label = r.code or f"{r.academic_year} {r.term_name}".strip()
        else:
            label = getattr(r, "name", "") or ""
        opt = {"value": r.id, "label": label}
        if extra:
            opt["extra"] = extra
        out.append(opt)
    return out


def sync_task_total_hours(db: Session, task: TeachingTask) -> None:
    """教学任务的课时数取自课程档案；课程学时未维护（0）时保留原值。"""
    hours = db.execute(
        select(Course.hours).where(Course.id == task.course_id)
    ).scalars().first()
    if hours:
        task.total_hours = int(hours)


def sync_course_task_total_hours(db: Session, course: Course) -> None:
    """课程总学时变更后同步到其教学任务，避免排课页仍显示旧课时。"""
    if course.id is None or not course.hours:
        return
    db.execute(
        update(TeachingTask)
        .where(TeachingTask.course_id == course.id)
        .values(total_hours=int(course.hours))
    )


def apply_payload(entity: str, model: Any, payload: dict[str, Any], obj: Any = None) -> Any:
    """按固定字段定义把提交数据落到模型上（真实列或 extra）。

    obj 为 None 时新建实例并返回，否则就地更新并返回该对象。
    """
    from app.services.module_schema import module_schema

    schema = module_schema(entity)
    columns = {c.name for c in model.__table__.columns}
    col_data: dict[str, Any] = {}
    extra_data: dict[str, Any] = {}
    for field in schema:
        key = field["key"]
        if key not in payload:
            continue
        # 序号等非数据字段只用于列表展示，不落库（也不塞进 extra）
        if field["field_type"] in NON_DATA_FIELD_TYPES:
            continue
        value = coerce_field(field, payload[key])
        if key in columns:
            col_data[key] = value
        else:
            extra_data[key] = value

    target = obj if obj is not None else model()
    if entity == "classroom":
        _normalize_class_form(payload, col_data, obj)
    if entity == "holiday":
        _normalize_holiday_year(col_data, obj)
    for key, value in col_data.items():
        if value is None:
            # 非空列的空值兜底：文本列落空串，其余用列默认值，避免 MySQL「cannot be null」
            col = model.__table__.columns[key]
            if not col.nullable:
                if isinstance(col.type, (String, Text)):
                    value = ""
                elif col.default is not None and not callable(col.default.arg):
                    value = col.default.arg
        setattr(target, key, value)
    if hasattr(target, "extra"):
        if obj is not None:
            merged = dict(obj.extra or {})
            merged.update(extra_data)
            target.extra = merged
        elif extra_data:
            target.extra = extra_data
    return target


def _normalize_holiday_year(col_data: dict[str, Any], obj: Any) -> None:
    """节假日的 `year` 一律按日期推导（模型默认值是 0，字段定义里也没有 year）。

    节假日管理列表按 `year` 等值筛选，而校历着色按 `day` 命中：
    year 留 0 时这条记录在任何年份下都筛不出来，日历却照样标红。
    """
    day = col_data.get("day") or getattr(obj, "day", "") or ""
    col_data["year"] = year_of_day(str(day))


def _normalize_class_form(
    payload: dict[str, Any], col_data: dict[str, Any], obj: Any
) -> None:
    """班级授课形式留空时补默认值：集中班按名称识别，其余按学习方式判定。

    教学任务与排课的班级下拉都按授课形式过滤，留空会导致班级选不到。
    编辑时未提交该字段则保持原值不动。
    """
    if col_data.get("class_form"):
        return
    if "class_form" not in payload and obj is not None:
        return
    name = str(col_data.get("name") or getattr(obj, "name", "") or "")
    study_mode = str(col_data.get("study_mode") or getattr(obj, "study_mode", "") or "")
    if "集中" in name:
        col_data["class_form"] = "非全日制集中班"
    elif study_mode == "非全日制":
        col_data["class_form"] = "非全日制周末班"
    else:
        col_data["class_form"] = "全日制"


def sync_task_classes(db: Session, obj: Any, class_ids: Any) -> None:
    """同步教学班↔开课班级的关联（新增 / 删除差异）。"""
    class_ids = [int(c) for c in (class_ids or [])]
    existing = db.query(TeachingTaskClass).filter(
        TeachingTaskClass.task_id == obj.id
    ).all()
    existing_ids = {e.class_id for e in existing}
    for cid in class_ids:
        if cid not in existing_ids:
            db.add(TeachingTaskClass(task_id=obj.id, class_id=cid))
    for e in existing:
        if e.class_id not in set(class_ids):
            db.delete(e)


def class_restriction_label(study_mode: str | None, name: str | None) -> str:
    """班级在「选课限制」文案里的唯一标识：「学习方式+班级名称」。

    「不限」没有区分意义；班级名称里已含学习方式（如 工程管理周末1班）时不重复拼接，
    与表单里选中开课班级后自动生成的文案保持一致。
    """
    mode = _rs(study_mode)
    class_name = _rs(name)
    if mode not in ("全日制", "非全日制") or mode in class_name:
        return class_name
    return f"{mode}{class_name}"


def classes_capacity(classes) -> int:
    """课程容量 = 开课班级人数之和。"""
    return sum(int(c.student_count or 0) for c in classes if c is not None)


def classes_restriction(classes) -> str:
    """选课限制 = 「仅限 X、Y 选课」，X/Y 为班级的学习方式+班级名称（按选择顺序去重）。"""
    names: list[str] = []
    for c in classes:
        if c is None:
            continue
        label = class_restriction_label(c.study_mode, c.name)
        if label and label not in names:
            names.append(label)
    return f"仅限 {'、'.join(names)} 选课" if names else ""


def autofill_task_capacity_and_restriction(
    db: Session, data: dict[str, Any], class_ids: Any
) -> None:
    """Excel 里没有课程容量 / 选课限制时，按开课班级补齐（原地修改 data）。

    只补空值：Excel 里写了值、或班级人数未维护（班级列表为空）时保持原样，
    补齐结果与表单里选完班级自动生成的值一致，两个入口不会打架。
    """
    ids = [int(c) for c in (class_ids or [])]
    if not ids:
        return
    classes = [db.get(ClassRoom, cid) for cid in ids]
    if data.get("capacity") in (None, ""):
        total = classes_capacity(classes)
        if total > 0:
            data["capacity"] = total
    if not _rs(data.get("restriction")):
        data["restriction"] = classes_restriction(classes)


def coerce_field(field: dict[str, Any], value: Any) -> Any:
    """按字段类型转换提交值。"""
    import json as _json

    if value is None or value == "":
        return None
    t = field.get("field_type", "text")
    if t == "number":
        try:
            f = float(value)
        except (TypeError, ValueError):
            return None
        return int(f) if f.is_integer() else f
    if t == "switch":
        if isinstance(value, str):
            return 1 if value in ("是", "Y", "y", "true", "True", "1") else 0
        return 1 if value else 0
    if t == "teacher_multi":
        return [int(i) for i in value] if isinstance(value, list) else value
    if t == "ref_multi":
        return [int(i) for i in value] if isinstance(value, list) else value
    if t == "json":
        # JSON 字段：前端提交的是字符串，需要 JSON.parse；已是 list/dict 就直接返回
        if isinstance(value, (list, dict)):
            return value
        try:
            return _json.loads(value)
        except (TypeError, ValueError):
            return None
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    return str(value)