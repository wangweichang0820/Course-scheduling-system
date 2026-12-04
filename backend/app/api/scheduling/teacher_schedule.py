"""教师课表（管理员视角）与教师周次标注接口。

- GET    /teacher-timetables ：按教师分组的本学期课表（管理员专用，批量导出也用它）
- GET    /teacher-marks/presets ：预设标签与建议配色
- GET    /teacher-marks      ：标注列表（管理员全部 / 教师仅本人，教师视角在 SQL 层收敛）
- POST   /teacher-marks      ：新增标注（仅管理员）
- PUT    /teacher-marks/{id} ：修改标注（仅管理员）
- DELETE /teacher-marks/{id} ：删除标注（仅管理员）
- POST   /teacher-marks/import-preview ：外部课表多文件解析预览（仅管理员，不落库）
- POST   /teacher-marks/import-confirm ：审核后的批量导入（仅管理员，落「其他」标注）

标注只是叠加在课表上的色块，不写任何排课数据；可见性规则是
「仅管理员与这位老师本人」，因此读取接口对教师强制 `teacher_id = 本人`。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin, resolve_teacher
from app.database import get_db
from app.models import TeacherWeekMark, User
from app.services.scheduling.teacher_mark_import import (
    IMPORT_COLOR,
    IMPORT_LABEL,
    IMPORT_PRESET,
    parse_timetable_workbook,
)
from app.services.scheduling.teacher_marks import (
    MarkError,
    create_mark,
    create_tag,
    delete_mark,
    delete_tag,
    list_marks,
    list_tags,
    normalize_payload,
    update_mark,
)
from app.services.scheduling.teacher_timetable import teacher_timetables
from app.services.scheduling import mark_conflicts

router = APIRouter()


class TeacherMarkIn(BaseModel):
    """一条标注：位置（星期 + 节次区间 + 周次位图）+ 标签与配色。"""

    semester: str = ""
    teacher_id: int = 0
    label: str = ""
    color: str = ""
    preset: str = ""
    day_of_week: int = 1
    start_period: int = 1
    end_period: int = 2
    week_pattern: str = ""
    remark: str = ""
    # 导入课程明细（source/course_name/…）；手工标注不传时后端保留原值，
    # 传了则整体覆盖（标注管理里清空课号 / 地点等明细也能生效）
    extra: dict | None = None


class TeacherMarkTagIn(BaseModel):
    """一个自定义标签：文本 + 配色。"""

    label: str = ""
    color: str = ""


def _guard(err: MarkError) -> None:
    raise HTTPException(status_code=400, detail=str(err))


def _id_list(raw: str) -> list[int]:
    """从「1,3, 5」这类串里取出数字 id，容忍空格、中文逗号与多余分隔符。"""
    return [int(p) for p in (raw or "").replace("，", ",").split(",") if p.strip().isdigit()]


@router.get("/teacher-timetables")
def get_teacher_timetables(
    semester: str = "",
    class_form: str = "",
    teacher_ids: str = "",
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """教师课表：一次返回多位老师本学期的课（`teacher_ids` 逗号分隔，留空=全部有课老师）。"""
    semester = (semester or "").strip()
    if not semester:
        raise HTTPException(status_code=400, detail="请选择学期")
    ids = _id_list(teacher_ids)
    return teacher_timetables(db, semester, ids or None, class_form=(class_form or "").strip())


@router.get("/teacher-marks/presets")
def teacher_mark_presets(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """标签列表（文本 + 配色），前端选择器用；读自定义标签表，落库存最终值。"""
    return {"items": list_tags(db)}


@router.get("/teacher-mark-tags")
def get_teacher_mark_tags(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """自定义标签列表（管理员与教师都可读，教师标注时也要选标签）。"""
    return {"items": list_tags(db)}


@router.post("/teacher-mark-tags")
def post_teacher_mark_tag(
    payload: TeacherMarkTagIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    """新增标签（仅管理员）。"""
    try:
        return {"ok": True, "item": create_tag(db, payload.model_dump(), operator=user.username)}
    except MarkError as e:
        _guard(e)


@router.delete("/teacher-mark-tags/{tag_id}")
def remove_teacher_mark_tag(
    tag_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """删除标签（仅管理员）；已有标注存的是最终 label/color，不受影响。"""
    if not delete_tag(db, tag_id):
        raise HTTPException(status_code=404, detail="标签不存在")
    return {"ok": True}


@router.get("/teacher-marks")
def get_teacher_marks(
    semester: str = "",
    teacher_id: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """标注列表：管理员可按教师筛选，教师只能拿到本人名下的标注。"""
    teacher = resolve_teacher(db, user)
    if teacher is not None:
        # 非管理员：无论前端传谁都收敛到本人
        return {"items": list_marks(db, semester=semester, teacher_id=teacher.id)}
    return {"items": list_marks(db, semester=semester, teacher_id=teacher_id or None)}


@router.post("/teacher-marks")
def post_teacher_mark(
    payload: TeacherMarkIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    try:
        return {"ok": True, "item": create_mark(
            db, payload.model_dump(), operator=user.username
        )}
    except MarkError as e:
        _guard(e)


@router.put("/teacher-marks/{mark_id}")
def put_teacher_mark(
    mark_id: int,
    payload: TeacherMarkIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    try:
        return {"ok": True, "item": update_mark(db, mark_id, payload.model_dump())}
    except MarkError as e:
        _guard(e)


@router.delete("/teacher-marks/{mark_id}")
def remove_teacher_mark(
    mark_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    if not delete_mark(db, mark_id):
        raise HTTPException(status_code=404, detail="标注不存在")
    return {"ok": True}


# ---------------------------------------------------------------------------
# 外部课表导入：教务系统的教师课表 xlsx → 「其他」标注（不写排课数据）
# ---------------------------------------------------------------------------
class MarkImportItem(BaseModel):
    """审核后的一条导入课程：位置 + 课程明细（明细落 extra JSON）。"""

    teacher_id: int = 0
    semester: str = ""
    course_name: str = ""
    course_code: str = ""
    section_no: str = ""
    day_of_week: int = 1
    start_period: int = 1
    end_period: int = 1
    week_pattern: str = ""
    location: str = ""
    remark: str = ""
    source_file: str = ""


class MarkImportIn(BaseModel):
    items: list[MarkImportItem]


@router.post("/teacher-marks/check-conflicts")
def check_teacher_mark_conflicts(
    payload: MarkImportIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """审核页实时复核：编辑教师/学期/星期/节次/周次后重算与系统排课的教师时间冲突。"""
    return {"conflicts": mark_conflicts.check_rows_conflicts(
        db, [it.model_dump() for it in payload.items]
    )}


@router.post("/teacher-marks/import-preview")
async def import_teacher_marks_preview(
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """多文件解析预览：文件名主干=工号；单文件失败不中断整批，错误随文件摘要返回。"""
    if not files:
        raise HTTPException(status_code=400, detail="请选择要导入的课表文件")
    metas: list[dict] = []
    items: list[dict] = []
    for fi, f in enumerate(files):
        content = await f.read()
        meta = parse_timetable_workbook(f.filename or "", content, db, file_index=fi)
        metas.append({k: meta[k] for k in (
            "file", "file_index", "teacher_no", "teacher_id", "teacher_name",
            "semester_raw", "semester_guess", "errors",
        )})
        items.extend(meta["rows"])
    # 教师时间冲突预校验：与系统排课单同教师同时间（星期+节次+周次）重叠的行带上冲突清单，
    # 审核页标「冲突」标签；确认导入时服务端还会再校一次
    conflicts = mark_conflicts.check_rows_conflicts(db, items)
    for row, conf in zip(items, conflicts):
        row["conflicts"] = conf
    return {"files": metas, "items": items}


@router.post("/teacher-marks/import-confirm")
def import_teacher_marks_confirm(
    payload: MarkImportIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
):
    """确认导入：标签/配色服务端统一强制为「其他」，单事务批量落库。"""
    if not payload.items:
        raise HTTPException(status_code=400, detail="没有可导入的数据")
    # 教师时间冲突硬校验：老师不能同时在两个不同的班级授课，
    # 冲突行须调整周次/节次/教师或删除后才能导入
    conflicts = mark_conflicts.check_rows_conflicts(
        db, [it.model_dump() for it in payload.items]
    )
    bad = [(n, c[0]["message"]) for n, c in enumerate(conflicts, 1) if c]
    if bad:
        raise HTTPException(
            status_code=400,
            detail=f"{len(bad)} 行与系统排课存在教师时间冲突，无法导入："
                   f"第 {bad[0][0]} 行{bad[0][1]}；请调整周次/节次/教师或删除冲突行",
        )
    rows: list[TeacherWeekMark] = []
    for i, it in enumerate(payload.items, 1):
        try:
            data = normalize_payload(db, {
                "label": IMPORT_LABEL,
                "color": IMPORT_COLOR,
                "preset": IMPORT_PRESET,
                "day_of_week": it.day_of_week,
                "start_period": it.start_period,
                "end_period": it.end_period,
                "week_pattern": it.week_pattern,
                "remark": it.remark,
                "extra": {
                    "source": "import",
                    "course_name": it.course_name,
                    "course_code": it.course_code,
                    "section_no": it.section_no,
                    "location": it.location,
                    "source_file": it.source_file,
                },
            }, semester=it.semester, teacher_id=it.teacher_id)
        except MarkError as e:
            raise HTTPException(status_code=400, detail=f"第 {i} 行：{e}") from None
        rows.append(TeacherWeekMark(**data, created_by=user.username[:64]))
    db.add_all(rows)
    db.commit()
    return {"ok": True, "count": len(rows)}
