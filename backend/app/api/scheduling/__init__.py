"""排课管理路由聚合。

按资源拆分为若干子模块，这里汇总成统一的 `/scheduling` 路由：
- timeslots：节次作息配置、学期列表
- sheets    ：排课单增删改查
- slots     ：排课记录查询、增删改与清空
- imports   ：往年排课 Excel 导入
- queries   ：教学任务列表、学期校历
- exports   ：按教务「排课导入」模板导出排课
- audits    ：按学期全量扫描的冲突体检
- teacher_schedule：教师课表聚合（管理员视角）与教师周次标注色块
"""

from fastapi import APIRouter

from . import (
    audits,
    auto,
    exports,
    imports,
    queries,
    sheets,
    slots,
    teacher_schedule,
    timeslots,
    week_groups,
)

router = APIRouter(prefix="/scheduling", tags=["排课管理"])
for _sub in (timeslots.router, sheets.router, slots.router, imports.router,
             queries.router, week_groups.router, exports.router,
             teacher_schedule.router, audits.router, auto.router):
    router.include_router(_sub)

__all__ = ["router"]
