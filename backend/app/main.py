import logging
import traceback
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.api.v1.api import api_router
from app.core.config import settings
from app.core.database import check_db_health
from app.core.limiter import limiter

# Thiết lập logging
logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("backend")


DEVELOPMENT_ENVIRONMENT = "development"
# Các môi trường được coi là public/TLS và cần HSTS.
TLS_ENVIRONMENTS = {"production", "staging"}

# Chỉ dùng để ghép CORS khi chạy development; không bao giờ xuất hiện ở production.
LOCALHOST_DEFAULT_ORIGINS = [
    "http://localhost:3000",
    "http://localhost:5173",
    "http://localhost:5500",
    "http://localhost:8000",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:5500",
    "http://127.0.0.1:8000",
]
LOCALHOST_HOSTNAMES = {"localhost", "127.0.0.1", "::1"}

# CSP phù hợp với hai cách phục vụ frontend:
# - Vite build tĩnh có pre-paint inline script + inline style (Liquid Glass tokens).
# - API JSON thuần (CSP chỉ là lớp phòng thủ bổ sung).
# `frame-ancestors 'self'` (không phải 'none') vì bản xem trước PDF dùng iframe
# trỏ tới blob URL cùng origin; blob kế thừa CSP của trang tạo ra nó.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "base-uri 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'self'; "
    "form-action 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob: https:; "
    "font-src 'self' data:; "
    "connect-src 'self' http: https: ws: wss:; "
    "frame-src 'self' blob:; "
    "worker-src 'self' blob:"
)

NO_STORE_CACHE_CONTROL = "no-cache, no-store, must-revalidate"
IMMUTABLE_ASSET_CACHE_CONTROL = "public, max-age=31536000, immutable"

FRONTEND_ROUTES = {
    "dashboard",
    "market",
    "jobs",
    "recommendations",
    "resume",
    "applications",
    "profile",
    "system",
}


def is_development(environment: Optional[str] = None) -> bool:
    """True chỉ khi ENVIRONMENT là development (so sánh không phân biệt hoa thường)."""
    env = environment if environment is not None else settings.ENVIRONMENT
    return (env or "").strip().lower() == DEVELOPMENT_ENVIRONMENT


def resolve_docs_urls(environment: Optional[str] = None) -> Dict[str, Optional[str]]:
    """Bật Swagger/ReDoc/OpenAPI chỉ ở development; production trả 404 cho tài liệu."""
    if is_development(environment):
        return {"docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json"}
    return {"docs_url": None, "redoc_url": None, "openapi_url": None}


def is_localhost_origin(origin: str) -> bool:
    """Nhận diện origin trỏ về localhost/127.0.0.1/::1."""
    try:
        hostname = urlsplit(origin.strip()).hostname
    except ValueError:
        return False
    return bool(hostname) and hostname.lower() in LOCALHOST_HOSTNAMES


def resolve_cors_origins(environment: str, configured: str) -> List[str]:
    """
    Xây dựng whitelist CORS.

    - Development: ghép thêm các origin localhost tiện dụng cho Vite.
    - Mọi môi trường khác: không bao giờ chứa localhost, kể cả khi bị cấu hình nhầm.
    """
    origins: List[str] = []
    for raw_origin in (configured or "").split(","):
        origin = raw_origin.strip()
        if not origin or origin == "*" or origin in origins:
            continue
        origins.append(origin)

    if is_development(environment):
        for origin in LOCALHOST_DEFAULT_ORIGINS:
            if origin not in origins:
                origins.append(origin)
        return origins

    filtered = [origin for origin in origins if not is_localhost_origin(origin)]
    if len(filtered) != len(origins):
        logger.warning(
            "Ignored localhost CORS origin(s) outside development: %s",
            ", ".join(origin for origin in origins if is_localhost_origin(origin)),
        )
    return filtered


def build_security_headers(environment: Optional[str] = None) -> Dict[str, str]:
    """Bộ HTTP security headers áp dụng cho mọi response."""
    env = (environment if environment is not None else settings.ENVIRONMENT or "").strip().lower()
    headers = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Content-Security-Policy": CONTENT_SECURITY_POLICY,
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
        "Cross-Origin-Opener-Policy": "same-origin",
    }
    if env in TLS_ENVIRONMENTS:
        headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return headers


def resolve_cache_control(path: str) -> Optional[str]:
    """
    Chính sách cache theo đường dẫn.

    Chỉ HTML shell (index.html, các route SPA) và /env.js được no-cache; asset có
    hash trong /assets/* được cache immutable 1 năm. Các path khác giữ nguyên.
    """
    normalized = path or "/"
    if normalized == "/" or normalized == "/env.js" or normalized.endswith("/index.html"):
        return NO_STORE_CACHE_CONTROL
    if normalized.startswith("/assets/"):
        return IMMUTABLE_ASSET_CACHE_CONTROL
    if normalized.startswith("/fonts/"):
        # Versioned, content-stable woff2 files → long-lived cache like /assets/*.
        return IMMUTABLE_ASSET_CACHE_CONTROL
    first_segment = normalized.lstrip("/").split("/")[0].lower()
    if first_segment in FRONTEND_ROUTES:
        return NO_STORE_CACHE_CONTROL
    return None


# Observability: Lọc bớt access log định kỳ của /health khi trả về 200 OK để tránh làm tràn log trên Render Free
class HealthAccessFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        if " 200 " in msg or " 200" in msg:
            if '"GET /health ' in msg or '"HEAD /health ' in msg or " /health " in msg:
                return False
        return True


logging.getLogger("uvicorn.access").addFilter(HealthAccessFilter())


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Quản lý vòng đời khởi động và tắt ứng dụng."""
    logger.info(f"Starting {settings.PROJECT_NAME} (v{settings.VERSION})...")
    logger.info(f"Environment: {settings.ENVIRONMENT}")
    yield
    logger.info(f"Shutting down {settings.PROJECT_NAME}...")


_docs_config = resolve_docs_urls()

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Backend API và AI Orchestrator cho hệ thống AI Job Hunter Agent.",
    lifespan=lifespan,
    docs_url=_docs_config["docs_url"],
    redoc_url=_docs_config["redoc_url"],
    openapi_url=_docs_config["openapi_url"],
)

# Gắn limiter vào app state và đăng ký handler lỗi vượt hạn mức
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Cấu hình CORS Whitelisting an toàn (localhost chỉ được ghép ở development)
cors_origins = resolve_cors_origins(settings.ENVIRONMENT, settings.ALLOWED_CORS_ORIGINS)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=["Content-Type", "Authorization", "X-Internal-Secret", "Accept", "Origin", "X-Requested-With"],
    expose_headers=["Content-Disposition", "Content-Length"],
    max_age=86400,  # Cache kết quả Preflight OPTIONS 24 giờ để giảm request tải server
)


@app.middleware("http")
async def add_no_cache_headers(request: Request, call_next):
    """Chỉ no-cache HTML shell (/index.html, /env.js, route SPA); asset /assets/* cache immutable."""
    response = await call_next(request)
    cache_control = resolve_cache_control(request.url.path)
    if cache_control:
        response.headers["Cache-Control"] = cache_control
        if cache_control == NO_STORE_CACHE_CONTROL:
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
    return response


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Gắn HTTP security headers cho mọi response (đăng ký sau cùng để chạy outermost)."""
    response = await call_next(request)
    for header_name, header_value in build_security_headers(settings.ENVIRONMENT).items():
        response.headers.setdefault(header_name, header_value)
    return response


# Tìm thư mục frontend (hỗ trợ cả môi trường Local lẫn Docker volume /frontend)
frontend_dir = Path(__file__).resolve().parent.parent.parent / "frontend"
if not frontend_dir.exists():
    frontend_dir = Path("/frontend")
if not frontend_dir.exists():
    frontend_dir = Path(__file__).resolve().parent.parent / "frontend"

def get_frontend_index() -> Path:
    """Serve only the Vite production build; use the Vite dev server for source."""
    return frontend_dir / "dist" / "index.html"


dist_dir = frontend_dir / "dist"
if dist_dir.is_dir():
    if (dist_dir / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=str(dist_dir / "assets")), name="assets")
    # Self-hosted webfonts live in frontend/public/fonts and are copied to dist/fonts.
    if (dist_dir / "fonts").is_dir():
        app.mount("/fonts", StaticFiles(directory=str(dist_dir / "fonts")), name="fonts")
    app.mount("/static", StaticFiles(directory=str(dist_dir)), name="static")


@app.get("/env.js", include_in_schema=False)
async def serve_env_js():
    """Phục vụ file cấu hình môi trường runtime frontend nếu tồn tại."""
    env_file = frontend_dir / "env.js"
    if env_file.exists():
        return FileResponse(str(env_file), media_type="application/javascript")
    return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": "env.js not found"})


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Bắt và ghi log toàn bộ lỗi không mong muốn, trả về JSON an toàn thay vì phơi bày lỗi 500 ẩn."""
    error_trace = traceback.format_exc()
    logger.error(f"Unhandled server error on {request.method} {request.url.path}: {exc}\n{error_trace}")
    response = JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "Internal Server Error. Please contact system administrator."},
    )
    for header_name, header_value in build_security_headers(settings.ENVIRONMENT).items():
        response.headers.setdefault(header_name, header_value)
    return response



@app.api_route("/", methods=["GET", "HEAD"], tags=["system"])
async def root(request: Request):
    """Serve Web Application chính hoặc JSON info nếu request header là application/json thuần túy."""
    if request.method == "HEAD":
        return Response(status_code=status.HTTP_200_OK)

    index_file = get_frontend_index()
    accept_header = request.headers.get("accept", "")
    
    # Nếu request client chỉ định yêu cầu JSON (API client / curl)
    if "application/json" in accept_header and "text/html" not in accept_header:
        return {
            "project": settings.PROJECT_NAME,
            "version": settings.VERSION,
            "environment": settings.ENVIRONMENT,
            "docs": "/docs" if is_development() else None,
            "health": "/health",
            "ready": "/health/ready",
            "web_app": "/static/index.html" if index_file.exists() else None,
        }
    
    # Trình duyệt (Accept: text/html,...) hoặc truy cập mặc định -> Trả về Web App UI
    if index_file.exists():
        return FileResponse(str(index_file))
        
    return {
        "project": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "environment": settings.ENVIRONMENT,
        "docs": "/docs" if is_development() else None,
        "health": "/health",
        "ready": "/health/ready",
        "web_app": None,
    }


@app.api_route("/health", methods=["GET", "HEAD"], tags=["system"])
async def liveness_health_check(request: Request):
    """
    Lightweight Liveness probe:
    - Trả về HTTP 200 khi tiến trình FastAPI backend đang hoạt động.
    - TUYỆT ĐỐI KHÔNG truy vấn PostgreSQL, Redis hoặc gọi external APIs.
    - Phục vụ Render liveness healthcheck và phát hiện cold-start từ frontend.
    """
    if request.method == "HEAD":
        return Response(status_code=status.HTTP_200_OK)

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "status": "ok",
            "service": "job-hunt-backend",
        }
    )


@app.api_route("/health/ready", methods=["GET", "HEAD"], tags=["system"])
async def readiness_health_check(request: Request):
    """
    Readiness probe:
    - Xác nhận core dependencies (PostgreSQL database) đã sẵn sàng phục vụ lưu lượng.
    - Thực thi truy vấn tối thiểu SELECT 1 thông qua connection pool async hiện có.
    - Trả về HTTP 200 khi sẵn sàng, HTTP 503 Service Unavailable khi mất kết nối DB.
    - An toàn bảo mật: Tuyệt đối KHÔNG rò rỉ chuỗi kết nối, credentials hay stack traces.
    """
    db_healthy = await check_db_health()

    if not db_healthy:
        if request.method == "HEAD":
            return Response(status_code=status.HTTP_503_SERVICE_UNAVAILABLE)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "not_ready",
                "database": "unavailable",
            }
        )

    if request.method == "HEAD":
        return Response(status_code=status.HTTP_200_OK)

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "status": "ready",
            "database": "ok",
        }
    )


# Gắn router API v1
app.include_router(api_router, prefix="/api/v1")


@app.api_route("/{view_name}", methods=["GET", "HEAD"], tags=["frontend"])
async def serve_spa_view(view_name: str, request: Request):
    """Phục vụ file index.html cho các route SPA frontend (dashboard, jobs, recommendations, resume, applications, profile, system)."""
    if view_name.lower() in FRONTEND_ROUTES:
        index_file = get_frontend_index()
        if index_file.exists():
            if request.method == "HEAD":
                return Response(status_code=status.HTTP_200_OK, media_type="text/html")
            return FileResponse(str(index_file))
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"detail": f"Route '/{view_name}' not found."}
    )


@app.api_route("/{view_name}/{sub_id:path}", methods=["GET", "HEAD"], tags=["frontend"])
async def serve_spa_sub_view(view_name: str, sub_id: str, request: Request):
    """Phục vụ file index.html cho các sub-route SPA frontend như /resume/{resume_id}."""
    if view_name.lower() in FRONTEND_ROUTES:
        index_file = get_frontend_index()
        if index_file.exists():
            if request.method == "HEAD":
                return Response(status_code=status.HTTP_200_OK, media_type="text/html")
            return FileResponse(str(index_file))
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"detail": f"Route '/{view_name}/{sub_id}' not found."}
    )

