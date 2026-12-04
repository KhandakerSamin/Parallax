"""A user's saved similarity reports.

  POST   /reports        save a result the AI service signed (direct PDF uploads)
  GET    /reports        newest first, summaries only
  GET    /reports/{id}   one report with its full result
  GET    /reports/{id}/pdf   the same report as a downloadable PDF
  DELETE /reports/{id}   the owner only, and only before a reviewer has decided
  PUT    /reports/{id}/review   a reviewer's decision: pending, cleared or follow_up

  GET    /reviews        reviewers: every user's reports, undecided first

Students see only their own reports; reviewers and admins see all of them. A
report someone may not see answers 404, so its existence is not revealed. The
similarity score never decides anything: a reviewer records the decision.
"""

from typing import Any, Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, DbSession
from app.core.config import get_settings
from app.core.errors import ApiError
from app.schemas.auth import ErrorResponse
from app.schemas.reports import ReportListResponse, ReportResponse, ReportSummary, ReviewRequest
from app.services import analysis, report_pdf
from app.services import reports as report_service

router = APIRouter(prefix="/reports", tags=["reports"])

NOT_FOUND = "This report does not exist or was deleted."


class SaveReportRequest(BaseModel):
    result: dict[str, Any]
    signature: str = Field(..., max_length=2000)
    source_kind: Literal["pdf", "text"] = Field("pdf", alias="sourceKind")
    source_name: str = Field("report.pdf", alias="sourceName", min_length=1, max_length=300)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=ReportResponse,
    responses={400: {"model": ErrorResponse}, 401: {"model": ErrorResponse}},
)
def save_report(body: SaveReportRequest, user: CurrentUser, db: DbSession) -> ReportResponse:
    """Save a result the browser got straight from the AI service, after checking its signature."""
    result = {k: v for k, v in body.result.items() if k != "signature"}
    if not analysis.verify_result(result, body.signature, user.id):
        raise ApiError(400, "This result could not be verified. Please run the analysis again.")
    report = report_service.save_report(db, user, result, source_kind=body.source_kind, source_name=body.source_name)
    return ReportResponse(report=ReportSummary.model_validate(report), result=report.result)


@router.get("", response_model=ReportListResponse, responses={401: {"model": ErrorResponse}})
def list_reports(user: CurrentUser, db: DbSession, limit: int = 50) -> ReportListResponse:
    rows = report_service.list_reports(db, user, limit=max(1, min(limit, 100)))
    return ReportListResponse(reports=[ReportSummary.model_validate(r) for r in rows])


@router.get(
    "/{report_id}",
    response_model=ReportResponse,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_report(report_id: str, user: CurrentUser, db: DbSession) -> ReportResponse:
    report = report_service.get_report(db, user, report_id)
    if report is None:
        raise ApiError(404, NOT_FOUND)
    return ReportResponse(report=ReportSummary.model_validate(report), result=report.result)


@router.get(
    "/{report_id}/pdf",
    response_class=Response,
    responses={
        200: {"content": {"application/pdf": {}}, "description": "The report as an A4 PDF"},
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)
def download_report_pdf(report_id: str, user: CurrentUser, db: DbSession) -> Response:
    """The saved report as a PDF. Same access as the report page: the owner, or a reviewer."""
    report = report_service.get_report(db, user, report_id)
    if report is None:
        raise ApiError(404, NOT_FOUND)
    owner = report.user
    context = report_pdf.ReportContext(
        report_id=report.id,
        title=report.title,
        source_kind=report.source_kind,
        created_at=report.created_at,
        owner_name=owner.name if owner else "Unknown",
        owner_university_id=owner.university_id if owner else "",
        owner_department=owner.department if owner else "",
        owner_role=owner.role.value if owner else "student",
        review_status=report.review_status,
        review_note=report.review_note,
        reviewer_name=report.reviewer_name,
        reviewed_at=report.reviewed_at,
        result=report.result,
        report_url=f"{get_settings().public_url.rstrip('/')}/dashboard/reports/{report.id}",
    )
    return Response(
        content=report_pdf.render(context),
        media_type="application/pdf",
        headers={
            "Content-Disposition": report_pdf.content_disposition(report.title, report.created_at),
            "Cache-Control": "private, no-store",
        },
    )


@router.delete(
    "/{report_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
)
def delete_report(report_id: str, user: CurrentUser, db: DbSession) -> Response:
    report = report_service.own_report(db, user, report_id)
    if report is None:
        raise ApiError(404, NOT_FOUND)
    if report.review_status != "pending":
        raise ApiError(409, "A reviewer has already decided on this report, so it can't be deleted.")
    report_service.delete_report(db, report)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put(
    "/{report_id}/review",
    response_model=ReportResponse,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def review_report(report_id: str, body: ReviewRequest, user: CurrentUser, db: DbSession) -> ReportResponse:
    if not report_service.is_reviewer(user):
        raise ApiError(403, "Only reviewers can record a review decision.")
    report = report_service.get_report(db, user, report_id)
    if report is None:
        raise ApiError(404, NOT_FOUND)
    if report.user_id == user.id:
        raise ApiError(403, "You can't review your own report. Another reviewer has to decide on it.")
    report = report_service.record_review(db, report, user, body.status, body.note)
    return ReportResponse(report=ReportSummary.model_validate(report), result=report.result)


reviews_router = APIRouter(prefix="/reviews", tags=["reports"])


@reviews_router.get(
    "", response_model=ReportListResponse, responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}}
)
def list_for_review(
    user: CurrentUser,
    db: DbSession,
    status: Literal["pending", "cleared", "follow_up"] | None = None,
    level: Literal["low", "moderate", "high"] | None = None,
    limit: int = 100,
) -> ReportListResponse:
    """Reviewers: every user's reports, undecided first, then the most similar."""
    if not report_service.is_reviewer(user):
        raise ApiError(403, "Only reviewers can see the review queue.")
    rows = report_service.review_queue(db, status=status, level=level, limit=max(1, min(limit, 200)))
    return ReportListResponse(reports=[ReportSummary.model_validate(r) for r in rows])
