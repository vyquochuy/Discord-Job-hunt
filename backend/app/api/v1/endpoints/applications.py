import logging
import uuid
from typing import List

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.limiter import limiter
from app.core.security import (
    get_authenticated_user_or_internal,
    get_candidate_for_current_user,
)
from app.models.user import User
from app.schemas.resume import (
    ApplicationLogResponse,
    ApplicationNotesUpdateRequest,
    ApplicationStatusUpdateRequest,
    ApplicationSubmitRequest,
)
from app.services.tailoring.application_service import application_service

logger = logging.getLogger("applications")
router = APIRouter()


@router.post("/apply/{job_id}", response_model=ApplicationLogResponse)
@limiter.limit("10/minute")
async def submit_job_application(
    request: Request,
    job_id: uuid.UUID,
    payload: ApplicationSubmitRequest = Body(default_factory=ApplicationSubmitRequest),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_authenticated_user_or_internal),
):
    """
    Nộp hồ sơ ứng tuyển cho công việc cho người dùng hiện tại:
    - Tự động chuẩn bị Tailored Resume và Cover Letter nếu chưa có.
    - Gửi email kèm file PDF CV (hoặc lưu Draft nếu simulate_only=True).
    - Cập nhật nhật ký ApplicationLog và chuyển trạng thái tin sang APPLIED.
    """
    try:
        cand = await get_candidate_for_current_user(db, _user)
        app_log = await application_service.submit_application(
            session=db,
            job_id=job_id,
            candidate_id=cand.id,
            channel=payload.channel,
            recipient_email=payload.recipient_email,
            subject=payload.subject,
            body=payload.body,
            simulate_only=payload.simulate_only,
        )
        return app_log
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        ) from e
    except Exception as exc:
        logger.exception("Application submission failed for job_id=%s", job_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal server error occurred while submitting application.",
        ) from exc


@router.get("", response_model=List[ApplicationLogResponse])
async def list_applications(
    all_users: bool = Query(False, description="Dành cho Quản trị viên xem toàn bộ đơn của mọi người"),
    page: int = Query(1, ge=1, description="Số trang"),
    page_size: int = Query(20, ge=1, le=100, description="Kích thước trang"),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_authenticated_user_or_internal),
):
    """
    Lấy danh sách các đơn ứng tuyển đã nộp/chuẩn bị của người dùng hiện tại.
    """
    cand = await get_candidate_for_current_user(db, _user)
    filter_cand_id = None if (_user.is_superuser and all_users) else cand.id
    items, total = await application_service.list_applications(
        session=db,
        candidate_id=filter_cand_id,
        page=page,
        page_size=page_size,
    )
    return items


@router.get("/{id}", response_model=ApplicationLogResponse)
async def get_application_detail(
    id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_authenticated_user_or_internal),
):
    """
    Lấy thông tin chi tiết của một đơn ứng tuyển (có kiểm tra quyền sở hữu).
    """
    cand = await get_candidate_for_current_user(db, _user)
    app_log = await application_service.get_application_by_id(
        db, id, candidate_id=cand.id if not _user.is_superuser else None
    )
    if not app_log:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Application with ID {id} not found",
        )
    return app_log


@router.patch("/{id}/status", response_model=ApplicationLogResponse)
async def update_application_status(
    id: uuid.UUID,
    payload: ApplicationStatusUpdateRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_authenticated_user_or_internal),
):
    """
    Cập nhật trạng thái đơn ứng tuyển (DRAFT, READY, SENT, INTERVIEW, OFFER, REJECTED)
    (có kiểm tra quyền sở hữu).
    """
    cand = await get_candidate_for_current_user(db, _user)
    app_log = await application_service.update_application_status(
        session=db,
        app_id=id,
        new_status=payload.status,
        error_message=payload.error_message,
        candidate_id=cand.id if not _user.is_superuser else None,
    )
    if not app_log:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Application with ID {id} not found",
        )
    return app_log


@router.patch("/{id}/notes", response_model=ApplicationLogResponse)
async def update_application_notes(
    id: uuid.UUID,
    payload: ApplicationNotesUpdateRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_authenticated_user_or_internal),
):
    """
    Lưu ghi chú phỏng vấn cho một đơn ứng tuyển (có kiểm tra quyền sở hữu).
    Không thay đổi trạng thái hay trạng thái gửi đơn.
    """
    cand = await get_candidate_for_current_user(db, _user)
    app_log = await application_service.update_application_notes(
        session=db,
        app_id=id,
        notes=payload.notes,
        candidate_id=cand.id if not _user.is_superuser else None,
    )
    if not app_log:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Application with ID {id} not found",
        )
    return app_log
