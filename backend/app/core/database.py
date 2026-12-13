import logging
from typing import AsyncGenerator, Dict, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

logger = logging.getLogger("backend.database")

# asyncpg nhận trực tiếp các giá trị sslmode của libpq trong tham số `ssl`.
# Điều này đảm bảo TLS không bị mất khi `sslmode` bị cắt khỏi DSN.
ASYNCPG_SSL_MODE_MAP: Dict[str, object] = {
    "disable": "disable",
    "allow": "allow",
    "prefer": "prefer",
    "require": "require",
    "verify-ca": "verify-ca",
    "verify-full": "verify-full",
}

# Các host cloud yêu cầu TLS ngay cả khi DSN không khai báo sslmode.
TLS_REQUIRED_HOST_MARKERS = ("supabase.com", "neon.tech")


def build_connect_args(db_url: str, ssl_mode: Optional[str]) -> Dict[str, object]:
    """
    Xây dựng connect_args cho asyncpg từ DATABASE_SSL_MODE.

    - Nếu có sslmode tường minh (cấu hình trực tiếp hoặc tách từ DATABASE_URL),
      ánh xạ 1:1 sang `ssl` thay vì bỏ mất thông tin mã hóa.
    - Nếu không có, vẫn bật TLS cho các managed host đã biết.
    """
    normalized_mode = (ssl_mode or "").strip().lower()
    if normalized_mode:
        if normalized_mode not in ASYNCPG_SSL_MODE_MAP:
            # Fail-closed: không âm thầm hạ cấp xuống plaintext.
            raise ValueError(
                f"Unsupported database sslmode '{ssl_mode}'. "
                f"Expected one of: {', '.join(sorted(ASYNCPG_SSL_MODE_MAP))}."
            )
        return {"ssl": ASYNCPG_SSL_MODE_MAP[normalized_mode]}

    url_lower = (db_url or "").lower()
    if any(marker in url_lower for marker in TLS_REQUIRED_HOST_MARKERS) or "ssl=require" in url_lower:
        return {"ssl": "require"}

    return {}


# Khởi tạo Async Engine cho PostgreSQL
connect_args = build_connect_args(settings.DATABASE_URL, settings.DATABASE_SSL_MODE)

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=(settings.LOG_LEVEL.lower() == "debug"),
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=5,
    connect_args=connect_args,
)

# Async Session Factory
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    """Lớp cơ sở cho tất cả các SQLAlchemy ORM Models."""
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI Dependency: Cung cấp AsyncSession cho mỗi HTTP request.
    Async context manager tự động quản lý lifecycle và giải phóng session an toàn.
    """
    async with AsyncSessionLocal() as session:
        yield session


async def check_db_health() -> bool:
    """Kiểm tra kết nối thực tế tới PostgreSQL (an toàn, không rò rỉ thông tin hay credentials)."""
    try:
        async with AsyncSessionLocal() as session:
            result = await session.execute(text("SELECT 1"))
            return result.scalar() == 1
    except Exception as e:
        logger.error(f"Database readiness check failed: {type(e).__name__}")
        return False
