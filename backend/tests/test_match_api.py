import asyncio
import logging
import time
import uuid
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.services.collectors.mock_adapter import MockJobCollector
from app.services.ingestion_pipeline import ingestion_pipeline

logger = logging.getLogger("test.match_api")


@pytest_asyncio.fixture
async def test_client(monkeypatch):
    """Tạo TestClient với database SQLite in-memory được ghi đè dependency get_db."""
    from app.services.matching import match_queue

    def _no_redis():
        raise ConnectionError("Test uses in-memory SQLite")

    monkeypatch.setattr(match_queue, "_build_redis_client", _no_redis)

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )

    async def override_get_db():
        async with session_factory() as session:
            try:
                yield session
            finally:
                await session.close()

    app.dependency_overrides[get_db] = override_get_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, session_factory

    app.dependency_overrides.clear()
    await engine.dispose()


@pytest.mark.asyncio
async def test_match_api_complete_lifecycle(test_client):
    """
    Kiểm thử toàn bộ vòng đời của API Phân tích độ phù hợp (Job Intelligence):
    1. Đồng bộ Candidate Profile
    2. Thu thập Jobs mẫu vào DB
    3. Tính toán Match đơn lẻ (POST /api/v1/matches/calculate/{job_id})
    4. Lấy chi tiết Match (GET /api/v1/matches/{job_id})
    5. Lấy danh sách Matches (GET /api/v1/matches)
    6. Lấy danh sách Top Recommendations (GET /api/v1/matches/recommendations/top)
    7. Tính toán hàng loạt (POST /api/v1/matches/calculate-all)
    """
    client, session_factory = test_client
    headers = {"X-Internal-Secret": settings.INTERNAL_API_SECRET}

    logger.info("=== [TEST] Match API Complete Lifecycle ===")

    # Step 1: Đồng bộ profile
    sync_res = await client.post("/api/v1/profile/sync", headers=headers)
    assert sync_res.status_code == 200

    # Step 2: Thu thập Jobs mẫu
    async with session_factory() as session:
        mock_collector = MockJobCollector()
        stats = await ingestion_pipeline.run(mock_collector, session, limit=5)
        logger.info(f"Ingested mock jobs: Created={stats.created}")

    # Lấy danh sách jobs từ DB
    jobs_res = await client.get("/api/v1/jobs", headers=headers)
    assert jobs_res.status_code == 200
    jobs = jobs_res.json()["items"]
    assert len(jobs) > 0
    target_job_id = jobs[0]["id"]
    logger.info(f"Target Job for Match: ID={target_job_id}, Title='{jobs[0]['title']}'")

    # Step 3: Tính toán Match đơn lẻ
    calc_res = await client.post(
        f"/api/v1/matches/calculate/{target_job_id}?force_refresh=true", headers=headers
    )
    assert calc_res.status_code == 200
    match_detail = calc_res.json()
    logger.info(
        f"Match Detail: Score={match_detail['score']}, Eligibility={match_detail['eligibility']}, "
        f"Recommendation={match_detail['recommendation']}"
    )

    assert 0.0 <= match_detail["score"] <= 100.0
    assert match_detail["eligibility"] in ["ELIGIBLE", "BLOCKED", "UNCERTAIN"]
    assert match_detail["recommendation"] in [
        "STRONG_MATCH", "GOOD_MATCH", "WEAK_MATCH", "POOR_MATCH", "DO_NOT_APPLY", "REVIEW_REQUIRED"
    ]
    assert len(match_detail["signals"]) == 7
    assert len(match_detail["hard_filter_results"]) == 4
    assert match_detail["explanation"] is not None
    assert match_detail["candidate_snapshot"] is not None
    assert match_detail["job_snapshot"] is not None

    # Step 4: Lấy chi tiết Match (GET /api/v1/matches/{job_id})
    get_res = await client.get(f"/api/v1/matches/{target_job_id}", headers=headers)
    assert get_res.status_code == 200
    assert get_res.json()["id"] == match_detail["id"]

    # Step 5: Lấy danh sách Matches (GET /api/v1/matches)
    list_res = await client.get("/api/v1/matches?page=1&page_size=10", headers=headers)
    assert list_res.status_code == 200
    list_data = list_res.json()
    assert list_data["total"] >= 1
    assert len(list_data["items"]) >= 1

    # Step 6: Tính toán hàng loạt (POST /api/v1/matches/calculate-all -> 202 Accepted)
    t0 = time.perf_counter()
    batch_res = await client.post("/api/v1/matches/calculate-all", headers=headers)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert batch_res.status_code == 202, batch_res.text
    assert elapsed_ms < 300, f"Expected <300ms response, got {elapsed_ms:.1f}ms"
    batch_data = batch_res.json()
    logger.info(f"Batch calculate response ({elapsed_ms:.1f}ms): {batch_data}")
    task_id = batch_data["task_id"]
    assert batch_data["status"] == "queued"

    # Poll trạng thái task đến khi completed
    poll_data = None
    for _ in range(50):
        poll_res = await client.get(f"/api/v1/matches/calculate-all/{task_id}", headers=headers)
        assert poll_res.status_code == 200
        poll_data = poll_res.json()
        if poll_data["status"] in ("completed", "failed"):
            break
        await asyncio.sleep(0.05)

    assert poll_data is not None
    assert poll_data["status"] == "completed", poll_data
    assert poll_data["total_jobs"] >= len(jobs)

    # Step 7: Lấy Top Recommendations (GET /api/v1/matches/recommendations/top)
    top_res = await client.get(
        "/api/v1/matches/recommendations/top?limit=5&min_score=0.0", headers=headers
    )
    assert top_res.status_code == 200
    top_items = top_res.json()
    logger.info(f"Top recommendations count: {len(top_items)}")
    assert len(top_items) > 0
    # Đảm bảo không có công việc nào bị BLOCKED lọt vào top recommendations
    for item in top_items:
        assert item["eligibility"] != "BLOCKED"


@pytest.mark.asyncio
async def test_batch_calculate_user_isolation_and_no_default_soft_skills(test_client):
    """
    Xác minh:
    1. User A chạy calculate-all không ghi đè hay ảnh hưởng tới kết quả của User B.
    2. User thường không được phép chỉ định candidate_id (403).
    3. Hồ sơ trống soft_skills không tự điền 4 kỹ năng mềm mặc định.
    4. SkillService lọc noise HTML trước khi lưu.
    """
    from app.models.candidate import Candidate, CandidateSkill
    from app.models.job import SkillCategoryEnum
    from app.models.match import JobMatch
    from app.models.user import User
    from app.core.security import create_access_token, get_password_hash
    from app.services.matching.match_service import job_match_service
    from app.services.skill_service import SkillService
    from sqlalchemy import select

    client, session_factory = test_client

    # Kiểm tra lọc noise tại tầng SkillService
    skill_svc = SkillService()
    merged = skill_svc.merge_job_skills(
        required_skills=["Python", "Kinh nghiệm 2 năm", "+3 năm", "Soft...", "A" * 40],
        nice_skills=["FastAPI"],
    )
    merged_names = {s.canonical_name for s in merged}
    assert "Python" in merged_names
    assert "FastAPI" in merged_names
    assert len(merged_names) == 2

    async with session_factory() as session:
        mock_collector = MockJobCollector()
        await ingestion_pipeline.run(mock_collector, session, limit=2)

        user_a = User(
            id=uuid.uuid4(),
            email="user_a@example.com",
            hashed_password=get_password_hash("Password123!"),
            full_name="User A",
            is_active=True,
            is_superuser=False,
        )
        user_b = User(
            id=uuid.uuid4(),
            email="user_b@example.com",
            hashed_password=get_password_hash("Password123!"),
            full_name="User B",
            is_active=True,
            is_superuser=False,
        )
        session.add_all([user_a, user_b])
        await session.flush()

        cand_a = Candidate(
            id=uuid.uuid4(),
            user_id=user_a.id,
            full_name="User A",
            email="user_a@example.com",
            target_roles=["Backend Engineer"],
            target_locations=["Ho Chi Minh"],
        )
        cand_b = Candidate(
            id=uuid.uuid4(),
            user_id=user_b.id,
            full_name="User B",
            email="user_b@example.com",
            target_roles=["Frontend Developer"],
            target_locations=["Ha Noi"],
        )
        session.add_all([cand_a, cand_b])
        await session.flush()

        session.add(
            CandidateSkill(
                id=uuid.uuid4(),
                candidate_id=cand_a.id,
                name="Python",
                category="PROGRAMMING_LANGUAGE",
                proficiency=5,
            )
        )
        session.add(
            CandidateSkill(
                id=uuid.uuid4(),
                candidate_id=cand_b.id,
                name="React",
                category="FRONTEND",
                proficiency=5,
            )
        )
        await session.commit()

        # Kiểm tra không tự điền soft_skills mặc định
        cand_a_loaded = await job_match_service.get_candidate_or_raise(session, user_id=user_a.id)
        dto_a = job_match_service.candidate_to_dto(cand_a_loaded)
        assert dto_a.soft_skills == []

    token_a = create_access_token({"sub": str(user_a.id), "email": user_a.email})
    token_b = create_access_token({"sub": str(user_b.id), "email": user_b.email})
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # User thường không thể truyền candidate_id của người khác
    forbidden_res = await client.post(
        f"/api/v1/matches/calculate-all?candidate_id={cand_b.id}",
        headers=headers_a,
    )
    assert forbidden_res.status_code == 403

    # User B chạy batch trước
    res_b = await client.post("/api/v1/matches/calculate-all", headers=headers_b)
    assert res_b.status_code == 202
    task_b = res_b.json()["task_id"]

    st = None
    for _ in range(50):
        st = (await client.get(f"/api/v1/matches/calculate-all/{task_b}", headers=headers_b)).json()
        if st["status"] in ("completed", "failed"):
            break
        await asyncio.sleep(0.05)
    assert st is not None and st["status"] == "completed", st

    async with session_factory() as session:
        b_matches_before = (
            await session.execute(select(JobMatch).where(JobMatch.candidate_id == cand_b.id))
        ).scalars().all()
        b_snapshot_before = {m.job_id: (m.score, m.updated_at) for m in b_matches_before}
        assert len(b_snapshot_before) > 0

    # User A chạy batch sau -> không được ghi đè kết quả của User B
    res_a = await client.post("/api/v1/matches/calculate-all", headers=headers_a)
    assert res_a.status_code == 202
    task_a = res_a.json()["task_id"]

    # User B không được xem task của User A
    cross_poll = await client.get(f"/api/v1/matches/calculate-all/{task_a}", headers=headers_b)
    assert cross_poll.status_code == 403

    for _ in range(50):
        st = (await client.get(f"/api/v1/matches/calculate-all/{task_a}", headers=headers_a)).json()
        if st["status"] in ("completed", "failed"):
            break
        await asyncio.sleep(0.05)

    async with session_factory() as session:
        b_matches_after = (
            await session.execute(select(JobMatch).where(JobMatch.candidate_id == cand_b.id))
        ).scalars().all()
        b_snapshot_after = {m.job_id: (m.score, m.updated_at) for m in b_matches_after}
        assert b_snapshot_after == b_snapshot_before

        a_matches = (
            await session.execute(select(JobMatch).where(JobMatch.candidate_id == cand_a.id))
        ).scalars().all()
        assert len(a_matches) > 0
        assert all(m.explanation is None for m in a_matches)
