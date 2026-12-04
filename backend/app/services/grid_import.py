"""课表网格识别导入的服务层。

学院下发的学期课表是给人看的网格表（一个格子里塞了课程、教师、【课序号】、
周次、教室，甚至好几门课），和教务导出的排课表、导入模板都不一样。
本模块调用 `grid_timetable` 把它识别成教学任务行，再交给「导入与确认」的
暂存管线（`import_staging.stage_payloads`），因此：

  · 识别阶段不写任何表，管理员先看到预览再决定；
  · 提交后仍然只是暂存批次，正式表要等「导入与确认」逐行确认；
  · 课程 / 教师按既有策略自动建档，开课班级一律不自动建，认不出来的
    区块直接在预览里要求管理员手工选择。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ClassRoom
from app.services import grid_timetable as gt
from app.services.import_staging import stage_payloads


def _s(v: Any) -> str:
    return "" if v is None else str(v).strip()


def _class_options(db: Session) -> list[dict[str, Any]]:
    rows = list(db.execute(select(ClassRoom).order_by(ClassRoom.name)).scalars().all())
    return [
        {
            "id": c.id,
            "name": c.name or "",
            "class_form": c.class_form or "",
            "grade": c.grade or "",
            "student_count": c.student_count or 0,
        }
        for c in rows
    ]


def _preview_rows(parsed: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for t in parsed.get("tasks", []):
        rows.append({
            "row_no": t["row_no"],
            "course": t["course_text"],
            "section_no": t["section_no"],
            "class_form": t["class_form"],
            "teachers": list(t["teachers"]) + list(t.get("extra_teachers") or []),
            "blocks": list(t["blocks"]),
            "open_classes": list(t.get("suggested_classes") or []),
            "session_count": len(t.get("sessions") or []),
            "remark": t.get("remark") or "",
            "notes": list(t.get("notes") or []),
            "flags": list(t.get("flags") or []),
        })
    return rows


def _block_view(parsed: dict[str, Any], mapping: dict[str, list[str]] | None = None,
                ) -> list[dict[str, Any]]:
    """区块视图：识别建议 + 管理员已选的开课班级。"""
    mapping = mapping or {}
    out = []
    for b in parsed.get("blocks", []):
        chosen = mapping.get(b["key"]) if b["key"] in mapping else (b.get("suggested") or [])
        out.append({
            "key": b["key"],
            "sheet": b.get("sheet", ""),
            "title": b.get("title", ""),
            "class_form": b.get("class_form", ""),
            "grade": b.get("grade", ""),
            "offering_count": b.get("offering_count", 0),
            "suggested": list(b.get("suggested") or []),
            "open_classes": list(chosen or []),
        })
    return out


def recognize(db: Session, content: bytes) -> dict[str, Any]:
    """只识别、不写库：返回区块 / 预览行 / 可选班级，供前端确认映射。"""
    parsed = gt.parse_grid_workbook(content, classes=_class_options(db))
    if not parsed.get("blocks"):
        raise ValueError(
            "没有识别到课表区块：请确认上传的是院系下发的网格课表（表里有"
            "「研究生课表—2026级…」这样的标题行和星期表头）"
        )
    flagged = [r for r in _preview_rows(parsed) if r["flags"]]
    return {
        "ok": True,
        "kind": "grid",
        "semester_detected": parsed.get("semester_detected", ""),
        "blocks": _block_view(parsed),
        "rows": _preview_rows(parsed),
        "task_count": len(parsed.get("tasks", [])),
        "session_count": len(parsed.get("sessions", [])),
        "flagged_count": len(flagged),
        "classes": _class_options(db),
        "message": (
            f"识别到 {len(parsed.get('blocks', []))} 个班级区块、"
            f"{len(parsed.get('tasks', []))} 条教学任务"
            + (f"，其中 {len(flagged)} 条需要人工补填" if flagged else "")
        ),
    }


def stage_grid_import(
    db: Session, content: bytes, *, mapping: dict[str, list[str]] | None = None,
    semester: str = "", file_name: str = "", uploader: str = "",
) -> dict[str, Any]:
    """识别课表网格并写入「导入与确认」中间表；正式表不动。

    `mapping` 为 {区块 key: [开课班级名]}，未给的区块用识别建议的班级。
    """
    parsed = gt.parse_grid_workbook(
        content, classes=_class_options(db), semester=semester,
    )
    if not parsed.get("blocks"):
        raise ValueError("没有识别到课表区块，请确认文件是院系网格课表")

    payloads = gt.build_payloads(parsed, mapping=mapping, semester=semester)
    # 没匹配到开课班级的行不提交：班级不允许自动建档，留到页面手工选或先在班级模块建好
    usable = [p for p in payloads if _s(p.get("open_classes"))]
    dropped = len(payloads) - len(usable)
    if not usable:
        raise ValueError(
            "所有区块都没有匹配到开课班级：请在预览里为每个区块选择班级，"
            "或先到「班级管理」建好对应班级"
        )
    res = stage_payloads(
        db, usable,
        file_name=file_name or "课表网格识别",
        uploader=uploader, message_prefix="课表识别",
    )
    if dropped:
        res["dropped_rows"] = dropped
        res["message"] += f"，{dropped} 行因未选开课班级未提交"
    res["unmapped_blocks"] = gt.unmapped_blocks(parsed, mapping=mapping)
    res["blocks"] = _block_view(parsed, mapping)
    return res
