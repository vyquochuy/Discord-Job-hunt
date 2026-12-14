import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.database import get_db
from app.core.limiter import limiter
from app.core.security import get_authenticated_user_or_internal
from app.models.user import User
from app.schemas.match import (
    BatchCalculateResponse,
    JobMatchDetailResponse,
    JobMatchResponse,
    MatchListResponse,
    TopRecommendationItem,
)
from app.services.matching.match_queue import enqueue_batch_match, get_batch_task_status
from app.services.matching.match_service import job_match_service
from app.services.matching.models import Eligibility, RecommendationCategory

router = APIRouter()


@router.get("", response_model=MatchListResponse)
async def list_matches(
    min_score: Optional[float] = Query(None, ge=0.0, le=100.0, description="Lọc theo điểm số tối thiểu"),
    eligibility: Optional[Eligibility] = Query(None, description="Lọc theo tư cách: ELIGIBLE, BLOCKED, UNCERTAIN"),
    recommendation: Optional[RecommendationCategory] = Query(None, description="Lọc theo phân loại khuyến nghị"),
    page: int = Query(1, ge=1, description="Số trang (bắt đầu từ 1)"),
    page_size: int = Query(20, ge=1, le=100, description="Số lượng bản ghi mỗi trang"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_authenticated_user_or_internal),
):
    """
    Lấy danh sách các tin tuyển dụng đã được phân tích mức độ phù hợp cho hồ sơ của người dùng hiện tại.
    """
    try:
        items, total = await job_match_service.list_matches(
            db,
            user_id=current_user.id,
            min_score=min_score,
            eligibility=eligibility,
            recommendation=recommendation,
            page=page,
            page_size=page_size,
        )
        return MatchListResponse(
            items=[JobMatchResponse.model_validate(m) for m in items],
            total=total,
            page=page,
            page_size=page_size,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.get("/recommendations/top", response_model=List[TopRecommendationItem])
async def get_top_recommendations(
    limit: int = Query(10, ge=1, le=50, description="Số lượng gợi ý tối đa"),
    min_score: float = Query(60.0, ge=0.0, le=100.0, description="Điểm số tối thiểu"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_authenticated_user_or_internal),
):
    """
    Lấy danh sách các công việc được đề xuất hàng đầu (Top Recommendations) cho người dùng hiện tại.
    Loại bỏ các công việc bị BLOCKED bởi Hard Filters.
    """
    try:
        matches = await job_match_service.get_top_recommendations(
            db, user_id=current_user.id, limit=limit, min_score=min_score
        )

        results: List[TopRecommendationItem] = []
        for m in matches:
            if m.job:
                results.append(
                    TopRecommendationItem(
                        job_id=m.job.id,
                        title=m.job.title,
                        company_name=m.job.company_name,
                        location=m.job.normalized_location or m.job.location,
                        work_mode=m.job.work_mode,
                        level=m.job.level,
                        min_salary=m.job.min_salary,
                        max_salary=m.job.max_salary,
                        salary_currency=m.job.salary_currency,
                        score=m.score,
                        eligibility=m.eligibility,
                        recommendation=m.recommendation,
                        matched_skills=m.matched_skills or [],
                        missing_required_skills=m.missing_required_skills or [],
                        source=m.job.source,
                        source_url=m.job.source_url,
                        posted_at=m.job.posted_at,
                    )
                )

        return results
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.get("/calculate-all/{task_id}", response_model=BatchCalculateResponse)
async def get_calculate_all_status(
    task_id: str,
    current_user: User = Depends(get_authenticated_user_or_internal),
):
    """Kiểm tra trạng thái tác vụ tính toán độ phù hợp hàng loạt theo task_id."""
    task_data = await get_batch_task_status(task_id)
    if not task_data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy tác vụ với task_id '{task_id}'.",
        )

    if not current_user.is_superuser and task_data.get("user_id") != str(current_user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Không có quyền xem trạng thái tác vụ của người dùng khác.",
        )

    status_val = task_data.get("status", "queued")
    total_jobs = int(task_data.get("total_jobs") or 0)
    if status_val == "completed":
        message = f"Đã hoàn thành tính toán độ phù hợp cho {total_jobs} tin tuyển dụng."
    elif status_val == "failed":
        message = "Tác vụ tính toán độ phù hợp thất bại."
    elif status_val == "processing":
        message = "Đang tính toán độ phù hợp cho các tin tuyển dụng..."
    else:
        message = "Tác vụ đang nằm trong hàng đợi xử lý."

    return BatchCalculateResponse(
        task_id=task_id,
        status=status_val,
        total_jobs=total_jobs,
        message=message,
        error=task_data.get("error"),
    )


@router.get("/{job_id}", response_model=JobMatchDetailResponse)
async def get_job_match(
    job_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_authenticated_user_or_internal),
):
    """
    Lấy kết quả chi tiết phân tích match của 1 tin tuyển dụng cho người dùng hiện tại
    (bao gồm 7 signals, hard filters và AI explanation).
    Nếu chưa từng tính toán, hệ thống sẽ tự động tính toán và lưu lại theo hồ sơ của người dùng.
    """
    try:
        match_obj = await job_match_service.calculate_match_for_job(
            db, job_id, user_id=current_user.id, force_refresh=False
        )
        return JobMatchDetailResponse.model_validate(match_obj)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e


@router.post("/calculate/{job_id}", response_model=JobMatchDetailResponse)
@limiter.limit("20/minute")
async def calculate_match(
    request: Request,
    job_id: uuid.UUID,
    force_refresh: bool = Query(True, description="Bắt buộc tính toán lại, bỏ qua cache"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_authenticated_user_or_internal),
):
    """
    Kích hoạt tính toán phân tích độ phù hợp cho một tin tuyển dụng theo hồ sơ của người dùng hiện tại.
    """
    try:
        match_obj = await job_match_service.calculate_match_for_job(
            db, job_id, user_id=current_user.id, force_refresh=force_refresh
        )
        return JobMatchDetailResponse.model_validate(match_obj)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e


@router.post(
    "/calculate-all",
    response_model=BatchCalculateResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
@limiter.limit("2/minute")
async def calculate_all_matches(
    request: Request,
    candidate_id: Optional[uuid.UUID] = Query(
        None, description="Chỉ định candidate_id tường minh (chỉ dành cho admin)"
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_authenticated_user_or_internal),
):
    """
    Đẩy tác vụ tính toán độ phù hợp cho toàn bộ các tin tuyển dụng đang ACTIVE vào hàng đợi nền.
    Bắt buộc gắn với user_id của current_user (hoặc candidate_id tường minh nếu là admin).
    """
    if candidate_id is not None and not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ quản trị viên mới có quyền chỉ định candidate_id.",
        )

    try:
        if candidate_id is not None:
            candidate = await job_match_service.get_candidate_or_raise(db, candidate_id=candidate_id)
            target_user_id = candidate.user_id or current_user.id
        else:
            candidate = await job_match_service.get_candidate_or_raise(db, user_id=current_user.id)
            target_user_id = current_user.id

        bind = db.get_bind()
        session_factory = (
            async_sessionmaker(
                bind=AsyncEngine(bind),
                class_=AsyncSession,
                expire_on_commit=False,
            )
            if bind is not None
            else None
        )
        task_id = await enqueue_batch_match(
            candidate_id=candidate.id,
            user_id=target_user_id,
            session_factory=session_factory,
        )
        return BatchCalculateResponse(
            task_id=task_id,
            status="queued",
            total_jobs=0,
            message="Đã đưa tác vụ tính toán độ phù hợp vào hàng đợi xử lý nền.",
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
