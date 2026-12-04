"""教学任务导入的暂存与确认。

导入不再直接写正式表：`stage_teaching_task_import` 把 Excel 逐行解析、校验后写进
中间表（`task_import_batches` / `task_import_rows`），管理员在「导入与确认」页面
逐行勾选后 `commit_batch` 才真正生成教学任务。

自动创建课程 / 教师、开通教师账号等副作用全部推迟到确认入库时发生；
暂存阶段只回滚、不落库，页面上以「将自动创建」提示。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    ClassRoom,
    Course,
    Teacher,
    TaskImportBatch,
    TaskImportRow,
)
from app.models.import_batch import (
    BATCH_COMMITTED,
    BATCH_DISCARDED,
    BATCH_PENDING,
    ROW_COMMITTED,
    ROW_FAILED,
    ROW_PENDING,
    ROW_SKIPPED,
)
from app.services.data_transfer import (
    _s,
    ensure_teacher_accounts,
    parse_entity_xlsx,
    preview_task_row,
    write_task_row,
)


def _class_label(c: ClassRoom) -> str:
    return "-".join([p for p in (c.grade, c.study_mode, c.name) if p]) or (c.name or "")


def _row_labels(db: Session, payload: dict[str, Any], res: dict[str, Any],
                auto: dict[str, list[dict[str, str]]]) -> dict[str, Any]:
    """暂存行的展示快照：优先用解析到的记录名，让管理员看到最终会写入的内容。"""
    data = res["data"]
    open_class_ids = res["open_class_ids"]
    course = db.get(Course, data.get("course_id")) if data.get("course_id") else None
    teachers = [
        db.get(Teacher, tid) for tid in (data.get("teacher_id"), data.get("teacher2_id")) if tid
    ]
    classes = [
        db.get(ClassRoom, cid) for cid in (open_class_ids or [])
    ]
    auto_courses = auto.get("courses") or []
    auto_teachers = auto.get("teachers") or []
    remark = _s(data.get("remark")) or _s(payload.get("remark"))
    labels = {
        "semester": _s(data.get("semester")) or _s(payload.get("semester")),
        "class_form": _s(data.get("class_form")) or _s(payload.get("class_form")),
        "section_no": _s(data.get("section_no")),
        "course": (f"{course.code} {course.name}".strip() if course
                   else _s(payload.get("course_id"))),
        "teachers": "、".join(t.name for t in teachers if t) or _s(payload.get("teacher_id")),
        "open_classes": "、".join(_class_label(c) for c in classes if c)
        or _s(payload.get("open_classes")),
        "capacity": data.get("capacity") if data.get("capacity") not in (None, "")
        else _s(payload.get("capacity")),
        # 已按开课班级 / 授课形式补齐，暂存页展示的就是最终入库值
        "restriction": _s(data.get("restriction")) or _s(payload.get("restriction")),
        "remark": remark,
        "auto_courses": auto_courses,
        "auto_teachers": auto_teachers,
    }
    flags = list(payload.get("_grid_flags") or [])
    # 课表识别行：识别出的说明文本与最终写入的备注不一致时（教学班有手工备注被保留），
    # 把识别文本单独留一份给「导入与确认」核对。这属于告知，不算需要人工补填
    grid_remark = _s(payload.get("remark")) if _s(payload.get("_grid_source")) else ""
    if grid_remark and grid_remark != remark:
        labels["grid_remark"] = grid_remark
        labels["remark_note"] = "该教学班已有手工备注，入库时保留原备注，课表识别说明仅作核对"
    if res.get("remark_before"):
        labels["remark_before"] = res["remark_before"]
    if flags:
        labels["flags"] = flags
    if payload.get("_grid_blocks"):
        labels["grid_blocks"] = payload["_grid_blocks"]
    if payload.get("_grid_sessions"):
        labels["grid_sessions"] = payload["_grid_sessions"]
    return labels


def _row_dict(row: TaskImportRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "row_no": row.row_no,
        "raw": row.raw or {},
        "labels": row.labels or {},
        "action": row.action,
        "target_id": row.target_id,
        "status": row.status,
        "error": row.error or "",
        "committed_at": row.committed_at.isoformat(sep=" ", timespec="minutes")
        if row.committed_at else "",
    }


def _batch_dict(batch: TaskImportBatch, *, pending_rows: int = 0) -> dict[str, Any]:
    return {
        "id": batch.id,
        "entity": batch.entity or "teaching_task",
        "class_form": batch.class_form or "",
        "file_name": batch.file_name or "",
        "semester": batch.semester or "",
        "uploader": batch.uploader or "",
        "status": batch.status,
        "total_rows": batch.total_rows,
        "valid_rows": batch.valid_rows,
        "invalid_rows": batch.invalid_rows,
        "committed_rows": batch.committed_rows,
        "pending_rows": pending_rows,
        "message": batch.message or "",
        "created_at": batch.created_at.strftime("%Y-%m-%d %H:%M") if batch.created_at else "",
        "confirmed_at": batch.confirmed_at.strftime("%Y-%m-%d %H:%M") if batch.confirmed_at else "",
    }


def _failed_labels(payload: dict[str, Any], class_form: str,
                   auto: dict[str, list[dict[str, str]]]) -> dict[str, Any]:
    return {
        "semester": _s(payload.get("semester")),
        "class_form": _s(payload.get("class_form")) or class_form,
        "section_no": _s(payload.get("section_no")),
        "course": _s(payload.get("course_id")),
        "teachers": _s(payload.get("teacher_id")),
        "open_classes": _s(payload.get("open_classes")),
        "capacity": _s(payload.get("capacity")),
        "restriction": _s(payload.get("restriction")),
        "remark": _s(payload.get("remark")),
        "auto_courses": auto.get("courses") or [],
        "auto_teachers": auto.get("teachers") or [],
        "flags": list(payload.get("_grid_flags") or []),
    }


def stage_payloads(
    db: Session, payloads: list[dict[str, Any]], *, class_form: str = "",
    file_name: str = "", uploader: str = "", message_prefix: str = "",
) -> dict[str, Any]:
    """把一组教学任务载荷逐行校验后写入中间表；正式表一律不碰。

    Excel 导入和课表网格识别共用这一段：校验、快照、批次统计的口径完全一致，
    「导入与确认」页面拿到的行结构也就没有区别。
    """
    if not payloads:
        raise ValueError("没有可导入的数据行")

    staged: list[dict[str, Any]] = []
    semesters: list[str] = []
    for row_no, payload in enumerate(payloads, start=1):
        auto: dict[str, list[dict[str, str]]] = {"courses": [], "teachers": []}
        try:
            res = preview_task_row(db, payload, class_form, auto)
            labels = _row_labels(db, payload, res, auto)
            staged.append({
                "row_no": row_no, "payload": payload, "labels": labels,
                "action": res["action"], "target_id": res["target_id"],
                "status": ROW_PENDING, "error": "",
            })
            semesters.append(labels.get("semester", ""))
        except Exception as exc:  # noqa: BLE001 校验失败的行也要留档，便于修正后重传
            staged.append({
                "row_no": row_no, "payload": payload,
                "labels": _failed_labels(payload, class_form, auto),
                "action": "created", "target_id": None,
                "status": ROW_FAILED, "error": str(getattr(exc, "orig", exc))[:400],
            })
        finally:
            # 解析过程会 flush 自动创建的课程 / 教师，暂存一律回滚，确认入库时再建
            db.rollback()

    valid = [s for s in staged if s["status"] == ROW_PENDING]
    invalid = [s for s in staged if s["status"] == ROW_FAILED]
    batch = TaskImportBatch(
        entity="teaching_task",
        class_form=class_form or "",
        file_name=file_name[:255],
        semester=next((s for s in semesters if s), ""),
        uploader=uploader[:64],
        status=BATCH_PENDING if valid else BATCH_COMMITTED,
        total_rows=len(staged),
        valid_rows=len(valid),
        invalid_rows=len(invalid),
        committed_rows=0,
        message="" if valid else "全部行校验失败，没有可确认入库的数据",
        confirmed_at=None if valid else datetime.now(),
    )
    db.add(batch)
    db.flush()
    for s in staged:
        db.add(TaskImportRow(
            batch_id=batch.id, row_no=s["row_no"], raw=s["payload"], labels=s["labels"],
            action=s["action"], target_id=s["target_id"], status=s["status"], error=s["error"],
        ))
    db.commit()

    parts = [f"{message_prefix}解析 {len(staged)} 行"]
    if valid:
        parts.append(f"{len(valid)} 行待确认")
    if invalid:
        parts.append(f"{len(invalid)} 行校验失败")
    auto_courses = {c["code"] for s in staged for c in s["labels"].get("auto_courses") or []}
    auto_teachers = {t["teacher_no"] for s in staged for t in s["labels"].get("auto_teachers") or []}
    if auto_courses:
        parts.append(f"确认后将自动创建课程 {len(auto_courses)} 门")
    if auto_teachers:
        parts.append(f"确认后将自动创建教师 {len(auto_teachers)} 位")
    flagged = sum(1 for s in valid if (s["labels"].get("flags") or []))
    if flagged:
        parts.append(f"{flagged} 行需要人工补填")
    return {
        "ok": True,
        "staged": True,
        "batch_id": batch.id,
        "total_rows": len(staged),
        "valid_rows": len(valid),
        "invalid_rows": len(invalid),
        "flagged_rows": flagged,
        "errors": [{"row": s["row_no"], "message": s["error"]} for s in invalid][:200],
        "message": "，".join(parts) + "。请到「导入与确认」核对后入库",
    }


def stage_teaching_task_import(
    db: Session, content: bytes, class_form: str = "",
    file_name: str = "", uploader: str = "",
) -> dict[str, Any]:
    """解析 Excel 并写入中间表，不碰正式表。"""
    items, matched_labels = parse_entity_xlsx("teaching_task", content)
    if not items:
        raise ValueError("文件里没有可导入的数据行")
    res = stage_payloads(
        db, [item["payload"] for item in items],
        class_form=class_form, file_name=file_name, uploader=uploader,
    )
    res["fields"] = matched_labels
    return res


def _entity_cond(entity: str):
    """批次列表 / 徽标的模块过滤：教学任务页看非地点批次，地点页只看地点批次。

    历史批次 entity 可能为 NULL，一律归入教学任务侧。
    """
    if entity == "location_import":
        return TaskImportBatch.entity == "location_import"
    if entity == "teaching_task":
        return (
            TaskImportBatch.entity.is_(None)
            | (TaskImportBatch.entity != "location_import")
        )
    return None


def list_batches(db: Session, status: str = "", entity: str = "") -> dict[str, Any]:
    stmt = select(TaskImportBatch).order_by(TaskImportBatch.id.desc())
    if status:
        stmt = stmt.where(TaskImportBatch.status == status)
    cond = _entity_cond(entity)
    if cond is not None:
        stmt = stmt.where(cond)
    batches = list(db.execute(stmt).scalars().all())
    pending_ids = {b.id for b in batches if b.status == BATCH_PENDING}
    pending_counts: dict[int, int] = {}
    if pending_ids:
        rows = db.execute(
            select(TaskImportRow.batch_id, func.count(TaskImportRow.id))
            .where(TaskImportRow.batch_id.in_(pending_ids), TaskImportRow.status == ROW_PENDING)
            .group_by(TaskImportRow.batch_id)
        ).all()
        pending_counts = {bid: n for bid, n in rows}
    return {
        "items": [_batch_dict(b, pending_rows=pending_counts.get(b.id, 0)) for b in batches],
        "total": len(batches),
    }


def get_batch(db: Session, batch_id: int) -> dict[str, Any]:
    batch = db.get(TaskImportBatch, batch_id)
    if batch is None:
        raise ValueError("导入批次不存在")
    rows = list(db.execute(
        select(TaskImportRow).where(TaskImportRow.batch_id == batch.id)
        .order_by(TaskImportRow.row_no)
    ).scalars().all())
    return {
        "batch": _batch_dict(
            batch,
            pending_rows=sum(1 for r in rows if r.status == ROW_PENDING),
        ),
        "rows": [_row_dict(r) for r in rows],
    }


def pending_summary(db: Session) -> dict[str, int]:
    """菜单徽标用：待确认批次数与行数，教学任务与上课地点分开计数。"""
    pending = list(db.execute(
        select(TaskImportBatch.id, TaskImportBatch.entity)
        .where(TaskImportBatch.status == BATCH_PENDING)
    ).all()
    )
    loc_ids = {bid for bid, ent in pending if (ent or "") == "location_import"}
    task_ids = {bid for bid, _ in pending if bid not in loc_ids}

    def _rows(ids: set[int]) -> int:
        if not ids:
            return 0
        return int(db.execute(
            select(func.count(TaskImportRow.id)).where(
                TaskImportRow.batch_id.in_(ids), TaskImportRow.status == ROW_PENDING
            )
        ).scalar() or 0)

    return {
        "batches": len(task_ids), "rows": _rows(task_ids),
        "location_batches": len(loc_ids), "location_rows": _rows(loc_ids),
    }


def _refresh_batch(db: Session, batch: TaskImportBatch) -> None:
    """按行状态回写批次统计；没有待确认行时把批次标记为已入库。"""
    # SessionLocal 是 autoflush=False：先把本事务里还没落库的行状态变更刷下去，
    # 否则下面的 COUNT 看不到这些变更，会漏掉「排除/提交最后一行 → 批次结转」
    db.flush()
    counts = {
        status: int(db.execute(
            select(func.count(TaskImportRow.id)).where(
                TaskImportRow.batch_id == batch.id, TaskImportRow.status == status
            )
        ).scalar() or 0)
        for status in (ROW_PENDING, ROW_COMMITTED, ROW_SKIPPED, ROW_FAILED)
    }
    batch.committed_rows = counts[ROW_COMMITTED]
    batch.invalid_rows = counts[ROW_FAILED]
    if counts[ROW_PENDING] == 0 and batch.status == BATCH_PENDING:
        batch.status = BATCH_COMMITTED
        batch.confirmed_at = datetime.now()


def commit_batch(
    db: Session, batch_id: int, row_ids: list[int] | None = None,
) -> dict[str, Any]:
    """把批次里的待确认行写入正式表；`row_ids` 为空表示整批确认。"""
    batch = db.get(TaskImportBatch, batch_id)
    if batch is None:
        raise ValueError("导入批次不存在")
    if batch.status == BATCH_DISCARDED:
        raise ValueError("该批次已作废，不能入库")

    stmt = select(TaskImportRow).where(
        TaskImportRow.batch_id == batch.id, TaskImportRow.status == ROW_PENDING
    )
    if row_ids:
        stmt = stmt.where(TaskImportRow.id.in_(row_ids))
    targets = list(db.execute(stmt.order_by(TaskImportRow.row_no)).scalars().all())
    if not targets:
        raise ValueError("没有待确认的行")

    if (batch.entity or "") == "location_import":
        # 上课地点导入：只回写排课记录的地点字段，逻辑在 location_import 里闭环
        from app.services.location_import import commit_location_batch
        return commit_location_batch(db, batch, targets)

    teacher_ids: set[int] = set()
    stat = {"created": 0, "updated": 0, "failed": 0}
    errors: list[dict[str, Any]] = []
    for row in targets:
        auto: dict[str, list[dict[str, str]]] = {"courses": [], "teachers": []}
        try:
            res = write_task_row(db, row.raw or {}, batch.class_form or "", auto, teacher_ids)
            row.status = ROW_COMMITTED
            row.action = res["action"]
            row.target_id = res["task_id"]
            row.error = ""
            row.committed_at = datetime.now()
            labels = row.labels or {}
            labels.update(_row_labels(db, row.raw or {}, res, auto))
            row.labels = labels
            db.commit()
            stat[res["action"]] += 1
        except Exception as exc:  # noqa: BLE001 单行失败不影响其它行
            db.rollback()
            row.status = ROW_FAILED
            row.error = str(getattr(exc, "orig", exc))[:400]
            db.commit()
            stat["failed"] += 1
            errors.append({"row": row.row_no, "message": row.error})

    accounts = ensure_teacher_accounts(db, teacher_ids) if teacher_ids else []
    _refresh_batch(db, batch)
    batch.message = (
        f"确认入库：新增 {stat['created']}、覆盖更新 {stat['updated']}"
        + (f"、失败 {stat['failed']}" if stat["failed"] else "")
    )
    db.commit()

    parts = [f"入库完成：新增 {stat['created']}", f"覆盖更新 {stat['updated']}"]
    if stat["failed"]:
        parts.append(f"失败 {stat['failed']}")
    if accounts:
        parts.append(f"开通教师账号 {len(accounts)} 个（用户名/初始密码 = 工号）")
    return {
        "ok": True,
        "batch": _batch_dict(batch, pending_rows=_pending_count(db, batch.id)),
        "created": stat["created"],
        "updated": stat["updated"],
        "failed": stat["failed"],
        "accounts_created": len(accounts),
        "errors": errors[:200],
        "message": "，".join(parts),
    }


def _pending_count(db: Session, batch_id: int) -> int:
    return int(db.execute(
        select(func.count(TaskImportRow.id)).where(
            TaskImportRow.batch_id == batch_id, TaskImportRow.status == ROW_PENDING
        )
    ).scalar() or 0)


def skip_rows(db: Session, batch_id: int, row_ids: list[int]) -> dict[str, Any]:
    """把选中的待确认行标记为不入库（坏行排除，不改动正式表）。"""
    if not row_ids:
        raise ValueError("请先选择要排除的行")
    batch = db.get(TaskImportBatch, batch_id)
    if batch is None:
        raise ValueError("导入批次不存在")
    if batch.status == BATCH_DISCARDED:
        raise ValueError("该批次已作废")
    rows = list(db.execute(
        select(TaskImportRow).where(
            TaskImportRow.batch_id == batch_id,
            TaskImportRow.id.in_(row_ids),
            TaskImportRow.status == ROW_PENDING,
        )
    ).scalars().all())
    for row in rows:
        row.status = ROW_SKIPPED
        row.committed_at = datetime.now()
    _refresh_batch(db, batch)
    db.commit()
    return {
        "ok": True,
        "skipped": len(rows),
        "batch": _batch_dict(batch, pending_rows=_pending_count(db, batch_id)),
        "message": f"已排除 {len(rows)} 行，不入库",
    }


def _require_deletable(batch: TaskImportBatch) -> None:
    """删除只允许在中间表没有留下正式数据时发生。

    - 待确认：先作废再删，避免误删还在核对的行；
    - 已有行入库（committed_rows > 0）：批次是正式数据的来源留档，不允许删除；
    - 已作废，或整批一行都没入库（全部校验失败 / 全部排除）：只清中间表，允许删除。
    """
    if batch is None:
        raise ValueError("导入批次不存在")
    if batch.status == BATCH_PENDING:
        raise ValueError("批次仍待确认，请先作废再删除")
    if batch.committed_rows:
        raise ValueError("该批次已入库，不能删除中间数据")


def delete_batch_rows(db: Session, batch_id: int, row_ids: list[int]) -> dict[str, Any]:
    """删除已作废批次里选中的暂存行（只清中间表，正式表不受影响）。"""
    if not row_ids:
        raise ValueError("请先选择要删除的行")
    batch = db.get(TaskImportBatch, batch_id)
    _require_deletable(batch)
    rows = list(db.execute(
        select(TaskImportRow).where(
            TaskImportRow.batch_id == batch_id, TaskImportRow.id.in_(row_ids)
        )
    ).scalars().all())
    if not rows:
        raise ValueError("没有可删除的行")
    if any(r.status == ROW_COMMITTED for r in rows):
        raise ValueError("已入库的行不能删除")
    for row in rows:
        db.delete(row)
    db.flush()
    _recount_batch(db, batch)
    db.commit()
    return {
        "ok": True,
        "deleted": len(rows),
        "batch": _batch_dict(batch, pending_rows=_pending_count(db, batch_id)),
        "message": f"已删除 {len(rows)} 行中间数据",
    }


def delete_batch(db: Session, batch_id: int) -> dict[str, Any]:
    """删除已作废的批次及其全部暂存行（中间表，级联删除）。"""
    batch = db.get(TaskImportBatch, batch_id)
    _require_deletable(batch)
    if batch.committed_rows:
        raise ValueError("该批次有已入库的行，不能删除")
    name = batch.file_name or f"批次 #{batch.id}"
    db.delete(batch)
    db.commit()
    return {"ok": True, "message": f"已删除批次「{name}」及其中间数据"}


def _recount_batch(db: Session, batch: TaskImportBatch) -> None:
    """删除暂存行后重算批次统计；状态保持不变（作废的批次不会因为删行变成已入库）。"""
    counts = {
        status: int(db.execute(
            select(func.count(TaskImportRow.id)).where(
                TaskImportRow.batch_id == batch.id, TaskImportRow.status == status
            )
        ).scalar() or 0)
        for status in (ROW_PENDING, ROW_COMMITTED, ROW_FAILED)
    }
    batch.total_rows = sum(counts.values())
    batch.invalid_rows = counts[ROW_FAILED]
    batch.committed_rows = counts[ROW_COMMITTED]
    batch.valid_rows = batch.total_rows - batch.invalid_rows


def discard_batch(db: Session, batch_id: int) -> dict[str, Any]:
    """作废整个批次：待确认行全部标为不入库，正式表不受影响。"""
    batch = db.get(TaskImportBatch, batch_id)
    if batch is None:
        raise ValueError("导入批次不存在")
    if batch.committed_rows:
        # 只要已有行入库（哪怕批次状态还挂在 pending），批次就是正式数据的来源留档，
        # 作废会让它带着已入库数据消失在「已作废」里；剩余待确认行请用「排除所选」逐行排除
        raise ValueError("该批次已有数据入库，不能作废；剩余行请用「排除所选」处理")
    rows = list(db.execute(
        select(TaskImportRow).where(
            TaskImportRow.batch_id == batch_id, TaskImportRow.status == ROW_PENDING
        )
    ).scalars().all())
    for row in rows:
        row.status = ROW_SKIPPED
        row.committed_at = datetime.now()
    batch.status = BATCH_DISCARDED
    batch.confirmed_at = datetime.now()
    batch.message = batch.message or "批次已作废"
    db.commit()
    return {
        "ok": True,
        "batch": _batch_dict(batch, pending_rows=0),
        "message": "批次已作废，未写入任何数据",
    }
