from __future__ import annotations

import io
import json
from datetime import date
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import distinct, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin, resolve_teacher
from app.config import settings
from app.database import get_db
from app.models import Course, Teacher, TeachingTask, User
from app.services.data_transfer import (
    build_import_template_xlsx,
    export_entity_xlsx,
    import_entity_xlsx,
)
from app.services.import_staging import stage_teaching_task_import
from app.services.module_schema import (
    module_schema,
    task_restriction_default,
    validate_entity_payload,
)
from app.services.record_serialize import preload_for_list, serialize
from app.services.records import (
    ENTITY_REGISTRY,
    PATH_TO_ENTITY,
    apply_payload,
    build_query,
    get_model,
    ref_options,
    sync_course_task_total_hours,
    sync_task_classes,
    sync_task_total_hours,
)
from app.services.scheduling import prepare_semester_payload
from app.services.teachers import (
    cleanup_account,
    ensure_accounts_for_tasks,
    sync_task_teachers,
)

router = APIRouter(tags=["排课业务"])

XLSX_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# 教师角色只能查看与自己相关的模块（只读，新增 / 编辑一律 403），值为用于筛选的字段名
# 任课关系维护在教学班上，因此课程对教师不可见
TEACHER_SCOPE: dict[str, str] = {
    "teaching_task": "teacher_id",
}

# 全校共享的配置类模块：教师查看校历需要读学期（周数 / 开学日期），无需按本人范围过滤
TEACHER_PUBLIC: set[str] = {"semester"}


class BulkDeleteIn(BaseModel):
    ids: list[int]


def _entity_or_404(path: str) -> str:
    entity = PATH_TO_ENTITY.get(path)
    if entity is None:
        raise HTTPException(status_code=404, detail=f"未知模块: {path}")
    return entity


def _teacher_of(db: Session, user: User) -> Teacher | None:
    if user.role != "teacher":
        return None
    return resolve_teacher(db, user)


def _parse_filters(raw: str | None) -> dict:
    try:
        return json.loads(raw) if raw else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def _scope_filters(db: Session, entity: str, user: User, raw: str | None) -> dict:
    """解析筛选条件；教师角色强制附加本人数据范围（无权限模块直接 403）。"""
    parsed = _parse_filters(raw)
    teacher = _teacher_of(db, user)
    if teacher is None:
        return parsed
    if entity in TEACHER_PUBLIC:
        return parsed
    if entity not in TEACHER_SCOPE:
        raise HTTPException(status_code=403, detail="无权查看该模块")
    return {**parsed, TEACHER_SCOPE[entity]: teacher.id}


def _ensure_section_unique(db: Session, entity: str, obj: Any) -> None:
    """新增 / 编辑保存前的唯一性预检（比数据库唯一索引报错更友好）。

    - 课程：课程号唯一（课序号已迁到教学任务）
    - 教学任务：同一学期同一课程下，已填写的课序号不能重复
    """
    if entity == "course":
        dup = db.execute(
            select(Course).where(Course.code == obj.code, Course.id != obj.id)
        ).scalars().first()
        if dup:
            raise HTTPException(
                status_code=400,
                detail=f"课程号「{obj.code}」已存在（{dup.name}），课程号不能重复",
            )
    elif entity == "teaching_task":
        section = (obj.section_no or "").strip()
        if not section or not obj.course_id:
            return
        dup = db.execute(
            select(TeachingTask).where(
                TeachingTask.semester == obj.semester,
                TeachingTask.course_id == obj.course_id,
                TeachingTask.section_no == section,
                TeachingTask.id != obj.id,
            )
        ).scalars().first()
        if dup:
            raise HTTPException(
                status_code=400,
                detail=f"该学期下同一课程已存在课序号「{section}」的教学任务，请更换课序号",
            )

@router.get("/{path}/field-values")
def field_values(
    path: str,
    field: str = Query(..., description="要取字典的字段名"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[str]:
    """返回某模块某字段的 distinct 值（排除空串和 None），供下拉选项动态加载。"""
    entity = _entity_or_404(path)
    model = get_model(entity)
    from sqlalchemy import inspect as sa_inspect
    mapper = sa_inspect(model)
    if field not in mapper.columns:
        return []
    col = getattr(model, field)
    rows = db.execute(
        select(distinct(col)).where(col.isnot(None)).where(col != "")
    ).scalars().all()
    return sorted([str(v) for v in rows if v is not None and str(v).strip()], key=str)


@router.get("/schemas/{entity}")
def entity_schema(
    entity: str,
    _: User = Depends(get_current_user),
):
    """模块的固定字段定义（表单 / 列表 / 校验都按它渲染）。"""
    if entity not in ENTITY_REGISTRY:
        raise HTTPException(status_code=404, detail=f"未知模块: {entity}")
    return {"entity": entity, "fields": module_schema(entity)}


@router.get("/{path}/options")
def options(
    path: str,
    keyword: str = "",
    limit: int = Query(200, le=500),
    filters: str | None = None,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """关联字段下拉选项（filters 为 JSON 对象，如 {"study_mode": "全日制"}）。"""
    entity = _entity_or_404(path)
    teacher = _teacher_of(db, current)
    if teacher is not None and entity == "teacher":
        return [{"value": teacher.id, "label": f"{teacher.teacher_no} - {teacher.name}"}]
    return ref_options(entity, db, keyword=keyword, limit=limit, filters=_parse_filters(filters))


@router.get("/{path}")
def list_records(
    path: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=500),
    keyword: str = "",
    sort_by: str = "",
    sort_order: str = "asc",
    filters: str | None = None,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    entity = _entity_or_404(path)
    parsed = _scope_filters(db, entity, current, filters)
    stmt = build_query(entity, db, keyword=keyword, filters=parsed,
                       sort_by=sort_by, sort_order=sort_order)
    # count 与排序无关，去掉 ORDER BY 免得数据库做无用功
    count_stmt = stmt.order_by(None)
    total = db.execute(select(func.count()).select_from(count_stmt.subquery())).scalar() or 0
    rows = db.execute(stmt.offset((page - 1) * page_size).limit(page_size)).scalars().all()
    # 列表页批量预取，避免逐条序列化时的 N+1 查询
    preload = preload_for_list(entity, db, rows)
    return {
        "items": [serialize(entity, r, db, preload) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "label": ENTITY_REGISTRY[entity]["label"],
    }


@router.post("/{path}")
def create_record(
    path: str,
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    entity = _entity_or_404(path)
    model = get_model(entity)
    if _teacher_of(db, current) is not None:
        raise HTTPException(status_code=403, detail="教师账号仅可查看本人教学任务，不能新增")
    if entity == "semester":
        # 学期标识由学年+季节生成，必须在校验前补齐，否则「学期编码」必填会拦下
        try:
            payload = prepare_semester_payload(db, payload)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    validate_entity_payload(entity, payload)
    # 教学班开课班级是 M2M，先从 payload 取出，避免误写进主表 extra
    open_classes = None
    if entity == "teaching_task":
        open_classes = payload.pop("open_classes", None)
        # 选课限制留空时按授课形式补默认文案（表单会带出，这里兜底 API 直接提交）
        if not str(payload.get("restriction") or "").strip():
            payload["restriction"] = task_restriction_default(payload.get("class_form"))
    obj = apply_payload(entity, model, payload)
    if entity == "teaching_task":
        sync_task_total_hours(db, obj)
    db.add(obj)
    _ensure_section_unique(db, entity, obj)
    if entity == "teaching_task":
        # 同步任课老师到关联表（供冲突检测 / 教师课表使用）
        db.flush()
        sync_task_classes(db, obj, open_classes)
        sync_task_teachers(db, obj, [obj.teacher_id, getattr(obj, "teacher2_id", None)])
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"保存失败，可能存在重复数据: {_short(e)}")
    db.refresh(obj)
    if entity == "teaching_task":
        # 任课老师在教学班上维护：排课时确定任课关系并开通教师登录账号
        if ensure_accounts_for_tasks(db, [obj]):
            db.commit()
            db.refresh(obj)
    return serialize(entity, obj, db)


@router.put("/{path}/{record_id}")
def update_record(
    path: str,
    record_id: int,
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    entity = _entity_or_404(path)
    model = get_model(entity)
    obj = db.get(model, record_id)
    if obj is None:
        raise HTTPException(status_code=404, detail="记录不存在")
    if _teacher_of(db, current) is not None:
        raise HTTPException(status_code=403, detail="教师账号仅可查看本人教学任务，不能编辑")
    if entity == "semester":
        try:
            payload = prepare_semester_payload(db, payload, obj)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    validate_entity_payload(entity, payload, partial=True)
    open_classes = None
    if entity == "teaching_task":
        open_classes = payload.pop("open_classes", None)
    apply_payload(entity, model, payload, obj=obj)
    if entity == "teaching_task":
        sync_task_total_hours(db, obj)
        if open_classes is not None:
            sync_task_classes(db, obj, open_classes)
        if "teacher_id" in payload or "teacher2_id" in payload:
            sync_task_teachers(db, obj, [obj.teacher_id, getattr(obj, "teacher2_id", None)])
    elif entity == "course" and "hours" in payload:
        sync_course_task_total_hours(db, obj)
    _ensure_section_unique(db, entity, obj)
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"保存失败: {_short(e)}")
    db.refresh(obj)
    if entity == "teaching_task":
        if ensure_accounts_for_tasks(db, [obj]):
            db.commit()
            db.refresh(obj)
    return serialize(entity, obj, db)

@router.delete("/{path}/{record_id}")
def delete_record(
    path: str,
    record_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    entity = _entity_or_404(path)
    obj = db.get(get_model(entity), record_id)
    if obj is None:
        raise HTTPException(status_code=404, detail="记录不存在")
    if entity == "teacher":
        # 用户即任课老师：删教师联动删其登录账号，避免留下孤儿登录入口
        cleanup_account(db, obj)
    db.delete(obj)
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"删除失败，可能存在关联数据: {_short(e)}")
    return {"ok": True}


@router.delete("/{path}")
def bulk_delete(
    path: str,
    payload: BulkDeleteIn,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    entity = _entity_or_404(path)
    model = get_model(entity)
    objs = db.query(model).filter(model.id.in_(payload.ids)).all()
    for o in objs:
        if entity == "teacher":
            # 同单条删除：教师登录账号一起清理
            cleanup_account(db, o)
        db.delete(o)
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"删除失败，可能存在关联数据: {_short(e)}")
    return {"ok": True, "deleted": len(objs)}


@router.get("/{path}/export")
def export_entity(
    path: str,
    keyword: str = "",
    sort_by: str = "",
    sort_order: str = "asc",
    filters: str | None = None,
    db: Session = Depends(get_db),
    current: User = Depends(get_current_user),
):
    """导出 Excel：表头取自固定字段定义，导出全部匹配记录。"""
    entity = _entity_or_404(path)
    parsed = _scope_filters(db, entity, current, filters)
    content = export_entity_xlsx(entity, db, keyword=keyword, filters=parsed,
                                 sort_by=sort_by, sort_order=sort_order)
    label = ENTITY_REGISTRY[entity]["label"]
    quoted = quote(f"{label}_{date.today().isoformat()}.xlsx")
    return StreamingResponse(
        io.BytesIO(content),
        media_type=XLSX_MEDIA,
        headers={
            "Content-Disposition": f"attachment; filename=export.xlsx; filename*=UTF-8''{quoted}"
        },
    )


@router.get("/{path}/import-template")
def import_template(
    path: str,
    class_form: str = Query("", description="教学任务：当前子菜单锁定的授课形式"),
    _: User = Depends(get_current_user),
):
    """下载导入模板：表头与页面字段一致，附填写说明与示例。"""
    entity = _entity_or_404(path)
    content = build_import_template_xlsx(entity, class_form=class_form)
    label = ENTITY_REGISTRY[entity]["label"]
    suffix = f"（{class_form}）" if class_form else ""
    quoted = quote(f"{label}{suffix}_导入模板_{date.today().isoformat()}.xlsx")
    return StreamingResponse(
        io.BytesIO(content),
        media_type=XLSX_MEDIA,
        headers={
            "Content-Disposition": f"attachment; filename=import-template.xlsx; filename*=UTF-8''{quoted}"
        },
    )


@router.post("/{path}/import")
async def import_entity(
    path: str,
    file: UploadFile = File(...),
    dry_run: bool = Query(False, description="只校验统计，不写库"),
    class_form: str = Query("", description="教学任务：当前子菜单锁定的授课形式"),
    db: Session = Depends(get_db),
    current: User = Depends(require_admin),
):
    """导入 Excel：表头与字段定义一致，逐行独立事务，失败行带行号与原因回显。

    教学任务不直接写正式表：解析结果先进中间表，由管理员在「导入与确认」核对后入库。
    """
    entity = _entity_or_404(path)
    if not file.filename or not file.filename.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(status_code=400, detail="请上传 .xlsx 格式的文件")
    content = await file.read()
    if len(content) > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail="文件过大")
    try:
        if entity == "teaching_task" and not dry_run:
            return stage_teaching_task_import(
                db, content, class_form=class_form,
                file_name=file.filename, uploader=current.username,
            )
        result = import_entity_xlsx(
            entity, db, content, dry_run=dry_run, class_form=class_form,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"导入失败：{e}")
    return result


def _short(e: Exception) -> str:
    return str(getattr(e, "orig", e))[:160]