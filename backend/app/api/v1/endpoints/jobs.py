import asyncio
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.limiter import limiter
from app.core.security import get_authenticated_user_or_internal, verify_admin_access
from app.models.job import (
    Job,
    JobLevelEnum,
    JobSkill,
    JobStatusEnum,
    RawJob,
    Skill,
    WorkModeEnum,
)
from app.models.user import User
from app.schemas.job import (
    JobDetailResponse,
    JobFiltersResponse,
    JobListResponse,
    JobResponse,
    ManualJobIngestRequest,
    ManualJobIngestResponse,
    SkillTaxonomyResponse,
)
from app.schemas.saved_job import SavedJobCreate
from app.services.collectors.careerlink_adapter import CareerLinkJobCollector
from app.services.collectors.growupwork_adapter import GrowUpWorkJobCollector
from app.services.collectors.itnavi_adapter import ITNaviJobCollector
from app.services.collectors.itviec_adapter import ITViecJobCollector
from app.services.collectors.mock_adapter import MockJobCollector
from app.services.collectors.remotive_adapter import RemotiveJobCollector
from app.services.collectors.saramin_adapter import SaraminJobCollector
from app.services.collectors.topcv_adapter import TopCVJobCollector
from app.services.collectors.upwork_adapter import UpworkJobCollector
from app.services.collectors.vietnamworks_adapter import VietnamWorksJobCollector
from app.services.ingestion_pipeline import ingestion_pipeline
from app.services.job_filters import get_job_filters
from app.services.manual_ingestion_service import manual_ingestion_service
from app.services.saved_job_service import saved_job_service

router = APIRouter()

# Lightweight in-memory tracker for background daily-batch runs
_SCAN_RUNS: Dict[str, Dict[str, Any]] = {}


@router.get("", response_model=JobListResponse)
async def list_jobs(
    keyword: Optional[str] = Query(None, description="Tìm kiếm theo tiêu đề, công ty hoặc mô tả"),
    work_mode: Optional[WorkModeEnum] = Query(None, description="Hình thức làm việc: ONSITE, HYBRID, REMOTE"),
    level: Optional[JobLevelEnum] = Query(None, description="Cấp bậc: INTERN, FRESHER, JUNIOR, MID, SENIOR, LEAD"),
    location: Optional[str] = Query(None, description="Địa điểm (ví dụ: 'Ho Chi Minh City', 'Hanoi')"),
    source: Optional[str] = Query(None, description="Nguồn tin tuyển dụng: topcv, itviec, careerlink, remotive, mock"),
    page: int = Query(1, ge=1, description="Số trang (bắt đầu từ 1)"),
    page_size: int = Query(20, ge=1, le=100, description="Số lượng job mỗi trang"),
    db: AsyncSession = Depends(get_db),
):
    """
    Lấy danh sách các tin tuyển dụng đã chuẩn hóa (có hỗ trợ tìm kiếm và lọc).
    """
    query = select(Job).options(selectinload(Job.raw_job)).where(Job.status == JobStatusEnum.ACTIVE)

    if source:
        src = source.strip().lower()
        if src == "other":
            query = query.join(Job.raw_job).where(
                ~RawJob.source.in_([
                    "topcv", "itviec", "careerlink", "remotive",
                    "saramin", "topdev", "itnavi", "growupwork", "vietnamworks", "upwork",
                    "mock", "manual"
                ])
            )
        else:
            query = query.join(Job.raw_job).where(RawJob.source == src)


    if keyword:
        pattern = f"%{keyword.strip()}%"
        query = query.where(
            or_(
                Job.title.ilike(pattern),
                Job.company_name.ilike(pattern),
                Job.normalized_title.ilike(pattern),
                Job.description.ilike(pattern),
            )
        )

    if work_mode:
        query = query.where(Job.work_mode == work_mode)

    if level:
        query = query.where(Job.level == level)

    if location:
        query = query.where(Job.normalized_location == location.strip())

    # Đếm tổng số bản ghi
    count_query = select(func.count()).select_from(query.subquery())
    total_res = await db.execute(count_query)
    total = total_res.scalar() or 0

    # Phân trang và sắp xếp mới nhất
    offset = (page - 1) * page_size
    query = query.order_by(Job.created_at.desc(), Job.id.desc()).offset(offset).limit(page_size)

    result = await db.execute(query)
    jobs = result.scalars().all()

    return JobListResponse(
        items=[JobResponse.model_validate(j) for j in jobs],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/filters", response_model=JobFiltersResponse)
async def list_job_filters(db: AsyncSession = Depends(get_db)):
    return await get_job_filters(db)


@router.get("/saved", response_model=List[dict])
async def list_saved_jobs(
    current_user: User = Depends(get_authenticated_user_or_internal),
    db: AsyncSession = Depends(get_db),
):
    """
    Lấy danh sách các tin tuyển dụng đã lưu (Saved / Bookmarked) của người dùng đang đăng nhập.
    """
    return await saved_job_service.list_saved_jobs(session=db, user_id=current_user.id)


@router.post("/{job_id}/save")
async def save_job(
    job_id: uuid.UUID,
    payload: Optional[SavedJobCreate] = None,
    current_user: User = Depends(get_authenticated_user_or_internal),
    db: AsyncSession = Depends(get_db),
):
    """
    Lưu / Bookmark một tin tuyển dụng vào danh sách theo dõi của người dùng.
    """
    return await saved_job_service.save_job(
        session=db,
        user_id=current_user.id,
        job_id=job_id,
        payload=payload,
    )


@router.delete("/{job_id}/save")
async def unsave_job(
    job_id: uuid.UUID,
    current_user: User = Depends(get_authenticated_user_or_internal),
    db: AsyncSession = Depends(get_db),
):
    """
    Hủy lưu (Unsave / Remove Bookmark) một tin tuyển dụng.
    """
    return await saved_job_service.unsave_job(
        session=db,
        user_id=current_user.id,
        job_id=job_id,
    )


@router.post("/ingest-manual", response_model=ManualJobIngestResponse)
@limiter.limit("5/minute")
async def ingest_manual_job(
    request: Request,
    payload: ManualJobIngestRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_authenticated_user_or_internal),
):
    """
    Nạp tin tuyển dụng thủ công từ Văn bản thô (Facebook/Zalo/Email) hoặc URL trực tiếp.
    Chuẩn hóa tự động, kiểm tra trùng lặp 3 tầng, sinh embedding và tính điểm phù hợp 7 tín hiệu tức thì.
    """
    return await manual_ingestion_service.ingest(db=db, payload=payload, user_id=_user.id)
 
 
@router.get("/{job_id}", response_model=JobDetailResponse)
async def get_job_detail(
    job_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """
    Lấy chi tiết một tin tuyển dụng cùng các kỹ năng yêu cầu và thông tin dữ liệu thô (Công khai).
    """
    stmt = (
        select(Job)
        .where(Job.id == job_id)
        .options(
            selectinload(Job.skills).selectinload(JobSkill.skill),
            selectinload(Job.raw_job),
        )
    )
    result = await db.execute(stmt)
    job = result.scalars().first()

    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job with ID {job_id} not found",
        )

    return JobDetailResponse.model_validate(job)


@router.post("/collect")
async def trigger_collection(
    source: str = Query("mock", description="Nguồn thu thập: 'mock', 'remotive', 'itviec', 'careerlink', 'topcv'"),
    limit: int = Query(5, ge=1, le=50, description="Số lượng tin tối đa thu thập (bỏ qua khi full_scan=true)"),
    full_scan: bool = Query(
        False,
        description="Quét toàn bộ job còn hiệu lực mà nguồn có (không giới hạn limit)",
    ),
    db: AsyncSession = Depends(get_db),
    _auth: bool = Depends(verify_admin_access),
):
    """
    Kích hoạt thu thập và chuẩn hóa tin tuyển dụng thủ công theo yêu cầu (Yêu cầu quyền Quản trị).
    """
    collectors_map = {
        "mock": MockJobCollector(),
        "remotive": RemotiveJobCollector(),
        "itviec": ITViecJobCollector(),
        "careerlink": CareerLinkJobCollector(),
        "topcv": TopCVJobCollector(),
        "saramin": SaraminJobCollector(),
        "itnavi": ITNaviJobCollector(),
        "growupwork": GrowUpWorkJobCollector(),
        "vietnamworks": VietnamWorksJobCollector(),
        "upwork": UpworkJobCollector(),
    }

    if source not in collectors_map:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid source '{source}'. Available sources: {list(collectors_map.keys())}",
        )

    collector = collectors_map[source]
    try:
        stats = await ingestion_pipeline.run(collector, db, limit=limit, full_scan=full_scan)
    except RuntimeError as exc:
        if source == "topcv" and str(exc).startswith("TopCV BLOCKED:"):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="TopCV blocked automated access; import JD text manually",
            ) from exc
        raise
    # Bảo trì: chuyển các job đã quá hạn trong DB sang EXPIRED
    expired_total = await ingestion_pipeline.expire_outdated_jobs(db)

    return {
        "status": "success",
        "source": source,
        "report": {
            "total_fetched": stats.total_fetched,
            "created": stats.created,
            "unchanged": stats.unchanged,
            "duplicates_detected": stats.duplicates_detected,
            "errors": stats.errors,
            "details_enriched": stats.details_enriched,
            "details_failed": stats.details_failed,
            "details_skipped": stats.details_skipped,
            "expired_marked": stats.expired_marked,
            "expired_total": expired_total,
            "full_scan": full_scan,
        },
    }


@router.post("/daily-batch")
async def trigger_daily_batch(
    limit_per_source: int = Query(50, ge=1, le=500, description="Số lượng tin tối đa mỗi nguồn cho custom/legacy scan"),
    scan_mode: Optional[str] = Query(None, description="quick | standard | full | custom"),
    background: bool = Query(False, description="Chạy nền trả về 202 Accepted + run_id để tránh timeout proxy"),
    db: AsyncSession = Depends(get_db),
    _auth: bool = Depends(verify_admin_access),
):
    """
    Kích hoạt toàn bộ chu kỳ Daily Autonomous Job Scan & Intelligence (Yêu cầu quyền Quản trị):
    Sync Context -> Sync Taxonomy -> Ingest Jobs (0 LLM Cost) -> Match & Score -> Rank Top Recommendations.
    Hỗ trợ `background=true` trả về HTTP 202 kèm `run_id` để theo dõi qua `GET /api/v1/jobs/daily-batch/{run_id}`.
    """
    from app.services.daily_runner import daily_batch_runner

    if scan_mode and scan_mode.lower() not in {"quick", "standard", "full", "custom"}:
        raise HTTPException(status_code=422, detail="scan_mode must be quick, standard, full, or custom")

    if background:
        run_id = str(uuid.uuid4())
        _SCAN_RUNS[run_id] = {
            "run_id": run_id,
            "status": "RUNNING",
            "scan_mode": scan_mode or "legacy",
            "started_at": datetime.now(timezone.utc).isoformat(),
            "finished_at": None,
            "summary": None,
            "error": None,
        }

        async def _run_bg():
            try:
                summary = await daily_batch_runner.run_daily_batch(
                    session=None,
                    limit_per_source=limit_per_source,
                    scan_mode=scan_mode,
                )
                _SCAN_RUNS[run_id]["status"] = "COMPLETED"
                _SCAN_RUNS[run_id]["finished_at"] = datetime.now(timezone.utc).isoformat()
                _SCAN_RUNS[run_id]["summary"] = summary.model_dump(mode="json")
            except Exception as exc:
                _SCAN_RUNS[run_id]["status"] = "FAILED"
                _SCAN_RUNS[run_id]["finished_at"] = datetime.now(timezone.utc).isoformat()
                _SCAN_RUNS[run_id]["error"] = str(exc)

        asyncio.create_task(_run_bg())
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content=_SCAN_RUNS[run_id],
        )

    summary = await daily_batch_runner.run_daily_batch(
        session=db,
        limit_per_source=limit_per_source,
        scan_mode=scan_mode,
    )
    return summary


@router.get("/daily-batch/{run_id}")
async def get_daily_batch_status(
    run_id: str,
    _auth: bool = Depends(verify_admin_access),
):
    """Kiểm tra trạng thái một lượt chạy Daily Batch ở chế độ background."""
    run = _SCAN_RUNS.get(run_id)
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Scan run '{run_id}' not found")
    return run


@router.get("/taxonomy/skills", response_model=List[SkillTaxonomyResponse])
async def list_canonical_skills(
    db: AsyncSession = Depends(get_db),
):
    """
    Lấy danh mục các kỹ năng chuẩn hóa (Canonical Skills) và từ đồng nghĩa.
    """
    stmt = select(Skill).options(selectinload(Skill.aliases)).order_by(Skill.canonical_name.asc())
    result = await db.execute(stmt)
    skills = result.scalars().all()
    return [SkillTaxonomyResponse.model_validate(s) for s in skills]
