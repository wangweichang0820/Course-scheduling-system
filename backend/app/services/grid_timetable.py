"""院系「课表网格」Excel 的识别解析（纯解析，不访问数据库）。

学院下发的研究生课表是给人看的网格表：一张工作表里可以叠多个班级区块，
每个区块有自己的标题行（如「2026-2027-1研究生课表—2026级工程管理（非全周末一班）」）
和表头行（节次 | 时间 | 星期一…星期日），单元格里塞满课程、教师、【课序号】、
周次、教室、线上/线下说明，一个格子还常用「--------」分隔多门课。
集中班课表则按周分块（第一周 / 第五周…），星期几和线上/线下写在列头。

本模块把这种网格识别成两层结果：

  blocks   —— 班级区块（标题、班型、建议匹配的开课班级）
  sessions —— 排课明细（星期 / 节次 / 周次 / 教室 / 线上线下），供后续排课录入
  tasks    —— 合并后的教学任务行（课程 + 课序号 + 班型 + 教师 去重，合开班级相加）

识别不了的地方一律不猜死：拿不到教师 / 课序号时写进 flags，由「导入与确认」
页面交给管理员补填或排除。
"""

from __future__ import annotations

import io
import re
from typing import Any

from openpyxl import load_workbook

# ---------------------------------------------------------------------------
# 关键词与正则
# ---------------------------------------------------------------------------

CN_NUM = {"零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6,
          "七": 7, "八": 8, "九": 9, "十": 10, "十一": 11, "十二": 12,
          "十三": 13, "十四": 14, "十五": 15, "十六": 16, "十七": 17,
          "十八": 18, "十九": 19, "二十": 20}

PERIOD_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7}

# 单元格内的课程分隔线（一整行只有短横线）
DIVIDER_RE = re.compile(r"^[-—_=~\s]*[-—]{3,}[-—_=~\s]*$")
# 课序号标记：【81】
SECTION_RE = re.compile(r"【\s*([0-9A-Za-z]{1,4})\s*】")
# 节次行首列：第一节 / 第一节 |  第二节
PERIOD_CELL_RE = re.compile(r"第\s*([一二三四五六七])\s*节")
# 周标题行首列：第五周
WEEK_TITLE_RE = re.compile(r"^第\s*([0-9]{1,2}|[一二三四五六七八九十]{1,3})\s*周$")
# 星期列头：星期六（线上）
DAY_HEADER_RE = re.compile(r"^星期([一二三四五六日天])\s*(?:[（(]([^）)]*)[)）])?")
# 课程号（教务代码）：M503435B / C328020B / A228002B
CODE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._-]{4,}$")
# 周次串：1-2、5-7周 / 9-16周 / 第5周 /（1-16 周）
WEEK_TEXT_RE = re.compile(
    r"^[（(]?\s*第?\s*[0-9]{1,2}(?:\s*[-–~～]\s*[0-9]{1,2})?"
    r"(?:\s*[、,，/]\s*[0-9]{1,2}(?:\s*[-–~～]\s*[0-9]{1,2})?)*\s*周\s*[)）]?$"
)
# 纯教室代号：SD103 / SY205 / DQ2103 / Z305
ROOM_CODE_RE = re.compile(r"^[A-Za-z]{1,3}[0-9]{2,4}$")
# 中文教学楼名：第十七号教学楼205 / 第八教学楼8203 / 机械楼Z109 / 九教-东102 / YF东703
ROOM_CN_RE = re.compile(r"^(?:第[0-9一二三四五六七八九十]+号?(?:教学)?楼|[A-Za-z]*[一二]?教)[\s\-—]*[A-Za-z]?[0-9]{2,5}$")
ONLINE_RE = re.compile(r"^(?:腾讯会议|钉钉|zoom|ClassIn|线上|直播)(?:[：:]*[0-9\-–—\s,，、]*)?$", re.I)
ONLINE_ADDR_RE = re.compile(r"^[：:]?\s*[0-9][0-9\-,，、\s]{4,}$")

# 括号说明里出现这些词，认定是备注而不是课程名的一部分
NOTE_KEYS = ("合开", "合上", "系统分配", "必修", "选修", "自备", "仅第", "只第",
             "待定", "笔记本电脑", "面向", "其他学院", "英文授课")
# 人群 / 受众说明（不能只看单个字，「高级运筹学」「初级汉语」都是课程名）
AUDIENCE_RE = re.compile(
    r"(?:^\d{2}\s*级|\d\s*级|经管|MBA|MOC|研究生|本科|方向|学硕|留学生|班)")
# 人名里不会出现的字
NAME_STOP = set("节次室楼院区号线上下必修选教号堂腾讯会议数据管")

FORM_WEEKEND = "非全日制周末班"
FORM_INTENSIVE = "非全日制集中班"
FORM_FULL = "全日制"

# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def _s(v: Any) -> str:
    return "" if v is None else str(v).strip()


def _cn_to_int(text: str) -> int | None:
    if text.isdigit():
        return int(text)
    return CN_NUM.get(text)


def _norm(text: str) -> str:
    """去掉全角/半角括号与空格差异，便于匹配系统里的课程名。"""
    return (text.replace("（", "(").replace("）", ")")
            .replace(" ", "").replace("　", ""))


def expand_weeks(text: str) -> list[int]:
    """「1-2、5-7周」「9-16周」「1、4-10周」-> 周次数字列表。"""
    body = re.sub(r"[（()）]|第|周|\s", "", _s(text))
    if not body:
        return []
    weeks: list[int] = []
    for chunk in re.split(r"[、,，/;；]", body):
        if not chunk:
            continue
        m = re.fullmatch(r"([0-9]{1,2})(?:[-–~～]([0-9]{1,2}))?", chunk)
        if not m:
            continue
        start = int(m.group(1))
        end = int(m.group(2) or start)
        if end < start:
            start, end = end, start
        weeks.extend(range(start, end + 1))
    return sorted(set(w for w in weeks if 0 < w <= 30))


def is_room(text: str) -> bool:
    t = _s(text)
    if not t or ONLINE_RE.match(t):
        return False
    if ROOM_CODE_RE.match(t) or ROOM_CN_RE.match(t):
        return True
    # 「第九教学楼东102」「第十七号教学楼205」这类带汉字 + 多位数字的写法
    digits = re.findall(r"[0-9]+", t)
    if digits and sum(len(d) for d in digits) >= 2 and re.search(r"[楼室区教学东]", t):
        return True
    if re.search(r"[A-Za-z]+东[0-9]{2,4}$", t) or re.search(r"^DQ[0-9]{3,4}$", t):
        return True
    return False


def is_names(text: str) -> bool:
    """是否纯粹由人名组成（「王小娟、沈文欣」「常丹 宫大庆 薛刚」）。"""
    t = _s(text).strip("，,。;；")
    if not t:
        return False
    # 「课程-教师」的连字符写法不是纯人名
    if re.search(r"[-—]", t):
        return False
    parts = [p for p in re.split(r"[、,，/＋+]|\s+", t) if p]
    if not parts:
        return False
    for p in parts:
        if len(p) < 2 or len(p) > 4:
            return False
        if not re.fullmatch(r"[一-龥IⅠ·]+", p):
            return False
        if any(ch in NAME_STOP for ch in p):
            return False
    return True


def is_note(text: str) -> bool:
    t = _s(text)
    if not t:
        return False
    if t.startswith(("（", "(")) and t.endswith(("）", ")")):
        return True
    if any(k in t for k in NOTE_KEYS):
        return True
    if AUDIENCE_RE.search(t):
        return True
    # 纯英文/拉丁行（英文课程名）当备注
    if re.fullmatch(r"[A-Za-z0-9Ⅰ()\.\s\-]+", t) and re.search(r"[A-Za-z]{3,}", t):
        return True
    return False


def split_course_teachers(text: str) -> tuple[str, list[str]]:
    """「工程伦理-郭婧娟+刘菁」-> 课程名 + 教师名列表；没有教师时只回课程名。"""
    t = _s(text)
    if not t:
        return "", []
    parts = [p.strip() for p in re.split(r"[-+、/]| +", t) if p.strip()]
    if not parts:
        return t, []
    course = parts[0]
    teachers: list[str] = []
    for p in parts[1:]:
        if is_names(p):
            teachers.extend(x for x in re.split(r"[、,，/＋+]|\s+", p) if x)
    return course, teachers


# ---------------------------------------------------------------------------
# 单元格解析
# ---------------------------------------------------------------------------


class _Offering:
    """一个网格里识别出的一门课（一次开课）。"""

    __slots__ = ("course", "code", "teachers", "section", "section_from_default",
                 "weeks_text", "weeks", "room", "online", "notes", "alt", "source")

    def __init__(self) -> None:
        self.course = ""
        self.code = ""
        self.teachers: list[str] = []
        self.section = ""
        self.section_from_default = False
        self.weeks_text = ""
        self.weeks: list[int] = []
        self.room = ""
        self.online = ""
        self.notes: list[str] = []
        self.alt: list[str] = []
        self.source = ""

    # --- 状态判断 -------------------------------------------------------
    @property
    def has_schedule_info(self) -> bool:
        return bool(self.weeks_text or self.room or self.online or self.teachers)

    def add_teachers(self, names: list[str]) -> None:
        for n in names:
            if n and n not in self.teachers:
                self.teachers.append(n)

    def as_dict(self) -> dict[str, Any]:
        notes = list(self.notes)
        if self.alt:
            notes.append("英文名：" + " ".join(self.alt))
        return {
            "course": self.course, "course_code": self.code,
            "course_text": f"{self.code} {self.course}".strip() if self.code else self.course,
            "teachers": list(self.teachers), "section_no": self.section,
            "section_default": self.section_from_default,
            "weeks": list(self.weeks), "weeks_text": self.weeks_text,
            "room": self.room, "online": self.online, "notes": notes,
            "source": self.source,
        }


def _split_top(text: str) -> list[str]:
    """按空格切词，但括号内的空格不切（「（物流和工业合开 ）」「（1-16 周）」）。"""
    out: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in text:
        if ch in "（(":
            depth += 1
        elif ch in "）)":
            depth = max(0, depth - 1)
        if ch.isspace() and depth == 0:
            if buf:
                out.append("".join(buf))
                buf = []
            continue
        buf.append(ch)
    if buf:
        out.append("".join(buf))
    return out


def _atomize(line: str) -> list[str]:
    """把一行拆成最小片段：分词 + 把【NN】、周次、教室从粘连文本里切出来。"""
    line = re.sub(r"(\d)\s+周", r"\1周", _s(line))
    # 「26 级经管」这类年级说明不要在括号外被拆散
    line = re.sub(r"(\d)\s+(?=级)", r"\1", line)
    raw: list[str] = []
    for atom in _split_top(line):
        pos = 0
        for m in SECTION_RE.finditer(atom):
            head = atom[pos:m.start()].strip()
            if head:
                raw.append(head)
            raw.append(m.group(0))
            pos = m.end()
        tail = atom[pos:].strip()
        if tail:
            raw.append(tail)
    result: list[str] = []
    for tok in raw:
        if not tok:
            continue
        if SECTION_RE.fullmatch(tok):
            result.append(tok)
            continue
        # 「孙婵玥（必修）」：人名与说明分开，人名留在教师位，说明进备注
        m = re.fullmatch(r"([一-龥]{2,4})(（[^（）]*）)", tok)
        if m and any(k in m.group(2) for k in NOTE_KEYS):
            result.extend([m.group(1), m.group(2)])
            continue
        # 整个括号包住的片段（「（第8周仅第六节）」「（1-16 周）」）保持完整，
        # 否则里面的「8周」会被当成周次、把说明切碎
        if re.fullmatch(r"[（(].*[)）]", tok):
            result.append(tok)
            continue
        # 「8-15周SY306」这类周次与教室粘连
        for piece in re.sub(r"(\d+\s*周)(?=[A-Za-z\u4e00-\u9fa5])", r"\1 ", tok).split():
            result.append(piece)
    return result


def _token_kind(tok: str) -> str:
    if SECTION_RE.fullmatch(tok):
        return "section"
    if WEEK_TEXT_RE.match(tok):
        return "weeks"
    if ONLINE_RE.match(tok):
        return "online"
    if is_room(tok):
        return "room"
    if CODE_RE.match(tok) and re.search(r"[0-9]{3}", tok):
        return "code"
    if is_note(tok):
        return "note"
    if is_names(tok):
        return "names"
    return "text"


def _looks_like_course(tok: str) -> bool:
    """行首片段像不像课程名（用来判断是不是新的一门课）。"""
    t = _s(tok)
    if not t:
        return False
    if len(re.findall(r"[一-龥]", t)) >= 3:
        return True
    # 英文课名（留学生课表）
    return len(re.findall(r"[A-Za-z]{4,}", t)) >= 2


def parse_cell(text: str) -> list[_Offering]:
    """识别一个单元格，返回其中所有开课。"""
    offerings: list[_Offering] = []
    cur: _Offering | None = None
    group: list[_Offering] = []
    group_weeks: list[str] = []

    def close_group() -> None:
        nonlocal cur, group, group_weeks
        weeks_text = "、".join(group_weeks)
        if weeks_text:
            # 「1-2、5-10周」这类整行只有周次的说明，作用于分隔线内的这一段所有课
            for off in group:
                if not off.weeks_text:
                    off.weeks_text = weeks_text
                    off.weeks = expand_weeks(weeks_text)
        cur, group, group_weeks = None, [], []

    for raw_group in re.split(r"\n(?=\s*[-—]{3,})", _s(text)):
        close_group()
        for line in raw_group.splitlines():
            line = line.strip()
            if not line or DIVIDER_RE.match(line):
                cur = None
                continue
            tokens = _atomize(line)
            if not tokens:
                continue
            kinds = [_token_kind(t) for t in tokens]
            if all(k == "weeks" for k in kinds):
                # 整行只有周次：属于这一段（分隔线内）的所有课，交给 close_group 回填
                group_weeks.extend(tokens)
                continue
            if _starts_offering(tokens, kinds, cur):
                cur = _Offering()
                group.append(cur)
                offerings.append(cur)
            if cur is None:
                continue  # 课程之前的零散行：周次已由 group_weeks 兜住
            _consume(cur, tokens, kinds)
        close_group()
    return [o for o in offerings if o.course]


def _starts_offering(tokens: list[str], kinds: list[str], cur: _Offering | None) -> bool:
    """判断这一行是开一门新课，还是上一门课的续行（教师/周次/教室/说明）。"""
    if "section" in kinds:
        if cur is None:
            return True
        if not cur.course:
            # 「课程号行 + 课程-教师【NN】行」属于同一门课
            return False
        # 「高级运筹学（1）【09】…」同一格里连着两门带课序号的课
        return cur.has_schedule_info
    if kinds[0] == "code":
        return cur is None or bool(cur.course)
    first = kinds[0]
    if first in ("weeks", "room", "online", "names", "note"):
        return False
    if cur is None:
        return True
    if not cur.course:
        return False
    return cur.has_schedule_info and _looks_like_course(tokens[0])


def _is_latin_alias(tok: str) -> bool:
    """纯拉丁片段（英文课程名 / 罗马数字），如「Elementary」「ChineseⅠ」「I」。"""
    t = _s(tok)
    return bool(t) and bool(re.fullmatch(r"[A-Za-zⅠⅡⅢⅣⅤ\s.&'-]+", t)) and not re.search(r"[0-9]", t)


def _consume(cur: _Offering, tokens: list[str], kinds: list[str]) -> None:
    for tok, kind in zip(tokens, kinds):
        if kind == "section":
            m = SECTION_RE.search(tok)
            cur.section = (m.group(1) if m else "").strip()
        elif kind == "weeks":
            cur.weeks_text = f"{cur.weeks_text}、{tok}" if cur.weeks_text else tok
            cur.weeks = expand_weeks(cur.weeks_text)
        elif kind == "online":
            cur.online = _s(tok)
        elif kind == "room":
            cur.room = cur.room or _s(tok)
        elif kind == "code":
            cur.code = _s(tok)
        elif kind == "note":
            if _is_latin_alias(tok) and cur.course and re.search(r"[一-龥]", cur.course):
                if tok not in cur.alt:
                    cur.alt.append(tok)
                continue
            note = _clean_note(tok)
            if note and note not in cur.notes:
                cur.notes.append(note)
        elif kind == "names":
            if cur.course:
                cur.add_teachers(_names_of(tok))
            else:
                cur.course = _s(tok)
        else:
            if re.fullmatch(r"[0-9]+", tok):
                continue
            if _is_latin_alias(tok) and cur.course and re.search(r"[一-龥]", cur.course):
                if tok not in cur.alt:
                    cur.alt.append(tok)
                continue
            if not cur.course:
                course, teachers = split_course_teachers(tok)
                cur.course = course
                cur.add_teachers(teachers)
            elif re.match(r"^[-+、/,，]", tok):
                # 「安全心理学 -陈明利」：连字符开头说明这一段只有教师
                cur.add_teachers(_teachers_from(tok))
            elif not cur.teachers and not cur.has_schedule_info:
                names = _teachers_from(tok)
                if names:
                    cur.add_teachers(names)
                else:
                    cur.notes.append(_clean_note(tok))
            elif cur.has_schedule_info and _looks_like_course(tok):
                cur.notes.append(_s(tok))
            else:
                cur.notes.append(_clean_note(tok))


def _teachers_from(tok: str) -> list[str]:
    """从片段里挑出像人名的部分（「-陈明利」「周建勤、杨旭峰」）。"""
    t = re.sub(r"^[-+、/,，\s]+", "", _s(tok))
    out: list[str] = []
    for p in re.split(r"[-+、/,，]|\s+", t):
        if not p:
            continue
        if not re.fullmatch(r"[一-龥IⅠ·]{2,4}", p):
            return []
        if any(ch in NAME_STOP for ch in p):
            return []
        out.append(p)
    return out


def _names_of(tok: str) -> list[str]:
    return [p for p in re.split(r"[、,，/＋+]|\s+", _s(tok)) if p]


def _clean_note(text: str) -> str:
    t = _s(text).strip("（）() ")
    if t.startswith("腾讯会议"):
        return t
    return t


# ---------------------------------------------------------------------------
# 工作表 -> 区块
# ---------------------------------------------------------------------------


def _class_form(title: str, sheet: str = "") -> str:
    text = f"{title} {sheet}"
    if "集中" in text:
        return FORM_INTENSIVE
    if "周末" in text or "非全周末" in text:
        return FORM_WEEKEND
    return FORM_FULL


def _grade_of(title: str) -> str:
    m = re.search(r"(20\d{2})级", title)
    return f"{m.group(1)}级" if m else ""


def _semester_of(title: str) -> str:
    """「2026-2027-1」-> 「2026-2027 秋季」；-2 -> 春季。"""
    m = re.search(r"(20\d{2})\s*-\s*20\d{2}\s*-\s*([12])", title)
    if not m:
        return ""
    y1, term = m.group(1), m.group(2)
    return f"{y1}-{int(y1) + 1} {'秋季' if term == '1' else '春季'}"


def _class_digits(title: str) -> list[int]:
    out: list[int] = []
    for m in re.finditer(r"([0-9]{1,2}|[一二三四五六七八九十]{1,3})班", title):
        n = _cn_to_int(m.group(1))
        if n:
            out.append(n)
    for m in re.finditer(r"班\s*([0-9]{1,2})", title):
        n = _cn_to_int(m.group(1))
        if n:
            out.append(n)
    return sorted(set(out))


def _major_core(name: str) -> str:
    """班级名 -> 专业主干，用于和课表标题互相包含比对。"""
    core = re.sub(r"[（(].*?[)）]", "", _s(name))
    core = re.sub(r"(全日制|非全日制|非全|周末|集中|班|[0-9]+|[一二三四五六七八九十]+)", "", core)
    return _norm(core).replace("与", "")


def match_classes(title: str, sheet: str, classes: list[dict[str, Any]]) -> list[str]:
    """按课表标题 / 工作表名在班级列表里找最贴合的开课班级（可能为空）。"""
    if not classes:
        return []
    form = _class_form(title, sheet)
    text = _norm(f"{title} {sheet}").replace("与", "")
    foreign = "英文" in text or "留学生" in text
    digits = _class_digits(f"{title} {sheet}")
    pool = [c for c in classes if (c.get("class_form") or "") == form]
    scored: list[tuple[int, str]] = []
    for c in pool:
        name = _s(c.get("name"))
        if not name:
            continue
        score = 0
        core = _major_core(name)
        if core and core in text:
            score += 6 + len(core)
        else:
            score -= 6
        if foreign:
            score += 5 if ("留学生" in name or "英文" in name) else -8
        elif "留学生" in name or "英文" in name:
            score -= 5
        tail = re.findall(r"([0-9]{1,2})", name)
        if tail:
            if digits and int(tail[-1]) in digits:
                score += 8
            elif digits:
                score -= 8
        elif digits:
            score -= 2
        scored.append((score, name))
    if not scored:
        return []
    scored.sort(key=lambda x: (-x[0], x[1]))
    best = scored[0][0]
    if best < 6:
        return []
    return [n for s, n in scored if s == best]


def _header_map(cells: list[str]) -> dict[int, tuple[str, str]]:
    """表头行 / 周标题行 -> {列号: (星期, 线上线下)}。"""
    out: dict[int, tuple[str, str]] = {}
    for i, text in enumerate(cells):
        t = _s(text)
        if not t:
            continue
        m = DAY_HEADER_RE.match(t)
        if m:
            day = m.group(1)
            out[i] = (f"星期{'日' if day in ('日', '天') else day}", _s(m.group(2)))
    return out


def _row_periods(a_cell: str) -> list[int]:
    return [PERIOD_NUM[m.group(1)] for m in PERIOD_CELL_RE.finditer(_s(a_cell))]


def parse_grid_workbook(content: bytes, classes: list[dict[str, Any]] | None = None,
                       semester: str = "") -> dict[str, Any]:
    """识别课表网格 Excel，返回区块 / 排课明细 / 教学任务行。"""
    wb = load_workbook(io.BytesIO(content), data_only=True)
    blocks: list[dict[str, Any]] = []
    detected_sem = ""
    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows = [[_s(c.value) for c in row] for row in ws.iter_rows()]
            block: dict[str, Any] | None = None
            header: dict[int, tuple[str, str]] = {}
            week_label = ""
            for ridx, cells in enumerate(rows, start=1):
                if not cells or not any(cells):
                    continue
                a = _s(cells[0])
                if "课表" in a and "级" in a:
                    detected_sem = detected_sem or _semester_of(a)
                    block = {
                        "key": f"{sheet_name}#R{ridx}",
                        "sheet": sheet_name,
                        "row": ridx,
                        "title": a,
                        "class_form": _class_form(a, sheet_name),
                        "grade": _grade_of(a),
                        "suggested": match_classes(a, sheet_name, classes or []),
                        "offerings": [],
                    }
                    blocks.append(block)
                    header = _header_map(cells)
                    week_label = ""
                    continue
                if block is None:
                    continue
                is_week = WEEK_TITLE_RE.match(a)
                row_header = _header_map(cells)
                if a == "节次" or is_week or (row_header and not PERIOD_CELL_RE.search(a)):
                    if row_header:
                        header = row_header
                    if is_week:
                        week_label = a
                    continue
                periods = _row_periods(a)
                if not periods or not header:
                    continue
                for col, (day, col_mode) in header.items():
                    if col >= len(cells):
                        continue
                    text = _s(cells[col])
                    if not text or "课表" in text:
                        continue
                    for off in parse_cell(text):
                        off.source = f"{sheet_name}!{ws.cell(ridx, col + 1).coordinate}"
                        block["offerings"].append({
                            **off.as_dict(),
                            "day": day,
                            "periods": periods,
                            "week_label": week_label,
                            "column_mode": col_mode,
                        })
    finally:
        wb.close()

    # 单元格没写课序号时，用本区块最常见的课序号兜底（如公共课「自然辩证法」）
    for b in blocks:
        counter: dict[str, int] = {}
        for o in b["offerings"]:
            if o["section_no"]:
                counter[o["section_no"]] = counter.get(o["section_no"], 0) + 1
        fallback = min(counter, key=lambda k: (-counter[k], k)) if counter else ""
        for o in b["offerings"]:
            if not o["section_no"] and fallback:
                o["section_no"] = fallback
                o["section_default"] = True

    result = {
        "semester_detected": detected_sem,
        "semester": semester or detected_sem,
        "blocks": [
            {k: v for k, v in b.items() if k != "offerings"} | {"offering_count": len(b["offerings"])}
            for b in blocks
        ],
        "sessions": [],
    }
    result["tasks"] = build_tasks(blocks, result["blocks"], result["semester"])
    for b, meta in zip(blocks, result["blocks"]):
        for o in b["offerings"]:
            result["sessions"].append(_session_text(o, meta))
    return result


def _periods_text(periods: list[int]) -> str:
    if len(periods) == 1:
        return f"第{periods[0]}节"
    if periods[-1] - periods[0] == len(periods) - 1:
        return f"第{periods[0]}-{periods[-1]}节"
    return "第" + "、".join(str(p) for p in periods) + "节"


def _weeks_text(off: dict[str, Any]) -> str:
    if off["weeks_text"]:
        return off["weeks_text"]
    if off["week_label"]:
        return off["week_label"]
    return "周次未标注"


def _session_text(off: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    mode = ""
    if off["online"] or "线上" in _s(off["column_mode"]):
        mode = "线上"
    elif "线下" in _s(off["column_mode"]):
        mode = "线下"
    room = off["room"] or (off["online"] if off["online"] else "")
    parts = [off["day"], _periods_text(off["periods"]), _weeks_text(off)]
    if room:
        parts.append(room)
    if mode:
        parts.append(f"（{mode}）")
    return {
        "block": meta["key"],
        "block_title": meta["title"],
        "class_form": meta["class_form"],
        "text": " ".join(parts),
        "course": off["course_text"],
        "section_no": off["section_no"],
        "teachers": off["teachers"],
        "raw": off["source"],
    }


# ---------------------------------------------------------------------------
# 教学任务行合并
# ---------------------------------------------------------------------------


def build_tasks(blocks: list[dict[str, Any]], metas: list[dict[str, Any]],
                semester: str) -> list[dict[str, Any]]:
    """同一次开课在多个星期 / 多个合开区块重复出现 -> 合并成一行教学任务。

    合并键沿用「课程 + 课序号 + 班型 + 任课教师」，因为课序号是教学任务的重复匹配键，
    同键的后一行会覆盖前一行，必须先并成一行、开课班级用「、」拼接。
    """
    merged: dict[tuple, dict[str, Any]] = {}
    order: list[tuple] = []
    meta_by_key = {m["key"]: m for m in metas}
    for block in blocks:
        for off in block["offerings"]:
            teachers = list(off["teachers"])
            key = (
                _norm(off["course_text"]), off["section_no"], block["class_form"],
                teachers[0] if teachers else "", teachers[1] if len(teachers) > 1 else "",
            )
            row = merged.get(key)
            if row is None:
                row = merged[key] = {
                    "semester": semester,
                    "course_text": off["course_text"],
                    "course": off["course"],
                    "course_code": off["course_code"],
                    "section_no": off["section_no"],
                    "section_default": off["section_default"],
                    "class_form": block["class_form"],
                    "teachers": [],
                    "extra_teachers": [],
                    "blocks": [],
                    "sessions": [],
                    "notes": [],
                    "sources": [],
                }
                order.append(key)
            for t in teachers:
                if t in row["teachers"] or t in row["extra_teachers"]:
                    continue
                if len(row["teachers"]) < 2:
                    row["teachers"].append(t)
                else:
                    row["extra_teachers"].append(t)
            if block["key"] not in row["blocks"]:
                row["blocks"].append(block["key"])
            meta = meta_by_key.get(block["key"], {})
            sess = _session_text(off, meta if meta else {
                "key": block["key"], "title": "", "class_form": block["class_form"]})
            if sess["text"] not in row["sessions"]:
                row["sessions"].append(sess["text"])
            for n in off["notes"]:
                if n and n not in row["notes"]:
                    row["notes"].append(n)
            if off["source"] and off["source"] not in row["sources"]:
                row["sources"].append(off["source"])

    tasks: list[dict[str, Any]] = []
    for key in order:
        row = merged[key]
        flags: list[str] = []
        if not row["teachers"]:
            flags.append("未识别到任课教师，请在「导入与确认」补填或排除该行")
        if not row["section_no"]:
            flags.append("课表未标注课序号，需人工补填后才能入库")
        elif row["section_default"]:
            flags.append("课表该格未标课序号，已按本区块常用课序号补齐，请核对")
        if row["extra_teachers"]:
            flags.append("任课教师超过两位：" + "、".join(row["extra_teachers"]))
        suggested = []
        for bk in row["blocks"]:
            for name in (meta_by_key.get(bk, {}) or {}).get("suggested") or []:
                if name not in suggested:
                    suggested.append(name)
        remark = "；".join(row["sessions"][:12])
        if len(row["sessions"]) > 12:
            remark += f"等{len(row['sessions'])}次课"
        tasks.append({
            "row_no": len(tasks) + 1,
            "semester": row["semester"],
            "course_text": row["course_text"],
            "section_no": row["section_no"],
            "class_form": row["class_form"],
            "teachers": row["teachers"],
            "extra_teachers": row["extra_teachers"],
            "blocks": row["blocks"],
            "suggested_classes": suggested,
            "sessions": row["sessions"],
            "notes": [n for n in row["notes"] if n],
            "flags": flags,
            "remark": remark,
            "sources": row["sources"],
        })
    return tasks


def build_payloads(parsed: dict[str, Any], mapping: dict[str, list[str]] | None = None,
                   semester: str = "") -> list[dict[str, Any]]:
    """把识别结果转成教学任务导入行的 payload（字段名与导入模板一致）。

    `mapping` 为 {区块 key: [开课班级名]}；未给时用识别建议的班级。
    """
    mapping = mapping or {}
    sem = semester or parsed.get("semester") or ""
    suggested_by_block: dict[str, list[str]] = {
        b["key"]: list(b.get("suggested") or []) for b in parsed.get("blocks", [])
    }
    payloads: list[dict[str, Any]] = []
    for task in parsed.get("tasks", []):
        classes: list[str] = []
        for bk in task["blocks"]:
            for name in mapping.get(bk) or suggested_by_block.get(bk) or []:
                if name not in classes:
                    classes.append(name)
        remark_parts = []
        if task["remark"]:
            remark_parts.append("【课表识别】" + task["remark"])
        if task["notes"]:
            remark_parts.append("课表说明：" + "、".join(task["notes"]))
        if task["extra_teachers"]:
            remark_parts.append("第三任课教师：" + "、".join(task["extra_teachers"]))
        # 识别提示（缺教师、课序号补齐等）走 labels.flags，由「导入与确认」单独展示，
        # 不塞进备注，避免提示文本永久留在教学任务上
        payload = {
            "semester": sem,
            "course_id": task["course_text"],
            "open_classes": "、".join(classes),
            "section_no": task["section_no"],
            "teacher_id": task["teachers"][0] if task["teachers"] else "",
            "teacher2_id": task["teachers"][1] if len(task["teachers"]) > 1 else "",
            "class_form": task["class_form"],
            "remark": "；".join(remark_parts),
            "_grid_source": "课表网格识别",
            "_grid_sessions": task["sessions"],
            "_grid_blocks": task["blocks"],
            "_grid_flags": task["flags"],
        }
        payloads.append(payload)
    return payloads


def unmapped_blocks(parsed: dict[str, Any], mapping: dict[str, list[str]] | None = None) -> list[dict[str, Any]]:
    """没有匹配到开课班级的区块，用于提示管理员先选班级或在班级模块建档。"""
    mapping = mapping or {}
    out = []
    for b in parsed.get("blocks", []):
        chosen = mapping.get(b["key"]) or b.get("suggested") or []
        if not chosen:
            out.append({"key": b["key"], "title": b["title"], "class_form": b["class_form"]})
    return out
