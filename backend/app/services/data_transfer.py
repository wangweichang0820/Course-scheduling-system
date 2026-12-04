"""通用模块的 Excel 导入 / 导出。

表头使用固定字段定义中的字段名称（label），列顺序与定义一致，
因此导出的文件可以直接改完再导入，字段不丢。

导入既支持新增，也支持按唯一键覆盖更新，逐行独立事务：
某一行出错只回滚该行，其余行照常写入，错误行带行号回显。
"""

from __future__ import annotations

import io
import re
from datetime import date, datetime
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.services.module_schema import (
    NON_DATA_FIELD_TYPES,
    module_schema,
    task_restriction_default,
)
from app.services.record_serialize import serialize
from app.services.records import (
    ENTITY_REGISTRY,
    autofill_task_capacity_and_restriction,
    build_query,
    get_model,
)

# 导入时用于判断新增/ 覆盖的唯一键
UNIQUE_KEYS: dict[str, list[str]] = {
    "semester": ["code"],
    "classroom": ["code"],
    "teacher": ["teacher_no"],
    "course": ["code"],
    # 教室没有编号，用「所属楼栋 + 房间号」判重
    "venue": ["building_id", "room_no"],
    "campus": ["name"],
    "building": ["campus_id", "name"],
    # 教学任务：同一学期、课程、课序号与授课形式视为同一教学班，重复导入时覆盖更新
    "teaching_task": ["semester", "course_id", "section_no", "class_form"],
}

# 关联字段在 Excel 里用什么文字标识
REF_MATCH_FIELDS: dict[str, list[str]] = {
    "teacher": ["teacher_no", "name"],
    "course": ["code", "name"],
    "classroom": ["code", "name"],
    "venue": ["room_no"],
    "campus": ["name"],
    "building": ["name"],
    "semester": ["code"],
}

HEADER_FILL = PatternFill("solid", fgColor="4472C4")
HEADER_FONT = Font(bold=True, color="FFFFFF")
MAX_EXPORT_ROWS = 50000


def _s(value: Any) -> str:
    """把单元格 / 表单值统一成干净字符串。"""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (list, tuple, set)):
        return "、".join(str(v) for v in value if str(v) != "")
    if isinstance(value, dict):
        return str(value)
    return str(value).strip()


# 课表识别写进备注的推导文本都以这些前缀开头，重复导入时据此判断「不是手工文案」
GRID_REMARK_PREFIXES = ("【课表识别】", "课表说明：", "第三任课教师：")

# 教学任务导入（Excel）的备注统一口径：入库时直接写这句话，与页面手工新增任务的默认备注一致
IMPORT_REMARK = "请尽量安排主校区。"


def _is_grid_remark(text: Any) -> bool:
    """备注是否为上一次课表识别生成的推导文本。"""
    return _s(text).startswith(GRID_REMARK_PREFIXES)


def _teacher_names(ids: list[int], db: Session) -> str:
    from app.models import Teacher

    names = []
    for tid in ids:
        t = db.get(Teacher, int(tid))
        if t:
            names.append(t.name)
    return "、".join(names)


def _ref_multi_labels(db: Session, ref: str, ids: list[Any]) -> str:
    """多选关联字段导出成可读文本（如开课班级导出班级代码）。"""
    if ref not in ENTITY_REGISTRY:
        return ""
    model = get_model(ref)
    labels: list[str] = []
    for raw in ids or []:
        try:
            rid = int(raw)
        except (TypeError, ValueError):
            continue
        target = db.get(model, rid)
        if target is None:
            continue
        # 班级用代码（唯一且简短），其它实体优先名称
        attrs = ("code", "name") if ref == "classroom" else ("name", "code")
        for attr in attrs:
            label = _s(getattr(target, attr, ""))
            if label:
                labels.append(label)
                break
    return "、".join(labels)


def _ref_label(db: Session, field: dict[str, Any], obj: Any) -> str:
    """关联字段导出成可读文本，而不是内部 id。"""
    value = getattr(obj, field["key"], None)
    if not value:
        return ""
    entity = field.get("ref")
    if entity not in ENTITY_REGISTRY:
        return ""
    target = db.get(get_model(entity), value)
    if target is None:
        return ""
    # 课程 / 教师带编号导出（如「M001 管理信息系统」「T001 张三」），
    # 既方便阅读，也能在导入时按编号精确匹配
    if entity == "course":
        return " ".join(p for p in (_s(target.code), _s(target.name)) if p)
    if entity == "teacher":
        return " ".join(p for p in (_s(target.teacher_no), _s(target.name)) if p)
    for attr in ("name", "code"):
        text = _s(getattr(target, attr, ""))
        if text:
            return text
    return ""


def _cell_value(db: Session, field: dict[str, Any], obj: Any, data: dict[str, Any]) -> Any:
    key = field["key"]
    if field.get("field_type") == "teacher_multi":
        ids = data.get(key) or []
        return _teacher_names([int(i) for i in ids], db) if ids else ""
    if field.get("field_type") == "ref_multi":
        return _ref_multi_labels(db, field.get("ref", ""), data.get(key) or [])
    if field.get("field_type") == "ref":
        return _ref_label(db, field, obj)
    value = data.get(key)
    if value is None:
        return ""
    if isinstance(value, (int, float, date, datetime)):
        return value
    return _s(value)


REQUIRED_FILL = PatternFill("solid", fgColor="C00000")

TEACHING_TASK_EXAMPLES: list[dict[str, str]] = [
    {
        "semester": "2026-2027 秋季",
        "course_id": "M001 管理信息系统",
        "open_classes": "MEM2026-1、MEM2026-2",
        "section_no": "01",
        "teacher_id": "T001 张三",
        "teacher2_id": "T002 李四",
        # 课程容量 / 选课限制留空：导入时按开课班级自动生成（填了则以填写的为准）
        "capacity": "",
        "restriction": "",
        "remark": IMPORT_REMARK,
        "class_form": "全日制",
    },
    {
        "semester": "2026-2027 秋季",
        "course_id": "M002 项目管理",
        "open_classes": "MEM2026-3",
        "section_no": "02",
        "teacher_id": "T003 王五",
        "teacher2_id": "",
        "capacity": "",
        "restriction": "",
        "remark": "",
        "class_form": "非全日制周末班",
    },
]


def _template_fill_hint(field: dict[str, Any], entity: str = "") -> str:
    """模板 / 说明页里的「怎么填」。"""
    t = field.get("field_type", "text")
    ref = field.get("ref", "")
    if t == "ref":
        if ref == "teacher":
            return "填工号或姓名，推荐「工号 姓名」（如 T001 张三）；只填姓名且系统中不存在时会自动创建教师档案"
        if ref == "course":
            return "填课程号或课程名称（如 M001 / 管理信息系统），也可写成「课程号 课程名称」"
        if ref == "classroom":
            return "填班级代码或班级名称（如 MEM2026-1）"
        if ref in ENTITY_REGISTRY:
            return f"填{ENTITY_REGISTRY[ref]['label']}的名称或编号"
        return "填系统中已有记录的名称或编号"
    if t == "ref_multi":
        return "可填多个，用顿号 / 逗号分隔；每项填班级代码或班级名称（如 MEM2026-1、MEM2026-2）"
    if field["key"] == "capacity":
        return "可留空：导入时按开课班级人数自动汇总；填写则以填写的为准"
    if field["key"] == "restriction":
        return "可留空：导入时按开课班级自动生成「仅限 学习方式+班级名称 选课」；填写则以填写的为准"
    if entity == "teaching_task" and field["key"] == "remark":
        return f"可留空：导入时本列统一写入「{IMPORT_REMARK}」，填写的内容不会被保留"
    if t == "semester":
        return "填已有学期标识，如 2026-2027 秋季"
    if t in ("select", "radio"):
        options = " / ".join(str(o) for o in (field.get("options") or []))
        return f"可选值：{options}" if options else "填下拉选项之一"
    if t == "number":
        return "填数字"
    if t == "date":
        return "格式 YYYY-MM-DD"
    if t == "switch":
        return "填 是 / 否"
    if t == "textarea":
        return "文本，可较长"
    return "文本"


def _apply_select_validation(ws: Any, column: int, field: dict[str, Any]) -> None:
    """给下拉字段加 Excel 数据验证，减少填错。"""
    options = [str(o) for o in (field.get("options") or [])]
    if field.get("field_type") not in ("select", "radio") or not options:
        return
    formula = '"' + ",".join(options) + '"'
    if len(formula) > 255:
        return
    dv = DataValidation(
        type="list", formula1=formula, allow_blank=True,
        showErrorMessage=True, showInputMessage=True,
    )
    dv.errorTitle = "取值不在范围内"
    dv.error = f"请选择：{'/'.join(options)}"
    dv.promptTitle = field["label"]
    dv.prompt = f"请选择：{'/'.join(options)}"
    ws.add_data_validation(dv)
    col = get_column_letter(column)
    dv.add(f"{col}2:{col}500")


def build_import_template_xlsx(entity: str, class_form: str = "") -> bytes:
    """按模块字段定义生成导入模板（表头与页面字段一致）。

    第一张表只放表头，可直接在下面填数据；字段填写方式、取值说明与示例
    放在「填写说明」表，避免示例行被误导入。
    """
    if entity not in ENTITY_REGISTRY:
        raise KeyError(entity)
    fields = [f for f in module_schema(entity) if f["field_type"] not in NON_DATA_FIELD_TYPES]

    wb = Workbook()
    ws = wb.active
    ws.title = "导入模板"
    ws.sheet_properties.tabColor = "4472C4"

    for idx, field in enumerate(fields, start=1):
        cell = ws.cell(row=1, column=idx, value=field["label"])
        cell.fill = REQUIRED_FILL if field["required"] else HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        hint = _template_fill_hint(field, entity)
        note = f"{field.get('help') or field['label']}\n填写：{hint}"
        if entity == "teaching_task" and field["key"] == "class_form":
            note += "\n在「导入与确认」页导入时，弹窗所选授课形式会自动带入，本列可留空"
        cell.comment = Comment(note, "系统")
        cell.comment.width = 360
        cell.comment.height = 140
        width = 30 if field["key"] in ("restriction", "remark") else max(
            12, min(26, len(field["label"]) * 2 + 8)
        )
        ws.column_dimensions[get_column_letter(idx)].width = width
        _apply_select_validation(ws, idx, field)

    ws.row_dimensions[1].height = 34
    ws.freeze_panes = "A2"

    info = wb.create_sheet("填写说明")
    info.sheet_properties.tabColor = "70AD47"
    info.column_dimensions["A"].width = 20
    info.column_dimensions["B"].width = 10
    info.column_dimensions["C"].width = 52
    info.column_dimensions["D"].width = 44

    info.merge_cells("A1:D1")
    title = info.cell(row=1, column=1, value=f"{ENTITY_REGISTRY[entity]['label']}导入模板 · 填写说明")
    title.font = Font(bold=True, size=14)
    info.merge_cells("A2:D2")
    steps = info.cell(
        row=2, column=1,
        value="使用方法：在「导入模板」表头下方逐行填写，然后回到系统点击「导入 Excel」；"
              "可先选「校验预览」只检查不写库。表头请勿改名、删除或增加未定义的列。",
    )
    steps.alignment = Alignment(wrap_text=True, vertical="center")
    info.row_dimensions[2].height = 38

    headers = ["列名", "是否必填", "填写方式", "说明"]
    for col, text in enumerate(headers, start=1):
        cell = info.cell(row=4, column=col, value=text)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")

    row = 5
    for field in fields:
        info.cell(row=row, column=1, value=field["label"])
        info.cell(row=row, column=2, value="必填" if field["required"] else "选填")
        info.cell(row=row, column=3, value=_template_fill_hint(field, entity))
        info.cell(row=row, column=4, value=field.get("help") or "")
        for col in range(1, 5):
            info.cell(row=row, column=col).alignment = Alignment(wrap_text=True, vertical="top")
        row += 1

    notes = [
        "逐行独立导入：某一行出错只跳过该行，其余行正常写入，错误行会带行号回显。",
        "必填列为空、关联记录找不到、下拉值不在范围内时，该行会被判为失败。",
        "重复导入时留空的单元格不会清空已有值；需要清空请到页面上编辑。",
    ]
    unique_keys = UNIQUE_KEYS.get(entity)
    if unique_keys:
        labels = {f["key"]: f["label"] for f in fields}
        key_text = " + ".join(labels.get(k, k) for k in unique_keys)
        notes.append(f"重复导入时按「{key_text}」匹配已有记录并覆盖更新，不会新增重复项。")
    if entity == "teaching_task":
        notes.append(
            "课程 / 教师不存在时会自动创建：课程按填写的课程号或名称建档（学时、学分为 0，"
            "请在课程模块补全）；教师按姓名建档并生成 T 开头工号。"
        )
        notes.append(
            "开课班级必须提前存在，导入不会自动创建班级。"
        )
        notes.append(
            "「课程容量」「选课限制」可留空：导入时按开课班级自动补齐——容量取所选班级人数之和，"
            "限制生成「仅限 学习方式+班级名称 选课」；已填写的以填写内容为准，入库后仍可编辑。"
        )
        notes.append(
            "「备注」列导入时统一写入「" + IMPORT_REMARK + "」，文件里填了也不会保留；"
            "需要别的备注请入库后在页面上编辑（课表识别导入生成的推导备注不受影响）。"
        )
        notes.append(
            "授课形式：在「教学任务 → 导入与确认」页导入时，弹窗里选择的授课形式会自动带入，"
            "本列可留空；文件里填了本列时必须与所选授课形式一致，否则该行会被拦下。"
        )
        if class_form:
            notes.append(f"当前下载的模板对应授课形式：{class_form}。")

    row += 1
    for note in notes:
        info.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
        cell = info.cell(row=row, column=1, value=f"· {note}")
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        info.row_dimensions[row].height = 30
        row += 1

    if entity == "teaching_task":
        row += 1
        info.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
        tip = info.cell(
            row=row, column=1,
            value="填写示例（仅供参照，请勿直接连同真实数据一起导入）",
        )
        tip.font = Font(bold=True, color="C00000")
        row += 1
        for col, text in enumerate([f["label"] for f in fields], start=1):
            cell = info.cell(row=row, column=col, value=text)
            cell.fill = HEADER_FILL
            cell.font = HEADER_FONT
        row += 1
        for example in TEACHING_TASK_EXAMPLES:
            for col, field in enumerate(fields, start=1):
                value = example.get(field["key"], "")
                if field["key"] == "class_form" and class_form:
                    value = class_form
                info.cell(row=row, column=col, value=value)
            row += 1

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_entity_xlsx(
    entity: str, db: Session, keyword: str = "", filters: dict | None = None,
    sort_by: str = "", sort_order: str = "asc",
) -> bytes:
    """把某个实体的数据导出成 xlsx 字节流（导出全部匹配记录，不限当前页）。"""
    # 序号等非数据字段只在页面上展示，不进 Excel
    fields = [f for f in module_schema(entity) if f["field_type"] not in NON_DATA_FIELD_TYPES]
    stmt = build_query(entity, db, keyword=keyword, filters=filters or {},
                       sort_by=sort_by, sort_order=sort_order)
    rows = db.execute(stmt).scalars().all()[:MAX_EXPORT_ROWS]

    wb = Workbook()
    ws = wb.active
    ws.title = (ENTITY_REGISTRY[entity]["label"] or entity)[:24]
    ws.append([f["label"] for f in fields])
    for idx in range(1, len(fields) + 1):
        cell = ws.cell(row=1, column=idx)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.freeze_panes = "A2"

    for obj in rows:
        data = serialize(entity, obj, db)
        ws.append([_cell_value(db, f, obj, data) for f in fields])

    widths = [max(10, len(_s(f["label"])) * 2 + 4) for f in fields]
    for i, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse_entity_xlsx(entity: str, content: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    """读取 xlsx，返回 [(行号, {key: 文本})] 与识别到的字段标签。

    表头匹配顺序：字段名 → 字段标签 → 别名（如「工号」也接受「教师号」）。
    """
    all_fields = module_schema(entity)
    # 序号等非数据字段不参与导入；表里若保留同名列，直接忽略
    fields = [f for f in all_fields if f["field_type"] not in NON_DATA_FIELD_TYPES]
    ignored_labels = {
        f["label"] for f in all_fields if f["field_type"] in NON_DATA_FIELD_TYPES
    }
    # 教室类型 / 容量已移除（2026-11-14）：旧导出文件里这两列直接忽略，不再报未定义表头
    if entity == "venue":
        ignored_labels |= {"教室类型", "容量"}
    by_label = {f["label"]: f for f in fields}
    by_key = {f["key"]: f for f in fields}
    for f in fields:
        for alias in f.get("aliases") or []:
            by_label.setdefault(alias, f)

    wb = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    try:
        ws = wb[wb.sheetnames[0]]
        raw_rows = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()

    if not raw_rows:
        raise ValueError("文件是空的")
    header = [_s(c) for c in raw_rows[0]]
    if not any(header):
        raise ValueError("第一行需要是字段名称行")

    cols: list[dict[str, Any] | None] = []
    unknown: list[str] = []
    for name in header:
        if not name:
            cols.append(None)
            continue
        field = by_label.get(name) or by_key.get(name)
        if field is None:
            if name not in ignored_labels:
                unknown.append(name)
            cols.append(None)
        else:
            cols.append(field)
    if unknown:
        raise ValueError(
            f"表头包含未定义的字段：{'、'.join(unknown)}；"
            f"本模块可用的表头为：{'、'.join(f['label'] for f in fields)}"
        )
    known = [f["label"] for f in cols if f is not None]
    if not known:
        raise ValueError("未识别到任何已定义字段")

    items: list[dict[str, Any]] = []
    for row_no, raw_row in enumerate(raw_rows[1:], start=2):
        if raw_row is None or all(_s(c) == "" for c in raw_row):
            continue
        payload: dict[str, Any] = {}
        for field, value in zip(cols, raw_row):
            if field is None:
                continue
            text = _s(value)
            if text == "":
                continue
            payload[field["key"]] = text
        items.append({"row_no": row_no, "payload": payload})
    return items, known


COURSE_CODE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._-]*\d[A-Za-z0-9._-]*$")
AUTO_COURSE_CODE_PREFIX = "TMP"


def _split_course_text(text: str) -> tuple[str, str]:
    """拆出课程号与课程名称：C403026B 专业外语 / C403026B / 专业外语。"""
    raw = " ".join(text.split())
    if not raw:
        return "", ""
    parts = raw.split(" ", 1)
    if COURSE_CODE_RE.match(parts[0]):
        return parts[0], (parts[1].strip() if len(parts) > 1 else "")
    return "", raw


def _next_auto_course_code(db: Session) -> str:
    """生成 TMP0001 形式的临时课程号，供没有课程号的课程导入时使用。"""
    from app.models import Course

    codes = set(
        db.execute(
            select(Course.code).where(Course.code.like(f"{AUTO_COURSE_CODE_PREFIX}%"))
        ).scalars().all()
    )
    n = 1
    while f"{AUTO_COURSE_CODE_PREFIX}{n:04d}" in codes:
        n += 1
    return f"{AUTO_COURSE_CODE_PREFIX}{n:04d}"


def _resolve_course(
    db: Session, text: str, auto_created: list[dict[str, str]] | None = None
) -> int | None:
    """课程按课程号 / 课程名称匹配；不存在时自动建档（学时、学分留 0 待补）。"""
    from app.models import Course

    raw = text.strip()
    code, name = _split_course_text(raw)
    if code:
        found = db.execute(
            select(Course).where(Course.code == code).limit(1)
        ).scalars().first()
        if found is not None:
            return found.id
    # 名称优先用拆分出的部分；只填课程号时再用原始文本兜底
    for candidate in dict.fromkeys(n for n in (name, raw) if n):
        found = db.execute(
            select(Course).where(Course.name == candidate).limit(1)
        ).scalars().first()
        if found is not None:
            return found.id

    course_code = code or _next_auto_course_code(db)
    course_name = name or code
    if not course_name:
        return None
    missing = ["学时", "学分"]
    if not name:
        missing.insert(0, "课程名称")
    if not code:
        missing.insert(0, "课程号")
    course = Course(
        code=course_code,
        name=course_name,
        hours=0,
        credit=0,
        remark=f"由教学任务导入自动创建；{'、'.join(missing)}待补充",
    )
    db.add(course)
    db.flush()
    if auto_created is not None:
        auto_created.append({"code": course_code, "name": course_name})
    return course.id


def _resolve_ref(
    db: Session,
    field: dict[str, Any],
    text: str,
    auto_created: dict[str, list[dict[str, str]]] | None = None,
) -> int | None:
    """按名称 / 编号解析关联记录 id；课程、教师不存在时自动创建。"""
    from app.models import Teacher
    from app.services.teachers import find_or_create

    entity = field.get("ref")
    if entity not in ENTITY_REGISTRY:
        return None
    if entity == "teacher":
        # 支持「T001 张三」「T001」「张三」三种写法；只填编号时先按工号匹配
        parts = text.split(maxsplit=1)
        provided_no = parts[0] if len(parts) == 2 else ""
        if len(parts) == 2:
            teacher, created = find_or_create(db, parts[0], parts[1])
        else:
            found = db.execute(
                select(Teacher).where(Teacher.teacher_no == text).limit(1)
            ).scalars().first()
            teacher, created = (found, False) if found else find_or_create(db, "", text)
        if teacher is None:
            return None
        if created:
            if not provided_no:
                teacher.remark = "由教学任务导入自动创建；正式工号待补充"
            if auto_created is not None:
                auto_created["teachers"].append(
                    {"teacher_no": teacher.teacher_no, "name": teacher.name}
                )
        return teacher.id
    if entity == "course":
        return _resolve_course(
            db, text, (auto_created or {}).get("courses")
        )
    model = get_model(entity)
    for attr in REF_MATCH_FIELDS.get(entity, []):
        if not hasattr(model, attr):
            continue
        found = db.execute(
            select(model).where(getattr(model, attr) == text).limit(1)
        ).scalars().first()
        if found is not None:
            return found.id
    return None


def _validate_row(
    db: Session,
    fields: list[dict[str, Any]],
    payload: dict[str, Any],
    auto_created: dict[str, list[dict[str, str]]] | None = None,
) -> dict[str, Any]:
    """按字段定义校验一行，返回可直接写库的数据。"""
    problems: list[str] = []
    out: dict[str, Any] = {}

    for f in fields:
        raw = payload.get(f["key"])
        text = _s(raw)
        if text == "":
            if f["required"]:
                problems.append(f"{f['label']}不能为空")
            continue

        t = f.get("field_type", "text")
        if t == "number":
            try:
                out[f["key"]] = float(text)
            except ValueError:
                problems.append(f"{f['label']}「{text}」应为数字")
        elif t == "switch":
            out[f["key"]] = 1 if text in ("是", "Y", "true", "1") else 0
        elif t == "date":
            try:
                date.fromisoformat(text[:10])
                out[f["key"]] = text[:10]
            except ValueError:
                problems.append(f"{f['label']}「{text}」日期格式应为 YYYY-MM-DD")
        elif t in ("select", "radio"):
            options = [str(o) for o in (f.get("options") or [])]
            # 等价取值写法（如「是否全日制」列里的「是 / 否」）
            text = (f.get("value_aliases") or {}).get(text, text)
            if options and text not in options:
                problems.append(f"{f['label']}「{text}」不在可选范围（{'/'.join(options)}）")
            else:
                out[f["key"]] = text
        elif t in ("teacher_multi", "ref_multi"):
            parts = [p.strip() for p in re.split(r"[、,，;；]", text) if p.strip()]
            ids: list[int] = []
            for p in parts:
                ref_field = {"ref": "teacher"} if t == "teacher_multi" else {"ref": f.get("ref")}
                ref_id = _resolve_ref(db, ref_field, p, auto_created)
                if ref_id is None:
                    hint = "（班级不会自动创建，请先在「班级」模块维护）" if f.get("ref") == "classroom" else ""
                    problems.append(f"{f['label']}：系统中找不到「{p}」{hint}")
                elif ref_id not in ids:
                    ids.append(ref_id)
            if not parts:
                problems.append(f"{f['label']}不能为空")
            elif ids:
                out[f["key"]] = ids
        elif t == "ref":
            ref_id = _resolve_ref(db, f, text, auto_created)
            if ref_id is None:
                hint = "（班级不会自动创建，请先在「班级」模块维护）" if f.get("ref") == "classroom" else ""
                problems.append(f"{f['label']}：系统中找不到「{text}」{hint}")
            else:
                out[f["key"]] = ref_id
        else:
            out[f["key"]] = text

    if problems:
        raise ValueError("；".join(problems))
    return out


def ensure_teacher_accounts(db: Session, teacher_ids: set[int], dry_run: bool = False) -> list[dict[str, str]]:
    """按工号为教师自动创建账号：用户名 = 工号，初始密码 = 工号（已存在则跳过）。"""
    from app.models import Teacher, User
    from app.services.teachers import ensure_accounts

    ids = sorted(t for t in teacher_ids if t and t > 0)
    if not ids:
        return []
    teachers = db.execute(
        select(Teacher).where(Teacher.id.in_(ids))
    ).scalars().all()
    candidates = {
        (t.teacher_no or "").strip(): t
        for t in teachers
        if (t.teacher_no or "").strip()
    }
    if not candidates:
        return []
    existing = set(
        db.execute(
            select(User.username).where(User.username.in_(list(candidates)))
        ).scalars().all()
    )
    pending = [t for no, t in candidates.items() if no not in existing]
    if pending and not dry_run:
        ensure_accounts(db, pending)
        db.commit()
    return [{"username": (t.teacher_no or "").strip(), "name": t.name} for t in pending]


def _apply_task_import_context(
    db: Session, data: dict[str, Any], locked_class_form: str = ""
) -> None:
    """教学任务导入的上下文校验：学期必须存在、授课形式必须可确定。"""
    from app.models import Semester
    from app.models.org import CLASS_FORM_OPTIONS

    if locked_class_form and locked_class_form not in CLASS_FORM_OPTIONS:
        raise ValueError(f"授课形式「{locked_class_form}」不在可选范围（{'/'.join(CLASS_FORM_OPTIONS)}）")

    semester = _s(data.get("semester"))
    exists = db.execute(
        select(Semester.id).where(Semester.code == semester).limit(1)
    ).scalars().first()
    if exists is None:
        raise ValueError(f"学期「{semester}」不存在，请先在「学年学期」中创建")

    row_form = _s(data.get("class_form"))
    if locked_class_form:
        if row_form and row_form != locked_class_form:
            raise ValueError(
                f"授课形式「{row_form}」与本次导入所选「{locked_class_form}」不一致"
            )
        data["class_form"] = locked_class_form
    elif not row_form:
        raise ValueError("授课形式不能为空：请填写「授课形式」列，或在导入弹窗中选择授课形式")

    if not data.get("open_classes"):
        raise ValueError("开课班级不能为空")


def _task_row_data(
    db: Session,
    payload: dict[str, Any],
    class_form: str,
    row_auto: dict[str, list[dict[str, str]]],
    fields: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], list[int] | None, Any]:
    """解析并校验一行教学任务，返回 (可写库的数据, 开课班级 id, 匹配到的已有教学班)。

    只 flush 不提交：自动创建的课程 / 教师留在会话里，由调用方决定提交或回滚。
    直接导入与「导入与确认」的确认入库共用这段逻辑，保证两条入口口径一致。
    """
    from app.models import TeachingTask

    fields = fields or [
        f for f in module_schema("teaching_task") if f["field_type"] not in NON_DATA_FIELD_TYPES
    ]
    data = _validate_row(db, fields, payload, row_auto)
    _apply_task_import_context(db, data, locked_class_form=class_form)
    # 课序号允许留空，但它是重复匹配键的一部分，统一补空串
    data.setdefault("section_no", "")
    open_class_ids = data.pop("open_classes", None)

    unique_keys = UNIQUE_KEYS["teaching_task"]
    conds = [getattr(TeachingTask, k) == data.get(k) for k in unique_keys]
    missing = [k for k in unique_keys if data.get(k) in (None, "")]
    if missing:
        raise ValueError(f"用于匹配已有记录的字段不能为空：{'、'.join(missing)}")
    existing = db.execute(select(TeachingTask).where(*conds)).scalars().first()
    autofill = existing is None
    if existing is not None:
        # 导入表里没写这两列时，沿用已有记录的值（没写 ≠ 清空，也不自动改写老师手工维护过的文案）
        if data.get("capacity") in (None, "") and existing.capacity:
            data["capacity"] = existing.capacity
        if not _s(data.get("restriction")):
            data["restriction"] = existing.restriction or ""
        if _s(payload.get("_grid_source")) and _s(existing.remark):
            # 课表识别的备注是推导文本：管理员手工写过的备注保留，
            # 上一次课表识别生成的备注则用本次识别结果刷新（课表改了备注要跟着改）
            if not _is_grid_remark(existing.remark):
                data["remark"] = existing.remark
    if not _s(payload.get("_grid_source")):
        # Excel 导入的教学任务备注统一写「请尽量安排主校区。」：
        # 文件里填了什么、已有记录里是什么都不保留，导入即改写；
        # 课表网格识别的推导备注（【课表识别】/课表说明/第三任课教师）走上面那套保留逻辑。
        data["remark"] = IMPORT_REMARK
    if autofill:
        # 导入的 Excel 通常没有课程容量 / 选课限制两列，按开课班级补齐
        autofill_task_capacity_and_restriction(db, data, open_class_ids)
        if not _s(data.get("restriction")):
            # 班级人数未维护时退回按授课形式的默认文案
            data["restriction"] = task_restriction_default(data.get("class_form"))
    return data, open_class_ids, existing


def write_task_row(
    db: Session,
    payload: dict[str, Any],
    class_form: str = "",
    row_auto: dict[str, list[dict[str, str]]] | None = None,
    teacher_ids: set[int] | None = None,
) -> dict[str, Any]:
    """把一行教学任务写入正式表（新增或按唯一键覆盖），不提交事务。"""
    from app.models import TeachingTask
    from app.services.records import apply_payload, sync_task_classes, sync_task_total_hours
    from app.services.teachers import sync_task_teachers

    row_auto = row_auto if row_auto is not None else {"courses": [], "teachers": []}
    data, open_class_ids, existing = _task_row_data(db, payload, class_form, row_auto)
    # 写入前记下原备注，供「导入与确认」页面说明课表识别的推导文本是否被保留
    remark_before = (existing.remark or "") if existing is not None else ""
    for tid in (data.get("teacher_id"), data.get("teacher2_id")):
        if tid and teacher_ids is not None:
            teacher_ids.add(int(tid))

    obj = apply_payload("teaching_task", TeachingTask, data, obj=existing)
    sync_task_total_hours(db, obj)
    if existing is None:
        db.add(obj)
    db.flush()
    if open_class_ids is not None:
        sync_task_classes(db, obj, open_class_ids)
    sync_task_teachers(db, obj, [obj.teacher_id, getattr(obj, "teacher2_id", None)])
    return {
        "action": "updated" if existing is not None else "created",
        "task_id": obj.id,
        "data": data,
        "open_class_ids": open_class_ids or [],
        "remark_before": remark_before,
    }


def preview_task_row(
    db: Session,
    payload: dict[str, Any],
    class_form: str = "",
    row_auto: dict[str, list[dict[str, str]]] | None = None,
) -> dict[str, Any]:
    """只校验、不写库地预演一行教学任务，返回入库后会是怎样的结果。

    调用方若不需要解析过程中自动创建的课程 / 教师，请在拿到结果后回滚会话。
    """
    row_auto = row_auto if row_auto is not None else {"courses": [], "teachers": []}
    data, open_class_ids, existing = _task_row_data(db, payload, class_form, row_auto)
    return {
        "action": "updated" if existing is not None else "created",
        "target_id": existing.id if existing is not None else None,
        "data": data,
        "open_class_ids": open_class_ids or [],
        "remark_before": (existing.remark or "") if existing is not None else "",
    }


def import_entity_xlsx(
    entity: str, db: Session, content: bytes, dry_run: bool = False,
    class_form: str = "",
) -> dict[str, Any]:
    """把 xlsx 导入实体；逐行独立事务，出错行不影响其他行。

    `class_form` 仅用于教学任务：从「全日制 / 非全日制周末班 / 非全日制集中班」
    子菜单导入时锁定授课形式，模板中的同名列可留空。
    """
    from app.services.records import apply_payload, sync_course_task_total_hours

    model = get_model(entity)
    fields = [f for f in module_schema(entity) if f["field_type"] not in NON_DATA_FIELD_TYPES]
    unique_keys = UNIQUE_KEYS.get(entity, [])

    items, matched_labels = parse_entity_xlsx(entity, content)

    stat = {"total_rows": len(items), "created": 0, "updated": 0, "failed": 0}
    errors: list[dict[str, Any]] = []
    used_teacher_ids: set[int] = set()
    auto_courses: dict[str, dict[str, str]] = {}
    auto_teachers: dict[str, dict[str, str]] = {}

    for item in items:
        row_no = item["row_no"]
        payload = item["payload"]
        label = _s(payload.get(unique_keys[0])) if unique_keys else f"第{row_no}行"
        row_auto: dict[str, list[dict[str, str]]] = {"courses": [], "teachers": []}
        try:
            if entity == "teaching_task":
                # 教学任务单独走一套：与「导入与确认」的确认入库共用同一份校验 + 写入逻辑
                if dry_run:
                    action = preview_task_row(db, payload, class_form, row_auto)["action"]
                else:
                    action = write_task_row(
                        db, payload, class_form, row_auto, used_teacher_ids
                    )["action"]
                    db.commit()
            else:
                data = _validate_row(db, fields, payload, row_auto)
                existing = None
                if unique_keys:
                    conds = [getattr(model, k) == data.get(k) for k in unique_keys]
                    missing = [k for k in unique_keys if data.get(k) in (None, "")]
                    if missing:
                        raise ValueError(f"用于匹配已有记录的字段不能为空：{'、'.join(missing)}")
                    existing = db.execute(select(model).where(*conds)).scalars().first()
                action = "updated" if existing is not None else "created"
                if not dry_run:
                    obj = apply_payload(entity, model, data, obj=existing)
                    if entity == "course" and "hours" in data:
                        sync_course_task_total_hours(db, obj)
                    if existing is None:
                        db.add(obj)
                    db.commit()
            for course in row_auto["courses"]:
                auto_courses.setdefault(course["code"], course)
            for teacher in row_auto["teachers"]:
                auto_teachers.setdefault(teacher["teacher_no"], teacher)
            stat[action] += 1
        except Exception as exc:  # noqa: BLE001 单行失败不影响其它行
            db.rollback()
            stat["failed"] += 1
            errors.append({
                "row": row_no,
                "label": label,
                "message": str(getattr(exc, "orig", exc))[:200],
            })

    accounts: list[dict[str, str]] = []
    if entity == "teaching_task" and used_teacher_ids:
        # 教学班导入后，按任课老师工号开通登录账号
        accounts = ensure_teacher_accounts(db, used_teacher_ids, dry_run=dry_run)

    if dry_run:
        # 预览时自动创建的课程 / 教师也要回滚，不能留下未提交数据
        db.rollback()

    verb = "校验完成" if dry_run else "导入完成"
    parts = [f"{verb}：共 {stat['total_rows']} 行"]
    if stat["created"]:
        parts.append(f"新增 {stat['created']}")
    if stat["updated"]:
        parts.append(f"更新 {stat['updated']}")
    if stat["failed"]:
        parts.append(f"失败 {stat['failed']}")
    auto_verb = "将自动创建" if dry_run else "已自动创建"
    if auto_courses:
        parts.append(f"{auto_verb}课程 {len(auto_courses)} 门")
    if auto_teachers:
        parts.append(f"{auto_verb}教师 {len(auto_teachers)} 位")
    if accounts:
        verb2 = "将创建" if dry_run else "已创建"
        parts.append(f"{verb2}教师账号 {len(accounts)} 个（用户名/初始密码 = 工号）")

    return {
        "ok": True,
        "dry_run": dry_run,
        "entity": entity,
        "label": ENTITY_REGISTRY[entity]["label"],
        "fields": matched_labels,
        "created": stat["created"],
        "updated": stat["updated"],
        "failed": stat["failed"],
        "total_rows": stat["total_rows"],
        "errors": errors[:200],
        "error_count": len(errors),
        "courses_created": len(auto_courses),
        "teachers_created": len(auto_teachers),
        "auto_courses": [auto_courses[k] for k in sorted(auto_courses)][:100],
        "auto_teachers": [auto_teachers[k] for k in sorted(auto_teachers)][:100],
        "accounts_created": len(accounts),
        "accounts": accounts[:100],
        "message": "，".join(parts),
    }