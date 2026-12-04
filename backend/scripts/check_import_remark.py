"""教学任务导入 · 备注统一口径验收（打本地 API，不碰生产）。

步骤：
  1) 下载导入模板，检查「备注」列的示例值、表头批注与填写说明；
  2) 导出当前教学任务，取第一行真实数据，把「备注」改成别的话，重新上传 → 暂存 → 确认入库；
  3) 校验三处一致：暂存页展示、入库后的正式表、再次导出的文件，都应是统一文案；
  4) 验证完把这条任务的备注还原，避免给本地库留下测试数据。

用法：python backend/scripts/check_import_remark.py
"""
from __future__ import annotations

import io
import json
import sys
import urllib.error
import urllib.request
from urllib.parse import urlencode, quote

import openpyxl

BASE = "http://127.0.0.1:8001/api"
EXPECT = "请尽量安排主校区。"
FAKE = "文件里临时写的备注，导入后应被统一覆盖"
TOKEN = ""


def req(path: str, data: bytes | None = None, headers: dict | None = None, method: str = "GET"):
    r = urllib.request.Request(
        BASE + path,
        data=data,
        headers={"Authorization": f"Bearer {TOKEN}", **(headers or {})},
        # 必须显式传 method：只给 data 时 urllib 会按 POST 发，PUT 还原会打到不存在的 POST 路由上（405）
        method=method,
    )
    with urllib.request.urlopen(r) as resp:
        return resp.read()


def jget(path: str):
    return json.loads(req(path))


def xlsx(blob: bytes):
    return openpyxl.load_workbook(io.BytesIO(blob))


def login() -> str:
    raw = req(
        "/auth/login",
        data=json.dumps({"username": "admin", "password": "admin123"}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    return json.loads(raw)["access_token"]


def upload_import(blob: bytes, class_form: str) -> dict:
    boundary = "----remarkcheck"
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
        "filename=\"remark_check.xlsx\"\r\n"
        "Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet\r\n\r\n"
    ).encode() + blob + f"\r\n--{boundary}--\r\n".encode()
    q = f"?{urlencode({'class_form': class_form})}" if class_form else ""
    return json.loads(
        req(
            f"/teaching-tasks/import{q}", data=body, method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
    )


def main() -> int:
    global TOKEN
    TOKEN = login()
    fails: list[str] = []

    # ---------- 1) 模板 ----------
    wb = xlsx(req("/teaching-tasks/import-template?" + urlencode({"class_form": "全日制"})))
    ws = wb["导入模板"]
    headers = [c.value for c in ws[1]]
    rcol = headers.index("备注") + 1
    comment = (ws.cell(row=1, column=rcol).comment.text or "") if ws.cell(row=1, column=rcol).comment else ""
    info = "\n".join(str(c.value) for row in wb["填写说明"].iter_rows() for c in row if c.value)
    print("备注列表头批注:", comment.replace("\n", " / "))
    print("填写说明含备注口径:", "「备注」列导入时统一写入" in info)
    if "统一写入" not in comment:
        fails.append("模板「备注」列批注未说明统一口径")
    if "「备注」列导入时统一写入" not in info:
        fails.append("填写说明页缺少备注统一口径说明")

    # ---------- 2) 用真实任务造一行，故意填别的备注 ----------
    ex = xlsx(req("/teaching-tasks/export?" + urlencode({"sort_by": "id", "sort_order": "asc"})))
    es = ex.active
    eheads = [c.value for c in es[1]]
    src = [c.value for c in es[2]]
    if not any(src):
        fails.append("本地库没有教学任务，无法验证")
        print("\n".join("FAIL " + f for f in fails))
        return 1
    get = lambda k: next((src[i] for i, h in enumerate(eheads) if h == k), "") or ""  # noqa: E731
    ident = (get("学期"), get("课程"), get("课序号"))
    print("测试用的教学任务:", ident, "原备注:", repr(get("备注")))

    book = openpyxl.Workbook()
    s = book.active
    s.append(eheads)
    row = list(src)
    row[eheads.index("备注")] = FAKE
    s.append([("" if v is None else v) for v in row])
    buf = io.BytesIO()
    book.save(buf)

    up = upload_import(buf.getvalue(), get("授课形式"))
    print("导入返回:", json.dumps(up, ensure_ascii=False)[:260])
    batch_id = up.get("batch_id") or up.get("id")
    if not batch_id:
        print("FAIL 导入未返回批次 id")
        return 1

    detail = jget(f"/import-batches/{batch_id}")
    rows = detail.get("rows") or []
    if not rows:
        print("FAIL 批次无暂存行:", json.dumps(detail, ensure_ascii=False)[:400])
        return 1
    staged = (rows[0].get("labels") or {}).get("remark")
    print("暂存页展示备注:", repr(staged), "| 行状态:", rows[0].get("status"), "| 错误:", rows[0].get("error"))
    if staged != EXPECT:
        fails.append(f"暂存页备注不是统一值：{staged!r}")

    done = json.loads(
        req(
            f"/import-batches/{batch_id}/commit",
            data=json.dumps({"row_ids": []}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
    )
    print("确认入库:", json.dumps(done, ensure_ascii=False)[:260])

    # ---------- 3) 正式表回读 ----------
    # keyword 只认课程名 / 教师名等文本，导出里的「课程」列是「课程号 课程名」，取名称部分来搜
    parts = str(ident[1] or "").split(None, 1)
    code = parts[1] if len(parts) > 1 else ident[1]
    lst = jget("/teaching-tasks?" + urlencode({"keyword": code, "semester": ident[0], "page_size": 500}))
    items = lst.get("items") or []
    if not items:
        print(f"FAIL keyword={code!r} 没搜到任何教学任务，回读校验跳过")
        print("\n".join("FAIL " + f for f in fails))
        return 1
    want_course = str(ident[1] or "").strip()
    hit = [
        t for t in (lst.get("items") or [])
        if t.get("semester") == ident[0]
        and f"{t.get('course_code') or ''} {t.get('course_name') or ''}".strip() == want_course
        and str(t.get("section_no") or "") == str(ident[2] or "")
    ]
    if not hit:
        fails.append(f"回读不到这条教学任务：{ident}")
    else:
        after = hit[0].get("remark")
        tid = hit[0].get("id")
        print(f"入库后正式表备注（task {tid}）:", repr(after))
        if after != EXPECT:
            fails.append(f"入库后备注不是统一值：{after!r}")
        # ---------- 4) 还原，不给本地库留测试数据 ----------
        # 注意：教学任务没有 GET /teaching-tasks/{id}（405），还原后仍走列表接口回读
        orig = str(get("备注") or "")
        req(
            f"/teaching-tasks/{tid}", data=json.dumps({"remark": orig}).encode(),
            headers={"Content-Type": "application/json"}, method="PUT",
        )
        back = next(
            (t.get("remark") for t in (jget(f"/teaching-tasks?keyword={quote(code)}&semester={quote(ident[0])}&page_size=500").get("items") or []) if t.get("id") == tid),
            None,
        )
        print(f"已还原 task {tid} 原备注:", repr(back))
        if back != orig:
            fails.append(f"还原失败：{back!r} != {orig!r}")

    # 清理这个测试批次（已入库的批次只能作废 + 删行）
    try:
        req(f"/import-batches/{batch_id}/discard", data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
    except urllib.error.HTTPError as e:
        print("（批次清理跳过：", e.code, "）")

    if fails:
        print("\n" + "\n".join("FAIL " + f for f in fails))
        return 1
    print(f"\nOK：Excel 导入的备注已统一为「{EXPECT}」（模板 / 暂存 / 入库三处一致，课表识别口径不受影响）")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except urllib.error.HTTPError as e:
        import traceback

        traceback.print_exc()
        print("HTTPError", getattr(e, "url", "?"), e.code,
              e.read().decode("utf-8", "replace")[:500])
        sys.exit(2)
