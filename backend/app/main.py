from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api import auth, classroom_dict, entities, import_batches, messages, scheduling, teachers, users, workload
from app.config import settings
from app.database import Base, SessionLocal, engine
from app.models import *  # noqa: F401,F403  注册所有模型
from app.models.holiday import sync_holiday_years
from app.services.schema import apply_patches, cleanup_legacy_schedule_schemes, table_exists
from app.services.scheduling.teacher_marks import ensure_default_tags
from app.services.seed import seed_all


def init_storage() -> None:
    os.makedirs(os.path.abspath(settings.UPLOAD_DIR), exist_ok=True)


def bootstrap_db() -> None:
    # 旧「排课方案」表还在时，执行一次性清理（删除旧排课数据、解除外键、删表）
    legacy_cleanup_needed = table_exists(engine, "schedule_schemes")
    if settings.AUTO_CREATE_TABLES:
        Base.metadata.create_all(bind=engine)
    apply_patches()
    if legacy_cleanup_needed:
        cleanup_legacy_schedule_schemes(engine)
    db = SessionLocal()
    try:
        # 节假日的 year 按日期对齐（与 AUTO_SEED 无关）：校历按 day 着色、
        # 管理列表按 year 筛选，两者不一致时会出现「日历标红、列表里找不到」的假期
        if table_exists(engine, "holidays"):
            sync_holiday_years(db)
        # 标注标签：表为空时播种默认两项（与 AUTO_SEED 无关），保证选择器永远有标签
        if table_exists(engine, "teacher_mark_tags"):
            ensure_default_tags(db)
        if settings.AUTO_SEED:
            seed_all(db)
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_storage()
    bootstrap_db()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    description="FastAPI + Vue3 + MySQL 课程管理系统",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

init_storage()
app.mount("/uploads", StaticFiles(directory=os.path.abspath(settings.UPLOAD_DIR)), name="uploads")

api_router = APIRouter()
for _router in (
    auth.router,
    classroom_dict.router,  # 字典接口放通用 CRUD 之前
    users.router,  # 用户与角色管理
    teachers.router,  # 任课老师的账号开通/重置密码，要排在通用 CRUD 之前避免 /teachers/{id}/... 被 /{path} 吃掉
    workload.router,  # 工作量统计（聚合视图，不存库）
    import_batches.router,  # 同上：/import-batches 不能被通用 CRUD 的 /{path} 吃掉
    scheduling.router,
    messages.router,  # 课表留言板：/messages 不能被通用 CRUD 的 /{path} 吃掉
    entities.router,  # 通用 CRUD 放最后
):
    api_router.include_router(_router)
app.include_router(api_router, prefix=settings.API_PREFIX)


@app.get("/")
def root():
    return {"name": settings.APP_NAME, "docs": "/docs", "api": settings.API_PREFIX}


@app.get("/health")
def health():
    return {"status": "ok"}
