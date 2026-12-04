# -*- coding: utf-8 -*-
"""用系统真实的导入解析 + dry_run 校验生成的教学任务导入表（不写库）。"""
import io
import json
import os
import sys

sys.path.insert(0, os.path.abspath("."))

from app.database import SessionLocal  # noqa: E402
from app.services.data_transfer import (  # noqa: E402
    import_entity_xlsx,
    parse_entity_xlsx,
    preview_task_row,
)  # noqa: E402

PATH = r"D:\project\Course scheduling system\output\教学任务导入_2026-2027春季.xlsx"
out = []

with open(PATH, "rb") as f:
    content = f.read()

items, matched = parse_entity_xlsx("teaching_task", content)
out.append(f"识别表头: {matched}")
out.append(f"数据行数: {len(items)}")

db = SessionLocal()
try:
    res = import_entity_xlsx("teaching_task", db, content, dry_run=True)
    out.append(json.dumps({k: v for k, v in res.items() if k != "accounts"}, ensure_ascii=False, indent=2))
    for e in (res.get("errors") or []):
        out.append(f"ROW ERR {e}")
    # 抽样看自动补齐的课程容量 / 选课限制（表里没有这两列，导入时按开课班级生成）
    out.append("—— 自动补齐抽样 ——")
    shown = 0
    for item in items:
        if shown >= 6:
            break
        try:
            r = preview_task_row(db, item["payload"], "")
        except Exception as exc:  # noqa: BLE001 失败行另见上面的 ROW ERR
            continue
        db.rollback()  # 解析会 flush 自动创建的课程/教师，抽样一律回滚
        d = r["data"]
        out.append(
            f"ROW {item['row_no']} {d.get('semester')} {d.get('class_form')} "
            f"课序号={d.get('section_no')} 容量={d.get('capacity')} 限制={d.get('restriction')!r}"
        )
        shown += 1
finally:
    db.rollback()
    db.close()

with open(r"D:\temp\verify_import.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(out))
print("written")
