"""学期标识与学期记录维护。

标识统一为「学年 + 季节」形式（如 `2026-2027 秋季`）。
注意：学年部分（`2026-2027`）字典序确实等于时间序，但同一学年内的季节部分字典序
是「秋季 > 春季 > 夏季」，而实际开课顺序是 秋季 → 春季 → 夏季，所以标识字典序
并不是学期时间序。列表排序统一走 `_time_key`（学年 + 学年内序号），
`semesters()` 固定按「学期时间逆序」返回，最新学期在前。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Semester, TeachingTask

from .constants import DEFAULT_TOTAL_WEEKS

# 学期季节选项及其序号：仅春季 / 秋季 / 夏季三季
SEASON_OPTIONS = ["秋季", "春季", "夏季"]
SEASON_TERM_NO: dict[str, int] = {"秋季": 1, "春季": 2, "夏季": 3}

# 教务导出编码里的学期序号 → 季节：1=秋季 2=春季 3=夏季
_TERM_NO_SEASON = {1: "秋季", 2: "春季", 3: "夏季"}
_CODE_SEASON = {"秋": "秋季", "春": "春季", "夏": "夏季", "夏季": "夏季"}

# 引用学期标识的表：学期标识变更时需要同步，避免数据脱节
SEMESTER_REF_MODELS = (
    "Course",
    "TeachingTask", "ScheduleSlot",
)

# 一个学年内季节的推进顺序
_NEXT_SEASON = {"秋季": "春季", "春季": "夏季", "夏季": None}


def build_semester_code(academic_year: str, term_name: str) -> str:
    """拼接学期标识「学年 + 季节」，如 `2026-2027 秋季`。"""
    year = (academic_year or "").strip()
    season = (term_name or "").strip()
    if not year:
        return season
    return f"{year} {season}" if season else year


def normalize_semester_code(raw: str) -> str:
    """把教务导出的学期编码归一为「学年 季节」标识。

    `2025-2026-1`、`2025-2026-1-2`（附加段各校含义不同）都归一为 `2025-2026 秋季`；
    已经是新格式或无法解析时原样返回。
    """
    text = (raw or "").strip()
    if not text or " " in text:
        return text
    parts = text.split("-")
    if len(parts) < 3:
        return text
    year = "-".join(parts[:2])
    try:
        season = _TERM_NO_SEASON.get(int(parts[2]))
    except ValueError:
        season = None
    if season is None:
        # 形如 `2025-2026-秋` 的写法
        for key, name in _CODE_SEASON.items():
            if parts[2].startswith(key):
                season = name
                break
    return build_semester_code(year, season) if season else text


def parse_semester_code(code: str) -> dict[str, Any]:
    """解析学期标识：无论是 `2025-2026-1-2` 还是 `2025-2026 秋季`，都拆成学年与季节。"""
    normalized = normalize_semester_code(code)
    parts = normalized.split("-")
    academic_year = "-".join(parts[:2]) if len(parts) >= 2 else normalized
    season = ""
    term_no = 1
    if " " in normalized:
        academic_year, season = normalized.split(" ", 1)
    elif len(parts) >= 3:
        try:
            term_no = int(parts[2])
        except ValueError:
            term_no = 1
        season = _TERM_NO_SEASON.get(term_no, "")
    return {
        "code": normalized,
        "academic_year": academic_year,
        "term_no": SEASON_TERM_NO.get(season, term_no),
        "term_name": season or "秋季",
    }


def _time_key(code: str) -> tuple[str, int, str]:
    """学期标识 → 时间序排序键（值越大越晚）：先比学年，再比学年内序号（秋 1 < 春 2 < 夏 3）。

    最后一位放标识本身，保证同一学年同一序号的脏数据也有稳定顺序。
    """
    info = parse_semester_code(code)
    return (str(info["academic_year"] or ""), int(info["term_no"] or 0), str(info["code"] or code))


def sort_semesters(codes: Any) -> list[str]:
    """按学期时间逆序排序（最新学期在前），供列表与下拉统一使用。"""
    return sorted({c for c in codes if c}, key=_time_key, reverse=True)


def semester_sort_key(code: str) -> tuple[str, int, str]:
    """学期标识 → 时间序排序键（对外公开的别名，实现见 `_time_key`）。

    业务列表按学期排序时用这个，不要直接对标识做字典序比较：
    同一学年内字典序是「秋季 > 春季」，与实际开课顺序相反。
    """
    return _time_key(code or "")


def semesters(db: Session) -> list[str]:
    """学期列表：优先取学期表，兼容教学任务里已有的学期字符串。

    固定按学期时间逆序返回，第一项就是「最新学期」。
    """
    rows = db.execute(select(Semester.code)).scalars().all()
    out = [r for r in rows if r]
    if out:
        return sort_semesters(out)
    rows = db.execute(select(TeachingTask.semester).distinct()).scalars().all()
    return sort_semesters(rows)


def current_semester(db: Session) -> str:
    """当前学期标识（标记 is_current 的那个；多个标记时取时间最新的一个）。"""
    rows = db.execute(
        select(Semester.code).where(Semester.is_current == 1)
    ).scalars().all()
    marked = sort_semesters(rows)
    if marked:
        return marked[0]
    terms = semesters(db)
    return terms[0] if terms else ""


def _advance(cur: str) -> str:
    """按学年规则推下一个学期标识：秋季 → 同学年春季 → 同学年夏季 → 下一学年秋季。"""
    parts = cur.split(" ", 1)
    if len(parts) != 2 or "-" not in parts[0]:
        return cur
    year, season = parts[0], parts[1]
    nxt = _NEXT_SEASON.get(season)
    if nxt:
        return build_semester_code(year, nxt)
    # 夏季之后进入下一学年秋季
    try:
        start = int(year.split("-")[0])
    except (ValueError, IndexError):
        return cur
    return build_semester_code(f"{start + 1}-{start + 2}", "秋季")


def next_semester(db: Session, current: str = "") -> str:
    """下一个学期标识。

    先按学年规则顺延；顺延出来的学期在系统里还没有记录时，退而用列表里紧挨着当前
    学期的下一项（`semesters()` 是时间逆序，所以是 `idx - 1`），保证优先落到已有学期。
    """
    terms = semesters(db)
    cur = current or (terms[0] if terms else "")
    if not cur:
        return ""
    predicted = _advance(cur)
    if predicted in terms:
        return predicted
    if cur in terms:
        idx = terms.index(cur)
        if idx > 0:
            return terms[idx - 1]
    return predicted or cur


def pick_upcoming(terms: Any, current: str) -> str:
    """从「时间逆序的学期列表」里挑新学期：晚于 current 的那批中最紧挨着的一个，没有则空串。"""
    if not current:
        codes = [c for c in terms if c]
        return codes[0] if codes else ""
    cur_key = _time_key(current)
    # terms 是时间逆序（最新在前），晚于当前学期的那批里最后一项才是紧邻的下一个学期
    later = [code for code in terms if code and _time_key(code) > cur_key]
    return later[-1] if later else ""


def upcoming_semester(db: Session, current: str = "") -> str:
    """新学期：系统里**已建记录**且晚于当前学期的那一个（有多个时取紧挨着当前学期的那个）。

    与 `next_semester` 的区别：`next_semester` 会按学年规则凭空顺延出一个还不存在的标识
    （新建教学班时希望默认落到下一个学期），这里只认真实存在的学期记录，没有新学期就返回
    空串，供「教学任务」等页面决定默认筛选哪个学期。
    """
    return pick_upcoming(semesters(db), current or current_semester(db))


def semester_weeks(db: Session, semester: str) -> int:
    """学期总周数（决定周次位图长度）。"""
    if semester:
        row = db.execute(
            select(Semester).where(Semester.code == semester)
        ).scalars().first()
        if row and row.weeks:
            return int(row.weeks)
    return DEFAULT_TOTAL_WEEKS


def semester_payload(sem: Semester | None) -> dict[str, Any]:
    """学期信息（下拉 / 卡片展示用）。"""
    if sem is None:
        return {}
    return {
        "code": sem.code,
        "academic_year": sem.academic_year,
        "term_name": sem.term_name,
        "term_no": sem.term_no,
        "weeks": sem.weeks,
        "start_date": sem.start_date,
        "end_date": sem.end_date,
        "is_current": bool(sem.is_current),
        "remark": sem.remark or "",
    }


def rename_semester_references(db: Session, old_code: str, new_code: str) -> int:
    """学期标识改名后，同步所有引用该标识的业务记录。"""
    if not old_code or not new_code or old_code == new_code:
        return 0
    from app import models as m

    changed = 0
    for name in SEMESTER_REF_MODELS:
        model = getattr(m, name)
        rows = db.execute(
            select(model).where(model.semester == old_code)
        ).scalars().all()
        for row in rows:
            row.semester = new_code
            changed += 1
    return changed


def prepare_semester_payload(
    db: Session, payload: dict[str, Any], obj: Any | None = None
) -> dict[str, Any]:
    """学期保存前规范化：标识由「学年 + 季节」自动生成，季节决定学期序号。

    传入 `obj`（编辑场景）时，若标识发生变化会同步更新所有引用记录。
    """
    out = dict(payload)
    season = (out.get("term_name") or getattr(obj, "term_name", "") or "").strip()
    year = (out.get("academic_year") or getattr(obj, "academic_year", "") or "").strip()
    if not year:
        raise ValueError("请填写学年")
    if season not in SEASON_OPTIONS:
        raise ValueError("请选择季节（秋季 / 春季 / 夏季）")
    new_code = build_semester_code(year, season)
    clash = select(Semester).where(Semester.code == new_code)
    if obj is not None:
        clash = clash.where(Semester.id != obj.id)
    if db.execute(clash).scalars().first() is not None:
        raise ValueError(f"学期「{new_code}」已存在")
    if obj is not None:
        rename_semester_references(db, obj.code, new_code)
    out["code"] = new_code
    out["term_name"] = season
    out["term_no"] = SEASON_TERM_NO[season]
    return out


def ensure_semester(db: Session, code: str, weeks: int = DEFAULT_TOTAL_WEEKS) -> Semester:
    """导入或排课时确保学期记录存在；标识统一归一为「学年 季节」。"""
    code = normalize_semester_code(code)
    row = db.execute(select(Semester).where(Semester.code == code)).scalars().first()
    if row:
        return row
    info = parse_semester_code(code)
    row = Semester(
        code=code,
        academic_year=info["academic_year"],
        term_no=info["term_no"],
        term_name=info["term_name"],
        weeks=weeks,
    )
    db.add(row)
    db.flush()
    return row
