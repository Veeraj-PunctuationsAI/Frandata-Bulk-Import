"""
app/core/config.py
"""
from __future__ import annotations
from functools import lru_cache
from typing import Optional
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from urllib.parse import quote_plus

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    APP_NAME: str = "Franchisee Import Tool"
    APP_ENV: str = "development"
    SECRET_KEY: str = "change-me"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480
    TABLE_PREFIX: str = "Fit"

    DB_SERVER: str = ""
    DB_NAME: str = ""
    DB_USER: str = ""
    DB_PASSWORD: str = ""
    DB_DRIVER: str = "ODBC Driver 18 for SQL Server"
    DATABASE_URL: Optional[str] = None
    
    def build_conn_string(self) -> str:
        return (
            f"DRIVER={{{self.DB_DRIVER}}};"
            f"SERVER={self.DB_SERVER};"
            f"DATABASE={self.DB_NAME};"
            f"UID={self.DB_USER};"
            f"PWD={self.DB_PASSWORD};"
            "Authentication=ActiveDirectoryPassword;"
            "Encrypt=yes;"
            "TrustServerCertificate=no;"
            # ODBC Driver 17/18 connection resiliency — automatically reconnects
            # after a transient TCP drop (e.g. Azure load-balancer idle timeout).
            "ConnectRetryCount=3;"
            "ConnectRetryInterval=10;"
        )

    @model_validator(mode="after")
    def build_database_url(self) -> "Settings":
        if not self.DATABASE_URL:
            odbc_str = self.build_conn_string()
            # Keep it CLEAN here. No .replace("%", "%%")
            self.DATABASE_URL = "mssql+pyodbc:///?odbc_connect=" + quote_plus(odbc_str)
        return self

    USE_LOCAL: bool = True
    LOCAL_UPLOAD_DIR: str = "uploads"
    AZURE_STORAGE_CONNECTION_STRING: Optional[str] = None
    AZURE_BLOB_CONTAINER: str = "uploads"
    
    CELERY_BROKER_URL: str = "redis://localhost:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/0"

    FUZZY_MATCH_THRESHOLD: float = 95.0
    BATCH_CHUNK_SIZE: int = 1000

    DUCKDB_MEMORY_LIMIT_MB: Optional[int] = None       # fixed override (MB)
    DUCKDB_MEMORY_FRACTION: float = 0.25               # share of available RAM
    DUCKDB_MEMORY_MIN_MB: int = 128
    DUCKDB_MEMORY_MAX_MB: int = 2048
    DUCKDB_MEMORY_FALLBACK_MB: int = 512               # when RAM detection fails
    # Low-memory brand streaming import (disk-backed DuckDB staging)
    LOW_MEMORY_MODE: bool = False          # force conservative caps when IMPORT_AUTO_SCALE=false
    IMPORT_AUTO_SCALE: bool = True         # detect RAM/CPU and scale chunk/window/duckdb
    IMPORT_LOW_MEMORY_RAM_MB: int = 5120   # below this → conservative (≈5 GB hosts)
    IMPORT_RAW_WINDOW_SIZE: int = 25000
    IMPORT_SMALL_FILE_THRESHOLD: int = 2000  # in-memory fast path at or below this (deduped rows)
    IMPORT_PROGRESS_EVERY: int = 100      # Celery progress updates (DB only on chunk flush) 100
    XBRAND_CACHE_MAX: int = 2000

    # Multithreading and DB connection pool settings
    IMPORT_MAX_WORKERS: int = 4
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_POOL_TIMEOUT: int = 30

    # Field-level fuzzy match thresholds (Pass 3)
    FUZZY_ADDR_THRESHOLD:    int = 92
    FUZZY_COMPANY_THRESHOLD: int = 88
    FUZZY_CONTACT_THRESHOLD: int = 85

    # Minimum score for a fuzzy match to be admitted into a rule bucket
    # (company_matches, franchisee_matches, contact_matches)
    FUZZY_CONFIRM_MIN: int = 90

    # Score-based routing thresholds for AI verification gate
    # Score >= AI_VERIFY_HIGH_MIN and < address threshold → send to AI for verification
    AI_VERIFY_HIGH_MIN: int = 75 # 85
    # Score >= AI_VERIFY_REVIEW_MIN and < AI_VERIFY_HIGH_MIN → route to human review
    AI_VERIFY_REVIEW_MIN: int = 75
    # Score < AI_VERIFY_REVIEW_MIN → definitely new unit, no interception
    
    MIN_TRESHOLD_CANDIDATE: int = 75

    LITELLM_MODEL: str = "gpt-4o"
    AZURE_API_KEY: Optional[str] = None
    AZURE_API_BASE: Optional[str] = None
    AZURE_API_VERSION: Optional[str] = None

    ADMIN_EMAIL: str = "admin@example.com"
    ADMIN_NAME: str = "Admin"
    ADMIN_PASSWORD: str = "change-me-123"
    
    @property
    def IS_PRODUCTION(self) -> bool:
        return self.APP_ENV.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
