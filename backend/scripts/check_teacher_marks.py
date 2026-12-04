"""教师课表 + 周次标注验收（打本地 API，不碰生产）。

覆盖三件事：
  1) 教师课表聚合接口：按老师分组、字段齐全、可按 teacher_ids 精确过滤；
  2) 标注增删改查 + 入参校验 + 可见性（管理员全量 / 教师仅本人 / 教师不能改）；
  3) 全程不动排课：前后对比排课记录数与冲突体检条目数必须一致。

用法：python -X utf8 backend/scripts/check_teacher_marks.py [教师工号]
教师账号默认取课表里第一位有课的老师，密码 = 工号（未开通时用「任课老师」页重置密码）。
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from urllib.parse import urlencode

BASE = "http://127.0.0.1:8001/api"
TOKEN = ""
SEMESTER = ""
fails: list[str] = []


def req(path: str, data=None, headers: dict | None = None, method: str = "GET"):
    body = None
    if data is not None:
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        headers = {"Content-Type": "application/json", **(headers or {})}
    r = urllib.request.Request(
        BASE + path,
        data=body,
        headers={"Authorization": f"Bearer {TOKEN}", **(headers or {})},
        # 必须显式传 method：只给 data 时 urllib 按 POST 发，PUT 会打到不存在的 POST 路由（405）
        method=method,
    )
    with urllib.request.urlopen(r) as resp:
        raw = resp.read()
    return json.loads(raw) if raw else {}


def login(username: str, password: str) -> str:
    return req("/auth/login", {"username": username, "password": password}, method="POST")["access_token"]


def qsem(extra: dict | None = None) -> str:
    # 学期名里有空格、班型是中文，一律交给 urlencode 做百分号编码，别手拼
    return urlencode({"semester": SEMESTER, **(extra or {})})


def expect(cond: bool, msg: str) -> None:
    if not cond:
        fails.append(msg)


def post_expect_400(payload: dict, why: str) -> None:
    """非法入参必须被 400 挡下来。"""
    try:
        req("/scheduling/teacher-marks", payload, method="POST")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "ignore")
        if e.code != 400:
            fails.append(f"{why}：期望 400，实际 {e.code} {detail[:80]}")
        else:
            print(f"  拒绝 OK · {why} → {json.loads(detail).get('detail')}")
        return
    fails.append(f"{why}：竟然入库成功")


def main() -> int:
    global TOKEN, SEMESTER
    TOKEN = login("admin", "admin123")

    # ---------- 0) 基线 ----------
    sem_items = req("/scheduling/semesters")["items"]
    SEMESTER = sem_items[0] if sem_items else ""
    if not SEMESTER:
        print("FAIL 本地库没有学期")
        return 1
    slots_before = req("/scheduling/overview?" + qsem()).get("slot_total", 0)
    conflicts_before = len(req("/scheduling/conflicts?" + qsem()).get("items") or [])
    marks_before = len(req("/scheduling/teacher-marks?" + qsem())["items"])
    print(f"学期={SEMESTER} · 排课记录 {slots_before} · 体检条目 {conflicts_before} · 已有标注 {marks_before}")
    if slots_before == 0:
        print("FAIL 该学期没有排课，无法验收")
        return 1

    # ---------- 1) 教师课表聚合 ----------
    tt = req("/scheduling/teacher-timetables?" + qsem())
    teachers = tt.get("teachers") or []
    print(f"教师课表：{len(teachers)} 位老师 · 节次 {len(tt.get('timeslots') or [])} 行 · 总周数 {tt.get('total_weeks')}")
    expect(bool(teachers), "教师课表没有返回任何老师")
    expect(bool(tt.get("timeslots")), "教师课表缺少 timeslots（前端画网格要用）")
    expect(bool(tt.get("days")), "教师课表缺少 days")
    sample = max(teachers, key=lambda t: t["session_count"])
    print(f"样例：{sample['teacher_name']}（{sample['teacher_no']}）{sample['session_count']} 节 / "
          f"{sample['class_count']} 个班级 → {[c['class_label'] for c in sample['classes']]}")
    first = (sample["items"] or [{}])[0]
    for key in ("day_of_week", "start_period", "end_period", "week_pattern", "course_name", "semester"):
        expect(key in first, f"教师课表条目缺少字段 {key}")
    expect(bool(first.get("week_pattern")), "教师课表条目没有 week_pattern，逐周视图无法展开")

    # teacher_ids 过滤：含一位本学期没课的老师，也要返回空卡片
    idle = next((t for t in teachers if t["session_count"] == 0), None)
    picked = [sample["teacher_id"]] + ([idle["teacher_id"]] if idle else [])
    one = req("/scheduling/teacher-timetables?" + qsem(
        {"teacher_ids": ",".join(str(x) for x in picked)}))
    expect(len(one.get("teachers") or []) == len(picked),
           f"按 teacher_ids 过滤应返回 {len(picked)} 位，实际 {len(one.get('teachers') or [])}")
    print(f"指定 {len(picked)} 位老师 → 返回 {len(one.get('teachers') or [])} 位"
          f"（其中 0 节课 {sum(1 for t in one['teachers'] if t['session_count'] == 0)} 位）")

    # 按班型筛选要有结果或有空态，不能报错
    for form in ("全日制", "非全日制周末班", "非全日制集中班"):
        got = req("/scheduling/teacher-timetables?" + qsem({"class_form": form}))
        print(f"班型「{form}」→ {len(got.get('teachers') or [])} 位老师")

    # ---------- 2) 预设标签 ----------
    presets = req("/scheduling/teacher-marks/presets")["items"]
    print("预设标签：", [f"{p['label']}{p['color']}" for p in presets])
    expect(bool([p for p in presets if p["label"] == "本科课程"]), "预设标签里没有「本科课程」")

    # ---------- 3) 标注校验 ----------
    tid = sample["teacher_id"]
    base = {"semester": SEMESTER, "teacher_id": tid, "label": "本科课程", "preset": "undergrad_course",
            "day_of_week": 3, "start_period": 1, "end_period": 2, "week_pattern": "1100000000000000"}
    print("非法入参：")
    post_expect_400({**base, "label": ""}, "空标签")
    post_expect_400({**base, "week_pattern": ""}, "空周次")
    post_expect_400({**base, "week_pattern": "0000"}, "全 0 周次")
    post_expect_400({**base, "week_pattern": "1-3周"}, "非位图周次")
    post_expect_400({**base, "day_of_week": 8}, "星期越界")
    post_expect_400({**base, "start_period": 99, "end_period": 99}, "节次越界")
    post_expect_400({**base, "teacher_id": 999999}, "教师不存在")
    post_expect_400({**{k: v for k, v in base.items() if k != "semester"}, "semester": ""}, "空学期")
    expect(len(req("/scheduling/teacher-marks?" + qsem())["items"]) == marks_before,
           "非法入参把标注写进库了")

    # ---------- 4) 标注 CRUD ----------
    item = req("/scheduling/teacher-marks", base, method="POST")["item"]
    mark_id = item["id"]
    print(f"新增标注 id={mark_id} 颜色={item['color']} 位置=周{item['day_of_week']} "
          f"第{item['start_period']}-{item['end_period']}节")
    expect(item["color"] == "#7c3aed", f"预设标签没有回退到预设色，实际 {item['color']}")
    listed = req("/scheduling/teacher-marks?" + qsem())["items"]
    marked = next((m for m in listed if m["id"] == mark_id), None)
    expect(marked is not None, "新增的标注没有出现在列表里")
    expect(marked and marked["teacher_name"] == sample["teacher_name"], "标注列表缺少教师姓名")

    # 教师可见性筛选 + 自定义配色
    upd = req("/scheduling/teacher-marks/%d" % mark_id, {
        **base, "label": "本科课程设计", "color": "#db2777", "preset": "", "remark": "第 5-8 周占用"
    }, method="PUT")["item"]
    expect(upd["color"] == "#db2777", f"自定义配色没生效，实际 {upd['color']}")
    expect(upd["label"] == "本科课程设计", "修改标签失败")
    print(f"修改 OK：{upd['label']} {upd['color']} 备注={upd['remark']}")

    # 按教师筛选
    only = req("/scheduling/teacher-marks?" + qsem({"teacher_id": tid}))["items"]
    expect(any(m["id"] == mark_id for m in only), "按 teacher_id 筛选漏掉了本人的标注")

    # ---------- 5) 教师账号视角 ----------
    t_no = sample["teacher_no"]
    if len(sys.argv) > 1:
        t_no = sys.argv[1]
    try:
        t_token = login(t_no, t_no)
    except urllib.error.HTTPError as e:
        print(f"WARN 教师 {t_no} 登录失败（{e.code}），跳过可见性验收：请先在「任课老师」页开通账号")
        t_token = ""
    if t_token:
        admin_token, t_token_ = TOKEN, t_token
        try:
            TOKEN = t_token_
            mine = req("/scheduling/teacher-marks?" + qsem())["items"]
            foreign = [m for m in mine if m["teacher_id"] != tid]
            print(f"教师 {t_no} 可见标注 {len(mine)} 条，其中他人 {len(foreign)} 条")
            expect(not foreign, "教师看到了别人的标注")
            expect(any(m["id"] == mark_id for m in mine), "教师看不到本人刚被标注的那条")
            try:
                req("/scheduling/teacher-timetables?" + qsem())
                fails.append("教师可以访问管理员专用的教师课表接口")
            except urllib.error.HTTPError as e:
                expect(e.code == 403, f"教师访问教师课表期望 403，实际 {e.code}")
                print("教师访问 /teacher-timetables → 403 OK")
            try:
                req("/scheduling/teacher-marks/%d" % mark_id, base, method="PUT")
                fails.append("教师改动了标注")
            except urllib.error.HTTPError as e:
                expect(e.code == 403, f"教师改标注期望 403，实际 {e.code}")
                print("教师改标注 → 403 OK")
        finally:
            TOKEN = admin_token

    # ---------- 6) 删除 + 排课未受影响 ----------
    req("/scheduling/teacher-marks/%d" % mark_id, method="DELETE")
    expect(mark_id not in {m["id"] for m in req("/scheduling/teacher-marks?" + qsem())["items"]},
           "删除后标注仍在列表里")
    slots_after = req("/scheduling/overview?" + qsem()).get("slot_total", 0)
    conflicts_after = len(req("/scheduling/conflicts?" + qsem()).get("items") or [])
    print(f"复查：排课记录 {slots_before} → {slots_after} · 体检条目 {conflicts_before} → {conflicts_after}")
    expect(slots_after == slots_before, "标注功能改动了排课记录")
    expect(conflicts_after == conflicts_before, "标注功能影响了冲突体检")

    if fails:
        print("\n".join(["FAIL"] + [f"  - {f}" for f in fails]))
        return 1
    print("\nOK：教师课表聚合 + 周次标注（可见性/校验/不影响排课）验收通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
