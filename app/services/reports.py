"""
Расширение «Отчёт по загрузке».

Сколько часов занята каждая переговорка за период. Отчёт можно посмотреть
на лету (preview) или сохранить снимок и утвердить его.

Правила:
- период — даты включительно в деловом часовом поясе, не длиннее 366 дней;
  нарушение — 422;
- на один период сохраняется один отчёт (409 UTILIZATION_REPORT_EXISTS):
  иначе в системе окажутся два «официальных» числа за одно и то же время;
- утвердить можно только черновик (409 REPORT_ALREADY_APPROVED);
- утверждённый отчёт нельзя удалить (409 REPORT_APPROVED): на него уже
  могли сослаться;
- сохранять, утверждать и удалять может только администратор, смотреть —
  любой сотрудник.
Уникальность периода держит ограничение базы; проверка в коде даёт
понятный ответ.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import (
    BusinessValidationError,
    ErrorItem,
    NotFoundError,
    ReportAlreadyApprovedError,
    ReportAlreadyExistsError,
    ReportApprovedError,
)
from app.models import ReportStatus, User, UtilizationReport, UtilizationReportRow
from app.repositories import ReportRepository, constraint_name
from app.schemas import (
    Pagination,
    UtilizationPreview,
    UtilizationReportList,
    UtilizationReportOut,
    UtilizationReportSummary,
    UtilizationRow,
)
from app.services.resources import require_admin

MAX_PERIOD_DAYS = 366
PERIOD_CONSTRAINT = "uq_reports_period"
_CENT = Decimal("0.01")


def _hours(value: float) -> Decimal:
    return Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP)


def _summary(report: UtilizationReport) -> dict:
    return {
        "id": report.id,
        "date_from": report.period_from,
        "date_to": report.period_to,
        "status": report.status.value,
        "created_by": report.created_by,
        "created_at": report.created_at,
        "approved_at": report.approved_at,
        "total_hours": float(report.total_hours),
    }


def _report_out(report: UtilizationReport) -> UtilizationReportOut:
    return UtilizationReportOut(
        **_summary(report),
        rows=[UtilizationRow.model_validate(row) for row in report.rows],
    )


class ReportService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.tz = ZoneInfo(settings.business_timezone)
        self.reports = ReportRepository(session)

    # ------------------------------------------------------------------

    def _window(self, date_from: date, date_to: date) -> tuple[datetime, datetime]:
        if date_to < date_from:
            raise BusinessValidationError(
                details=[ErrorItem("date_to", "business_rule", "Конец периода раньше начала")]
            )
        if (date_to - date_from).days + 1 > MAX_PERIOD_DAYS:
            raise BusinessValidationError(
                details=[
                    ErrorItem(
                        "date_to",
                        "business_rule",
                        f"Период не может быть длиннее {MAX_PERIOD_DAYS} дней",
                    )
                ]
            )
        # Даты включительно: [date_from 00:00, date_to+1 00:00) в деловом поясе.
        start = datetime.combine(date_from, time.min, tzinfo=self.tz)
        end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=self.tz)
        return start.astimezone(timezone.utc), end.astimezone(timezone.utc)

    async def _compute(self, date_from: date, date_to: date) -> list[UtilizationRow]:
        start, end = self._window(date_from, date_to)
        raw = await self.reports.utilization(start, end)
        return [
            UtilizationRow(
                resource_id=resource_id,
                resource_name=name,
                bookings_count=count,
                booked_hours=float(_hours(hours)),
            )
            for resource_id, name, count, hours in raw
        ]

    # ------------------------------------------------------------------

    async def preview(self, date_from: date, date_to: date) -> UtilizationPreview:
        async with self.session.begin():
            rows = await self._compute(date_from, date_to)
        total = sum((_hours(r.booked_hours) for r in rows), Decimal("0"))
        return UtilizationPreview(
            date_from=date_from, date_to=date_to, total_hours=float(total), rows=rows
        )

    async def create(self, actor: User, date_from: date, date_to: date) -> UtilizationReportOut:
        require_admin(actor)
        async with self.session.begin():
            self._window(date_from, date_to)  # 422 раньше, чем 409
            if await self.reports.exists_for_period(date_from, date_to):
                raise ReportAlreadyExistsError()
            rows = await self._compute(date_from, date_to)
            report = UtilizationReport(
                period_from=date_from,
                period_to=date_to,
                status=ReportStatus.draft,
                created_by=actor.id,
                total_hours=sum((_hours(r.booked_hours) for r in rows), Decimal("0")),
                rows=[
                    UtilizationReportRow(
                        resource_id=r.resource_id,
                        resource_name=r.resource_name,
                        bookings_count=r.bookings_count,
                        booked_hours=_hours(r.booked_hours),
                    )
                    for r in rows
                ],
            )
            try:
                report = await self.reports.add(report)
            except IntegrityError as exc:
                # Параллельный запрос успел сохранить отчёт за этот период.
                if constraint_name(exc) == PERIOD_CONSTRAINT:
                    raise ReportAlreadyExistsError() from None
                raise
            result = _report_out(report)
        return result

    async def get(self, report_id: int) -> UtilizationReportOut:
        async with self.session.begin():
            report = await self.reports.get(report_id)
            if report is None:
                raise NotFoundError("Отчёт не найден")
            result = _report_out(report)
        return result

    async def list(self, *, limit: int, offset: int) -> UtilizationReportList:
        limit = min(limit, self.settings.page_limit_max)
        async with self.session.begin():
            items, total = await self.reports.list(limit=limit, offset=offset)
            data = [UtilizationReportSummary(**_summary(r)) for r in items]
        return UtilizationReportList(
            data=data, pagination=Pagination.build(total=total, limit=limit, offset=offset)
        )

    async def approve(self, actor: User, report_id: int) -> UtilizationReportOut:
        require_admin(actor)
        async with self.session.begin():
            report = await self.reports.get(report_id, for_update=True)
            if report is None:
                raise NotFoundError("Отчёт не найден")
            if report.status == ReportStatus.approved:
                raise ReportAlreadyApprovedError()
            report.status = ReportStatus.approved
            report.approved_at = datetime.now(timezone.utc)
            await self.session.flush()
            result = _report_out(report)
        return result

    async def delete(self, actor: User, report_id: int) -> None:
        require_admin(actor)
        async with self.session.begin():
            report = await self.reports.get(report_id, for_update=True)
            if report is None:
                raise NotFoundError("Отчёт не найден")
            if report.status == ReportStatus.approved:
                raise ReportApprovedError()
            await self.reports.delete(report)
