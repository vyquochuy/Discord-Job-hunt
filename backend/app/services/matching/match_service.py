import logging
import uuid
from typing import List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.candidate import Candidate
from app.models.job import Job, JobSkill, JobStatusEnum
from app.models.match import JobMatch
from app.repositories.candidate import CandidateRepository
from app.repositories.match import match_repository
from app.services.matching.explanation_service import explanation_service
from app.services.matching.models import (
    CandidateEducationDTO,
    CandidateExperienceDTO,
    CandidateProfileDTO,
    CandidateProjectDTO,
    CandidateSnapshot,
    Eligibility,
    JobMatchInputDTO,
    JobSnapshot,
    RecommendationCategory,
)
from app.services.matching.scoring_engine import calculate_match_score
from app.services.normalization.skill_normalizer import skill_normalizer

logger = logging.getLogger("match_service")


class JobMatchService:
    """
    Orchestration service điều phối toàn bộ luồng Job Intelligence:
    1. Chuẩn bị DTOs và Snapshot từ DB
    2. Gọi Pure Matching Engines (Hard filters, Skill matcher, Semantic matcher, Scoring engine)
    3. Sinh nhận xét (Deterministic / LLM)
    4. Lưu vết bền vững vào bảng job_matches
    """

    @staticmethod
    def candidate_to_dto(candidate: Candidate) -> CandidateProfileDTO:

        """Chuyển đổi ORM Candidate sang Pure Domain DTO."""
        projects = [
            CandidateProjectDTO(
                name=p.name,
                role=getattr(p, "role", None),
                summary=p.summary,
                technologies=p.technologies or [],
                evidence=p.evidence_points or [],
            )
            for p in candidate.projects
        ]

        experiences = [
            CandidateExperienceDTO(
                company=e.company,
                role=e.role,
                description=e.description,
                achievements=e.achievements or [],
            )
            for e in candidate.experiences
        ]

        education = []
        if candidate.education:
            for edu in candidate.education:
                if isinstance(edu, dict):
                    education.append(
                        CandidateEducationDTO(
                            institution=edu.get("institution", "University"),
                            degree=edu.get("degree"),
                            field=edu.get("field"),
                            graduation_year=edu.get("graduation_year"),
                            gpa=edu.get("gpa"),
                            coursework=edu.get("coursework", []),
                        )
                    )

        skills = [s.name for s in candidate.skills if s.name]
        soft_skills = [
            s.name for s in candidate.skills
            if getattr(s, "category", "") in ("SOFT_SKILL", "soft_skills", "COMPETENCY")
        ]

        return CandidateProfileDTO(
            id=candidate.id,
            full_name=candidate.full_name,
            headline=candidate.headline,
            location=candidate.location,
            summary=candidate.summary,
            target_roles=candidate.target_roles or [],
            target_locations=candidate.target_locations or [],
            preferences=candidate.preferences or {},
            skills=skills,
            soft_skills=soft_skills,
            projects=projects,
            experiences=experiences,
            education=education,
        )


    @staticmethod
    def job_to_dto(job: Job) -> JobMatchInputDTO:
        """Chuyển đổi ORM Job sang Pure Domain DTO."""
        req_skills: List[str] = []
        pref_skills: List[str] = []

        for js in job.skills:
            raw_name = js.canonical_name or (js.skill.canonical_name if js.skill else "")
            if not raw_name or not raw_name.strip():
                continue

            canonical, category = skill_normalizer.normalize_skill(raw_name)
            # Chỉ nhận skill nếu thuộc Canonical Taxonomy hoặc category != OTHER
            if canonical and (skill_normalizer.is_known_skill(raw_name) or str(category).upper() != "OTHER"):
                if js.is_required:
                    req_skills.append(canonical)
                else:
                    pref_skills.append(canonical)

        return JobMatchInputDTO(

            id=job.id,
            title=job.title,
            company_name=job.company_name,
            location=job.location,
            normalized_location=job.normalized_location,
            work_mode=job.work_mode,
            level=job.level,
            min_salary=job.min_salary,
            max_salary=job.max_salary,
            salary_currency=job.salary_currency,
            is_salary_negotiable=job.is_salary_negotiable,
            description=job.description,
            requirements_summary=job.requirements_summary,
            required_skills=req_skills,
            preferred_skills=pref_skills,
            embedding=job.embedding,
        )

    @classmethod
    async def get_candidate_or_raise(
        cls,
        session: AsyncSession,
        candidate_id: Optional[uuid.UUID] = None,
        user_id: Optional[uuid.UUID] = None,
    ) -> Candidate:
        """Lấy hồ sơ ứng viên active từ DB (ưu tiên candidate_id -> user_id -> fallback get_profile)."""
        candidate = None
        if candidate_id:
            candidate = await CandidateRepository.get_by_id(session, candidate_id)
        elif user_id:
            candidate = await CandidateRepository.get_profile_by_user(session, user_id)
        else:
            candidate = await CandidateRepository.get_profile(session)

        if not candidate:
            raise ValueError(
                "Không tìm thấy hồ sơ ứng viên. Vui lòng hoàn thiện hồ sơ hoặc tải lên CV trước."
            )
        return candidate

    @classmethod
    def _build_candidate_snapshot(cls, cand_dto: CandidateProfileDTO) -> dict:
        min_sal = cand_dto.preferences.get("minimum_salary") if cand_dto.preferences else None
        if isinstance(min_sal, dict):
            salary_curr = min_sal.get("currency") or cand_dto.preferences.get("currency", "VND")
            min_sal_val = min_sal.get("value")
        else:
            salary_curr = cand_dto.preferences.get("currency", "VND") if cand_dto.preferences else "VND"
            min_sal_val = min_sal

        return CandidateSnapshot(
            skills=cand_dto.skills,
            target_roles=cand_dto.target_roles,
            target_locations=cand_dto.target_locations,
            location=cand_dto.location,
            work_mode_preference=cand_dto.preferences.get("remote") if cand_dto.preferences else None,
            minimum_salary=min_sal_val,
            salary_currency=salary_curr,
            education_count=len(cand_dto.education),
            experience_count=len(cand_dto.experiences),
            project_count=len(cand_dto.projects),
        ).model_dump()

    @classmethod
    async def _build_match_record(
        cls,
        candidate_id: uuid.UUID,
        cand_dto: CandidateProfileDTO,
        cand_snapshot: dict,
        job: Job,
        *,
        include_explanation: bool,
    ) -> JobMatch:
        job_dto = cls.job_to_dto(job)
        score_res = calculate_match_score(candidate=cand_dto, job=job_dto)

        explanation_text: Optional[str] = None
        raw_exp_payload: Optional[dict] = None
        if include_explanation:
            explanation_text, raw_exp_payload = await explanation_service.generate_explanation(
                cand_dto, job_dto, score_res
            )

        job_snapshot = JobSnapshot(
            title=job_dto.title,
            company=job_dto.company_name,
            required_skills=job_dto.required_skills,
            preferred_skills=job_dto.preferred_skills,
            work_mode=job_dto.work_mode.value,
            level=job_dto.level.value,
            location=job_dto.location,
            min_salary=job_dto.min_salary,
            max_salary=job_dto.max_salary,
            salary_currency=job_dto.salary_currency,
            is_salary_negotiable=job_dto.is_salary_negotiable,
        ).model_dump()

        return JobMatch(
            candidate_id=candidate_id,
            job_id=job.id,
            score=score_res.score,
            eligibility=score_res.eligibility,
            eligibility_reasons=score_res.eligibility_reasons,
            recommendation=score_res.recommendation,
            is_passed_hard_filters=(score_res.eligibility != Eligibility.BLOCKED),
            hard_filter_results=[f.model_dump() for f in score_res.hard_filter_results],
            matched_skills=score_res.skill_match.matched_required,
            missing_required_skills=score_res.skill_match.missing_required,
            missing_preferred_skills=score_res.skill_match.missing_preferred,
            signals=[s.model_dump() for s in score_res.signals],
            warnings=score_res.warnings,
            explanation=explanation_text,
            raw_explanation_payload=raw_exp_payload,
            scoring_version=score_res.scoring_version,
            taxonomy_version=score_res.taxonomy_version,
            candidate_snapshot=cand_snapshot,
            job_snapshot=job_snapshot,
        )

    @classmethod
    async def calculate_match_for_job(
        cls,
        session: AsyncSession,
        job_id: uuid.UUID,
        candidate_id: Optional[uuid.UUID] = None,
        user_id: Optional[uuid.UUID] = None,
        force_refresh: bool = False,
    ) -> JobMatch:
        """
        Tính toán và lưu trữ kết quả phân tích match cho 1 tin tuyển dụng.
        Nếu đã tồn tại và không yêu cầu force_refresh, trả về bản ghi cached
        (và sinh giải thích on-demand nếu bản ghi batch chưa có explanation).
        """
        candidate = await cls.get_candidate_or_raise(session, candidate_id=candidate_id, user_id=user_id)

        # Kiểm tra cache
        existing: Optional[JobMatch] = None
        if not force_refresh:
            existing = await match_repository.get_match_by_job_id(
                session, candidate.id, job_id
            )
            if existing and existing.explanation is not None:
                return existing

        # Lấy chi tiết Job từ DB
        stmt = (
            select(Job)
            .where(Job.id == job_id)
            .options(
                selectinload(Job.skills).selectinload(JobSkill.skill),
                selectinload(Job.raw_job),
            )
        )
        result = await session.execute(stmt)
        job = result.scalars().first()

        if not job:
            raise ValueError(f"Không tìm thấy tin tuyển dụng với ID {job_id}")

        cand_dto = cls.candidate_to_dto(candidate)
        if existing is not None:
            job_dto = cls.job_to_dto(job)
            score_res = calculate_match_score(candidate=cand_dto, job=job_dto)
            explanation_text, raw_exp_payload = await explanation_service.generate_explanation(
                cand_dto, job_dto, score_res
            )
            existing.explanation = explanation_text
            existing.raw_explanation_payload = raw_exp_payload
            await session.commit()
            await session.refresh(existing)
            return existing

        cand_snapshot = cls._build_candidate_snapshot(cand_dto)
        match_obj = await cls._build_match_record(
            candidate.id, cand_dto, cand_snapshot, job, include_explanation=True
        )
        return await match_repository.upsert_match(session, match_obj)

    @classmethod
    async def batch_calculate_all(
        cls,
        session: AsyncSession,
        candidate_id: Optional[uuid.UUID] = None,
        user_id: Optional[uuid.UUID] = None,
        batch_size: int = 50,
    ) -> int:
        """
        Tính toán match hàng loạt cho tất cả các tin tuyển dụng đang ACTIVE theo từng lô.
        - Bắt buộc có candidate_id hoặc user_id (không rơi về hồ sơ mặc định).
        - Nạp trước Candidate 1 lần và nạp Jobs theo batch với selectinload (loại bỏ N+1).
        - Không gọi LLM explanation trong vòng lặp batch (sinh on-demand khi mở chi tiết).
        """
        if candidate_id is None and user_id is None:
            raise ValueError("Cần chỉ định user_id hoặc candidate_id khi chạy tính toán hàng loạt.")

        candidate = await cls.get_candidate_or_raise(session, candidate_id=candidate_id, user_id=user_id)
        cand_dto = cls.candidate_to_dto(candidate)
        cand_snapshot = cls._build_candidate_snapshot(cand_dto)

        total_processed = 0
        offset = 0

        while True:
            stmt = (
                select(Job)
                .where(Job.status == JobStatusEnum.ACTIVE)
                .options(
                    selectinload(Job.skills).selectinload(JobSkill.skill),
                    selectinload(Job.raw_job),
                )
                .order_by(Job.id.asc())
                .offset(offset)
                .limit(batch_size)
            )
            result = await session.execute(stmt)
            jobs_batch = result.scalars().all()
            if not jobs_batch:
                break

            match_records: List[JobMatch] = []
            for job in jobs_batch:
                try:
                    record = await cls._build_match_record(
                        candidate.id,
                        cand_dto,
                        cand_snapshot,
                        job,
                        include_explanation=False,
                    )
                    match_records.append(record)
                except Exception as e:
                    logger.error(f"Error calculating match for job {job.id}: {e}")

            if match_records:
                total_processed += await match_repository.bulk_upsert_matches(
                    session, match_records
                )

            if len(jobs_batch) < batch_size:
                break
            offset += batch_size

        return total_processed

    @classmethod
    async def get_top_recommendations(
        cls,
        session: AsyncSession,
        candidate_id: Optional[uuid.UUID] = None,
        user_id: Optional[uuid.UUID] = None,
        limit: int = 10,
        min_score: float = 60.0,
    ) -> List[JobMatch]:
        candidate = await cls.get_candidate_or_raise(session, candidate_id=candidate_id, user_id=user_id)
        return await match_repository.get_top_recommendations(
            session, candidate.id, limit=limit, min_score=min_score
        )

    @classmethod
    async def list_matches(
        cls,
        session: AsyncSession,
        candidate_id: Optional[uuid.UUID] = None,
        user_id: Optional[uuid.UUID] = None,
        min_score: Optional[float] = None,
        eligibility: Optional[Eligibility] = None,
        recommendation: Optional[RecommendationCategory] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Tuple[List[JobMatch], int]:
        candidate = await cls.get_candidate_or_raise(session, candidate_id=candidate_id, user_id=user_id)
        return await match_repository.list_matches(
            session,
            candidate.id,
            min_score=min_score,
            eligibility=eligibility,
            recommendation=recommendation,
            page=page,
            page_size=page_size,
        )


job_match_service = JobMatchService()
