import logging
from typing import Optional

from pydantic import Field, ValidationInfo, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SUPPORTED_ENVIRONMENTS = {"development", "test", "staging", "production", "preview"}
SUPPORTED_DATABASE_SSL_MODES = {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}


class Settings(BaseSettings):
    """
    Quản lý toàn bộ biến môi trường của hệ thống Backend.
    Tự động đọc từ file .env nếu có.

    ENVIRONMENT, JWT_SECRET_KEY và INTERNAL_API_SECRET là bắt buộc và không có
    giá trị fallback: thiếu cấu hình thì ứng dụng phải fail-fast thay vì chạy
    với secret mặc định đã bị commit trong source code.
    """
    # Thông tin dự án
    PROJECT_NAME: str = "AI Job Hunter Agent API"
    VERSION: str = "0.1.0"
    ENVIRONMENT: str
    LOG_LEVEL: str = "info"

    # Server Configuration
    BACKEND_HOST: str = "0.0.0.0"
    BACKEND_PORT: int = 8000
    BACKEND_API_URL: str = "http://localhost:8000"
    # Chỉ các origin được khai báo tường minh mới được phép. Localhost chỉ được
    # ghép thêm ở môi trường development (xem app.main).
    ALLOWED_CORS_ORIGINS: str = ""

    # Bảo mật API nội bộ & Web Auth (không có giá trị fallback)
    INTERNAL_API_SECRET: str
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30  # 30 phút theo chuẩn bảo mật
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30    # 30 ngày cho refresh token
    ROTATION_GRACE_PERIOD_SECONDS: int = 15  # Cửa sổ ân hạn concurrency chống duplicate refresh
    DISCORD_WEBHOOK_URL: Optional[str] = None
    # Không gắn cứng email/tên cá nhân: phải cấu hình qua biến môi trường.
    ADMIN_NAME: str = "Administrator"
    ADMIN_EMAIL: Optional[str] = None
    ADMIN_INITIAL_PASSWORD: Optional[str] = None
    MAX_RESUME_UPLOAD_SIZE: int = 10 * 1024 * 1024  # 10 MB

    @field_validator("ENVIRONMENT", mode="before")
    @classmethod
    def validate_environment(cls, v: object) -> str:
        """Bắt buộc ENVIRONMENT có giá trị rõ ràng và thuộc danh sách hỗ trợ."""
        if v is None or not isinstance(v, str) or not v.strip():
            raise ValueError(
                "ENVIRONMENT must be explicitly configured (development, test, staging, production or preview)."
            )
        cleaned = v.strip().lower()
        if cleaned not in SUPPORTED_ENVIRONMENTS:
            raise ValueError(
                f"Unsupported ENVIRONMENT '{v}'. Expected one of: {', '.join(sorted(SUPPORTED_ENVIRONMENTS))}."
            )
        return cleaned

    @field_validator("JWT_SECRET_KEY", "INTERNAL_API_SECRET", mode="after")
    @classmethod
    def validate_secrets(cls, v: str, info: ValidationInfo) -> str:
        field_name = info.field_name
        if not v or not isinstance(v, str) or not v.strip():
            raise ValueError(f"{field_name} must not be empty or whitespace.")

        cleaned = v.strip()
        insecure_defaults = {
            "change_me_to_a_secure_random_string_32_chars",
            "job_hunter_platform_secret_key_web_2026_flexible_auth",
            "change_me_to_a_secure_random_jwt_secret_64_chars",
        }

        env = info.data.get("ENVIRONMENT", "").lower().strip()
        is_insecure = (cleaned in insecure_defaults) or (len(cleaned) < 32)

        if env != "development":
            if is_insecure:
                raise ValueError(
                    f"Non-development security violation: {field_name} must be a secure secret of at least 32 characters and cannot use default/insecure values."
                )
        else:
            if is_insecure:
                logging.getLogger("uvicorn.error").warning(
                    f"SECURITY WARNING: {field_name} appears to use an insecure/default value. Please configure a strong secret."
                )

        return cleaned

    @model_validator(mode="after")
    def normalize_database_url(self) -> "Settings":
        """
        Chuẩn hóa URL PostgreSQL cho asyncpg và tách riêng sslmode.

        asyncpg không nhận tham số `sslmode` trong DSN, nhưng nếu chỉ cắt bỏ nó
        thì kết nối có thể âm thầm rơi về plaintext. Vì vậy giá trị sslmode được
        giữ lại trong DATABASE_SSL_MODE để app.core.database ánh xạ sang
        connect_args={"ssl": ...}.
        """
        url = self.DATABASE_URL
        if not url or not isinstance(url, str):
            return self

        cleaned = url.strip()
        if cleaned.startswith("postgres://"):
            cleaned = cleaned.replace("postgres://", "postgresql+asyncpg://", 1)
        elif cleaned.startswith("postgresql://") and not cleaned.startswith("postgresql+"):
            cleaned = cleaned.replace("postgresql://", "postgresql+asyncpg://", 1)

        ssl_mode = (self.DATABASE_SSL_MODE or "").strip().lower() or None
        if "sslmode=" in cleaned:
            from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
            parts = urlsplit(cleaned)
            query_pairs = parse_qsl(parts.query, keep_blank_values=True)
            url_ssl_mode = next(
                (value.strip().lower() for key, value in query_pairs if key.lower() == "sslmode" and value.strip()),
                None,
            )
            filtered_qs = [(k, val) for k, val in query_pairs if k.lower() != "sslmode"]
            cleaned = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(filtered_qs), parts.fragment))
            ssl_mode = ssl_mode or url_ssl_mode

        if ssl_mode and ssl_mode not in SUPPORTED_DATABASE_SSL_MODES:
            raise ValueError(
                f"Unsupported sslmode '{ssl_mode}'. Expected one of: {', '.join(sorted(SUPPORTED_DATABASE_SSL_MODES))}."
            )

        self.DATABASE_URL = cleaned
        self.DATABASE_SSL_MODE = ssl_mode
        return self


    # Cơ sở dữ liệu (PostgreSQL + pgvector)
    POSTGRES_USER: str = "jobhunter"
    POSTGRES_PASSWORD: str = "jobhunter_secure_password"
    POSTGRES_DB: str = "jobhunter_db"
    POSTGRES_HOST: str = "127.0.0.1"
    POSTGRES_PORT: int = 5432
    DATABASE_URL: str = (
        "postgresql+asyncpg://jobhunter:jobhunter_secure_password@127.0.0.1:5432/jobhunter_db"
    )
    DATABASE_URL_SYNC: str = (
        "postgresql://jobhunter:jobhunter_secure_password@127.0.0.1:5432/jobhunter_db"
    )
    # Sslmode tách từ DATABASE_URL (hoặc cấu hình trực tiếp) để ánh xạ sang
    # connect_args={"ssl": ...} của asyncpg, tránh mất mã hóa TLS.
    DATABASE_SSL_MODE: Optional[str] = None

    # Redis Queue & Cache
    REDIS_HOST: str = "127.0.0.1"
    REDIS_PORT: int = 6379
    REDIS_URL: str = "redis://127.0.0.1:6379/0"

    # AI / LLM Configuration
    OPENAI_API_KEY: Optional[str] = None
    AI_MODEL_EXTRACTION: str = "gpt-4o-mini"
    AI_MODEL_STANDARD: str = "gpt-4o"
    AI_MODEL_GENERATION: str = "gpt-4o"

    # Gemini & Groq Integration
    GEMINI_API_KEY: Optional[str] = None
    GOOGLE_API_KEY: Optional[str] = None
    GEMINI_MODEL: str = "gemini-flash-latest"
    GEMINI_API_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta"
    GROQ_API_KEY: Optional[str] = None

    # Detail Page Enrichment (Phase 2.7): làm giàu JD listing từ trang chi tiết
    DETAIL_FETCH_ENABLED: bool = True        # Tự tắt nếu muốn ingest thuần listing
    DETAIL_FETCH_TIMEOUT: float = 10.0       # Timeout cho từng lần fetch detail (giây)
    DETAIL_FETCH_MAX_ATTEMPTS: int = 2       # Số lần retry (backoff 1.5s/3s)
    DETAIL_FETCH_MAX_PER_RUN: int = 20       # Trần số detail fetch cho 1 lần chạy nguồn

    # Market Analytics (Phase 9.4)
    # Tỷ giá quy đổi USD -> VND chỉ dùng cho thống kê lương; mọi giá trị quy đổi
    # đều được đánh dấu "estimated" trong API/UI. Có thể override bằng env.
    MARKET_USD_TO_VND: float = Field(default=26000.0, gt=0, allow_inf_nan=False)
    MARKET_MIN_SAMPLE: int = 5               # Ngưỡng mẫu tối thiểu cho 1 nhóm chỉ số
    MARKET_SALARY_MIN_SAMPLE: int = 10       # Ngưỡng mẫu tối thiểu cho thống kê lương



    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )


settings = Settings()
