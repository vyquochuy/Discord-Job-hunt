"""Regression coverage for purge scoping and JIT PDF recompilation.

- ``POST /api/v1/system/purge-database`` with ``scope='matches_only'`` must delete
  only JobMatch rows (jobs, resumes, candidates survive).
- ``GET /api/v1/resumes/{id}/pdf`` must rebuild a missing on-disk artifact from
  ``resume.latex_source`` instead of failing after an ephemeral-disk wipe.
"""

import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.models.candidate import Candidate
from app.models.job import Job, JobLevelEnum, RawJob, WorkModeEnum
from app.models.match import Eligibility, JobMatch, RecommendationCategory
from app.models.resume import ResumeStatusEnum, TailoredResume
from app.models.user import User
from app.services.tailoring.latex_compiler import latex_compiler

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


async def _seed(session_maker):
    """Create the internal principal plus a candidate/job/resume/match graph."""
    ids = {
        "job_id": uuid.uuid4(),
        "candidate_id": uuid.uuid4(),
        "resume_id": uuid.uuid4(),
    }

    async with session_maker() as session:
        principal = User(
            id=PRINCIPAL_ID,
            email="system@jobhunter.internal",
            hashed_password="unused-test-password",
            full_name="Internal System Service",
        )
        candidate = Candidate(
            id=ids["candidate_id"],
            user_id=principal.id,
            full_name="Nguyen Van A",
            headline="Backend Intern",
            email="a@example.com",
        )
        raw_job = RawJob(
            id=uuid.uuid4(),
            source="mock",
            source_url="https://example.com/job",
            content_hash="mock_hash_purge_jit_test",
        )
        job = Job(
            id=ids["job_id"],
            raw_job_id=raw_job.id,
            title="Backend Intern",
            normalized_title="backend intern",
            company_name="CloudOps Tech",
            normalized_company="cloudops tech",
            description="Python FastAPI backend intern",
            work_mode=WorkModeEnum.HYBRID,
            level=JobLevelEnum.INTERN,
        )
        resume = TailoredResume(
            id=ids["resume_id"],
            candidate_id=candidate.id,
            job_id=job.id,
            target_title="Backend Intern",
            latex_source=r"\documentclass{article}\begin{document}Test\end{document}",
            pdf_path=None,
            status=ResumeStatusEnum.COMPILED,
        )
        match = JobMatch(
            candidate_id=candidate.id,
            job_id=job.id,
            score=88.0,
            eligibility=Eligibility.ELIGIBLE,
            recommendation=RecommendationCategory.STRONG_MATCH,
        )
        session.add_all([principal, candidate, raw_job, job, resume, match])
        await session.commit()

    return ids


@pytest.mark.asyncio
async def test_purge_matches_only_keeps_jobs_and_resumes(test_client):
    client, session_maker = test_client
    await _seed(session_maker)

    res = await client.post(
        "/api/v1/system/purge-database",
        json={"scope": "matches_only", "clean_storage": False, "confirm": True},
        headers=INTERNAL_HEADERS,
    )

    assert res.status_code == 200
    body = res.json()
    assert body["scope"] == "matches_only"
    assert body["deleted_counts"]["job_matches"] == 1

    async with session_maker() as session:
        matches = await session.scalar(select(func.count()).select_from(JobMatch))
        jobs = await session.scalar(select(func.count()).select_from(Job))
        resumes = await session.scalar(select(func.count()).select_from(TailoredResume))
        candidates = await session.scalar(select(func.count()).select_from(Candidate))

    assert matches == 0
    assert jobs == 1
    assert resumes == 1
    assert candidates == 1


@pytest.mark.asyncio
async def test_pdf_endpoint_recompiles_missing_artifact_jit(test_client, monkeypatch, tmp_path):
    client, session_maker = test_client
    ids = await _seed(session_maker)

    recompiled_path = tmp_path / "jit_resume.pdf"
    calls = []

    async def fake_compile_tex(tex_content, job_id, file_prefix, candidate_id):
        calls.append({"job_id": job_id, "candidate_id": candidate_id, "tex": tex_content})
        recompiled_path.write_bytes(b"%PDF-1.4\n% JIT recompiled artifact\n")
        return True, str(recompiled_path), None

    monkeypatch.setattr(latex_compiler, "compile_tex", fake_compile_tex)

    res = await client.get(
        f"/api/v1/resumes/{ids['resume_id']}/pdf",
        headers=INTERNAL_HEADERS,
    )

    assert res.status_code == 200
    assert res.headers["content-type"] == "application/pdf"
    assert res.content.startswith(b"%PDF")
    assert len(calls) == 1
    assert calls[0]["job_id"] == str(ids["job_id"])

    async with session_maker() as session:
        resume = await session.get(TailoredResume, ids["resume_id"])
        assert resume.pdf_path == str(recompiled_path)
