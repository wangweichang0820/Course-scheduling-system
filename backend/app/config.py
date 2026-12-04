from __future__ import annotations

from functools import lru_cache
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用配置，全部可用环境变量 / .env 覆盖。"""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    APP_NAME: str = "Course scheduling system"
    API_PREFIX: str = "/api"
    DEBUG: bool = True

    # ---------------- Database (WSL Docker 中的 MySQL) ----------------
    DB_HOST: str = "127.0.0.1"
    DB_PORT: int = 3307
    DB_USER: str = "course_scheduler"
    DB_PASSWORD: str = "CourseSched@2026"
    DB_NAME: str = "course_scheduling_system"
    SQL_ECHO: bool = False
    # 数据库连接串整体覆盖：留空时按上面的 DB_HOST 等拼 MySQL 地址；
    # 本地没有 MySQL 时可设为 sqlite:///./dev.db 临时启用（数据存在 backend/dev.db）
    DB_URL: str = ""
    # 开发便利：启动时自动建表并写入种子数据
    AUTO_CREATE_TABLES: bool = False
    AUTO_SEED: bool = False

    # ---------------- Auth ----------------
    SECRET_KEY: str = "change-me-in-production-please"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 12

    # ---------------- Upload ----------------
    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_MB: int = 10

    @property
    def database_url(self) -> str:
        if self.DB_URL:
            return self.DB_URL
        pwd = quote_plus(self.DB_PASSWORD)
        return (
            f"mysql+pymysql://{self.DB_USER}:{pwd}@{self.DB_HOST}:{self.DB_PORT}"
            f"/{self.DB_NAME}?charset=utf8mb4"
        )

    @property
    def cors_origins(self) -> list[str]:
        return [
            "http://localhost:5174",
            "http://127.0.0.1:5174",
            "http://localhost:8080",
            "http://127.0.0.1:8080",
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
