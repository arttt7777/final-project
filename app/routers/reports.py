"""HTTP-слой отчётов по загрузке (расширение)."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Path, Query, Response, status

from app.api.deps import CurrentUser, ReportServiceDep
from app.schemas import (
    UtilizationPeriodRequest,
    UtilizationPreview,
    UtilizationReportList,
    UtilizationReportOut,
)

router = APIRouter(prefix="/utilization-reports", tags=["reports"])

ReportId = Annotated[int, Path(ge=1)]


@router.get("/preview", response_model=UtilizationPreview, operation_id="previewUtilization")
async def preview_utilization(
    _: CurrentUser,
    service: ReportServiceDep,
    date_from: Annotated[date, Query()],
    date_to: Annotated[date, Query()],
) -> UtilizationPreview:
    return await service.preview(date_from, date_to)


@router.get("", response_model=UtilizationReportList, operation_id="listUtilizationReports")
async def list_reports(
    _: CurrentUser,
    service: ReportServiceDep,
    limit: Annotated[int, Query(ge=1)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> UtilizationReportList:
    return await service.list(limit=limit, offset=offset)


@router.post(
    "",
    response_model=UtilizationReportOut,
    status_code=status.HTTP_201_CREATED,
    operation_id="createUtilizationReport",
)
async def create_report(
    body: UtilizationPeriodRequest,
    actor: CurrentUser,
    service: ReportServiceDep,
    response: Response,
) -> UtilizationReportOut:
    report = await service.create(actor, body.date_from, body.date_to)
    response.headers["Location"] = f"/api/v1/utilization-reports/{report.id}"
    return report


@router.get(
    "/{report_id}", response_model=UtilizationReportOut, operation_id="getUtilizationReport"
)
async def get_report(
    report_id: ReportId, _: CurrentUser, service: ReportServiceDep
) -> UtilizationReportOut:
    return await service.get(report_id)


@router.post(
    "/{report_id}/approve",
    response_model=UtilizationReportOut,
    operation_id="approveUtilizationReport",
)
async def approve_report(
    report_id: ReportId, actor: CurrentUser, service: ReportServiceDep
) -> UtilizationReportOut:
    return await service.approve(actor, report_id)


@router.delete(
    "/{report_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteUtilizationReport",
)
async def delete_report(
    report_id: ReportId, actor: CurrentUser, service: ReportServiceDep
) -> Response:
    await service.delete(actor, report_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
