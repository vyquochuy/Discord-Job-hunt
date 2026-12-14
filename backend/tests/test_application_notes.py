"""Interview notes must persist in PostgreSQL, not only in the browser."""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.models.candidate import Candidate
from app.models.job import Job, JobLevelEnum, RawJob, WorkModeEnum
from app.models.resume import (
    ApplicationLog,
    ApplicationStatusEnum,
    ResumeStatusEnum,
    TailoredResume,
)
from app.models.user import User

INTERNAL_HEADERS = {"X-Internal-Secret": settings.INTERNAL_API_SECRET}
PRINCIPAL_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")


@pytest_asyncio.fixture
async def test_client():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, session_factory

    app.dependency_overrides.clear()
    await engine.dispose()


async def _seed_application(session_maker) -> uuid.UUID:
    app_id = uuid.uuid4()
    async with session_maker() as session:
        principal = User(
            id=PRINCIPAL_ID,
            email="system@jobhunter.internal",
            hashed_password="unused-test-password",
            full_name="Internal System Service",
        )
        candidate = Candidate(
            user_id=principal.id,
            full_name="Nguyen Van A",
            headline="Backend Intern",
            email="a@example.com",
        )
        raw_job = RawJob(
            id=uuid.uuid4(),
            source="mock",
            source_url="https://example.com/job",
            content_hash="mock_hash_notes_test",
        )
        job = Job(
            id=uuid.uuid4(),
            raw_job_id=raw_job.id,
            title="Backend Intern",
            normalized_title="backend intern",
            company_name="CloudOps Tech",
            normalized_company="cloudops tech",
            description="Python FastAPI backend intern",
            work_mode=WorkModeEnum.HYBRID,
            level=JobLevelEnum.INTERN,
        )
        session.add_all([principal, candidate, raw_job, job])
        await session.flush()

        resume = TailoredResume(
            candidate_id=candidate.id,
            job_id=job.id,
            target_title="Backend Intern",
            latex_source=r"\documentclass{article}\begin{document}Test\end{document}",
            status=ResumeStatusEnum.COMPILED,
        )
        session.add(resume)
        await session.flush()

        log = ApplicationLog(
            id=app_id,
            job_id=job.id,
            tailored_resume_id=resume.id,
            status=ApplicationStatusEnum.INTERVIEW,
        )
        session.add(log)
        await session.commit()

    return app_id


@pytest.mark.asyncio
async def test_patch_notes_persists_and_keeps_status(test_client):
    client, session_maker = test_client
    app_id = await _seed_application(session_maker)

    res = await client.patch(
        f"/api/v1/applications/{app_id}/notes",
        json={"notes": "  Phỏng vấn vòng 2 lúc 14:00, hỏi về async SQLAlchemy.  "},
        headers=INTERNAL_HEADERS,
    )

    assert res.status_code == 200
    assert res.json()["notes"] == "Phỏng vấn vòng 2 lúc 14:00, hỏi về async SQLAlchemy."
    assert res.json()["status"] == "INTERVIEW"

    async with session_maker() as session:
        log = await session.get(ApplicationLog, app_id)
        assert log.notes == "Phỏng vấn vòng 2 lúc 14:00, hỏi về async SQLAlchemy."
        assert log.status == ApplicationStatusEnum.INTERVIEW
        assert log.sent_at is None


@pytest.mark.asyncio
async def test_patch_empty_notes_clears_field(test_client):
    client, session_maker = test_client
    app_id = await _seed_application(session_maker)

    await client.patch(
        f"/api/v1/applications/{app_id}/notes",
        json={"notes": "tạm"},
        headers=INTERNAL_HEADERS,
    )
    res = await client.patch(
        f"/api/v1/applications/{app_id}/notes",
        json={"notes": "   "},
        headers=INTERNAL_HEADERS,
    )

    assert res.status_code == 200
    assert res.json()["notes"] is None

    async with session_maker() as session:
        log = await session.get(ApplicationLog, app_id)
        assert log.notes is None


@pytest.mark.asyncio
async def test_patch_notes_unknown_application_returns_404(test_client):
    client, _ = test_client

    res = await client.patch(
        f"/api/v1/applications/{uuid.uuid4()}/notes",
        json={"notes": "orphan"},
        headers=INTERNAL_HEADERS,
    )

    assert res.status_code == 404
