import os

import pytest

# Deterministic, non-production test configuration. These defaults keep local
# pytest runs working now that ENVIRONMENT and the secrets are mandatory and no
# longer have insecure fallbacks in app.core.config. CI provides its own values,
# so setdefault never overrides them.
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("JWT_SECRET_KEY", "test-only-jwt-secret-0123456789abcdef0123456789")
os.environ.setdefault("INTERNAL_API_SECRET", "test-only-internal-secret-0123456789abcdef01234567")

from app.core.limiter import limiter  # noqa: E402


@pytest.fixture(autouse=True)
def disable_rate_limiter_in_tests():
    """
    Tự động tạm thời vô hiệu hóa rate limiter trong các bài test đơn vị/tích hợp
    để tránh bị nghẽn 429 khi chạy hàng trăm request liên tục trong vài giây.
    """
    original_state = limiter.enabled
    limiter.enabled = False
    yield
    limiter.enabled = original_state
