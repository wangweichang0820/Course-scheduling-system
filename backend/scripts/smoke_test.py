"""接口冒烟测试：登录 -> 排课基础模块 CRUD -> 排课单 -> 课表 -> 手动排课。

用法（后端已启动时）：
    python scripts/smoke_test.py
"""
from __future__ import annotations

import sys

import requests

BASE = "http://127.0.0.1:8001"
API = f"{BASE}/api"
TIMEOUT = 10

# 通用 CRUD 的模块路径（与后端 records.ENTITY_REGISTRY 一致）
MODULE_PATHS = ["semesters", "classrooms", "teachers", "courses", "venues", "teaching-tasks", "holidays"]

session = requests.Session()


def ok(msg: str) -> None:
    print(f"  [OK] {msg}")


def fail(msg: str) -> None:
    print(f"  [FAIL] {msg}")
    sys.exit(1)


def get(path: str, **params):
    return session.get(f"{API}/{path}", params=params, timeout=TIMEOUT)


def expect(response, msg: str):
    if response.status_code != 200:
        fail(f"{msg}: {response.status_code} {response.text[:200]}")
    return response.json()


def login() -> None:
    print("1) 健康检查")
    ok(session.get(f"{BASE}/health", timeout=TIMEOUT).json())

    print("2) 登录")
    r = session.post(f"{API}/auth/login", json={"username": "admin", "password": "admin123"}, timeout=TIMEOUT)
    if r.status_code != 200:
        fail(f"登录失败: {r.status_code} {r.text[:200]}")
    session.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    ok("admin 登录成功")


def check_modules() -> None:
    print("3) 各模块列表")
    for path in MODULE_PATHS:
        data = expect(get(path, page=1, page_size=3), f"{path} 列表")
        ok(f"{path}: total={data['total']}")

    print("4) 模块字段定义")
    data = expect(get("schemas/teaching_task"), "教学任务字段定义")
    ok(f"教学任务字段数={len(data['fields'])}")


def check_calendar() -> None:
    print("5) 校历")
    terms = expect(get("scheduling/semesters"), "学期列表").get("items") or []
    term = next((t for t in terms if t), "")
    ok(f"学期列表={terms} 当前={term}")

    ts = expect(get("scheduling/timeslots"), "节次配置")
    ok(f"节次 {len(ts['timeslots'])} 节，{len(ts['days'])} 天")

    cal = expect(get("scheduling/calendar", semester=term), "学期校历")
    ok(f"校历月份={len(cal['months'])} 周视图={len(cal['calendar'])}")


def check_sheets(term: str) -> dict:
    print("6) 排课单")
    data = expect(get("scheduling/sheets", semester=term), "排课单列表")
    ok(f"排课单 total={len(data['items'])}")
    return data["items"][0] if data["items"] else {}


def check_schedule(term: str, sheet: dict) -> None:
    sheet_id = sheet.get("id")
    print("7) 排课概览与课表")
    tasks = expect(get("scheduling/tasks", semester=term), "教学任务")
    if not tasks["items"]:
        fail("教学任务为空，请先导入或新增教学班")
    ok(f"教学任务 total={tasks['total']}；示例={tasks['items'][0].get('course_name')}")

    ov = expect(get("scheduling/overview", semester=term, sheet_id=sheet_id or None), "排课概览")
    ok(f"概览 任务{ov['task_total']}(已排完{ov['task_done']}) 安排{ov['slot_total']} "
       f"冲突{ov['conflict_count']} 教室利用率{ov['venue_usage']}%")

    tt = expect(
        get("scheduling/timetable", semester=term, view="class",
            ref_id=sheet.get("class_id"), sheet_id=sheet_id or None),
        "课表",
    )
    ok(f"课表共 {len(tt['items'])} 节")


def check_slot(term: str, sheet: dict) -> None:
    print("8) 手动排课")
    tasks = expect(get("scheduling/tasks", semester=term), "教学任务")["items"]

    t0 = tasks[0]
    r = session.post(
        f"{API}/scheduling/slots",
        json={
            "task_id": t0["id"], "semester": term, "sheet_id": sheet.get("id"),
            "class_id": sheet.get("class_id"),
            "day_of_week": 6, "start_period": 1, "end_period": 2, "venue_id": None, "force": True,
        },
        timeout=TIMEOUT,
    )
    if r.status_code not in (200, 409):
        fail(f"手动排课失败: {r.status_code} {r.text[:200]}")
    if r.status_code == 200:
        slot_id = r.json()["item"]["id"]
        ok(f"手动新增排课 id={slot_id}")
        expect(session.delete(f"{API}/scheduling/slots/{slot_id}", timeout=TIMEOUT), "删除排课")
        ok("删除该排课")
    else:
        ok(f"手动排课被冲突拦截（符合预期）: {r.json()['detail'][:60]}")


def main() -> None:
    login()
    check_modules()
    check_calendar()
    terms = expect(get("scheduling/semesters"), "学期列表").get("items") or []
    term = next((t for t in terms if t), "")
    if not term:
        fail("没有可用学期，无法继续排课相关校验")
    sheet = check_sheets(term)
    check_schedule(term, sheet)
    check_slot(term, sheet)
    print("\n全部冒烟测试通过")


if __name__ == "__main__":
    main()
