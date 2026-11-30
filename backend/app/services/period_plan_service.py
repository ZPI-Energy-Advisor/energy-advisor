"""Optymalizacja okresu (ZP-155): plan idealny każdego dnia okresu, liczony w tle, a wynik to ich suma.

Te same kwoty co w planerze (plan idealny dnia), bo liczy je ten sam silnik (`PlanService.compute`), tylko bez
zapisu planów dni. Zlecenie zapisuje wynik po każdym dniu, więc ekran pokazuje postęp, a po restarcie backendu
liczenie wznawia się od pierwszego brakującego dnia. Gotowy wynik dla tych samych danych wejściowych (pliki,
profil, ustawienia planu, taryfa) ekran dostaje od razu.
"""

import logging
import threading
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models.PeriodPlanJob import PeriodPlanJob
from app.models.User import User
from app.parsers.devices import LOCAL_TIMEZONE
from app.repositories.period_plan_repository import PeriodPlanRepository
from app.repositories.user_repository import UserRepository
from app.schemas.calculation import TariffChoice
from app.schemas.period_plan import PeriodPlanOut
from app.schemas.user_profile import UserProfile
from app.services.plan_service import PlanService

logger = logging.getLogger(__name__)

# Zlecenie, które od tylu sekund nie zapisało dnia, uznajemy za przerwane (np. restart backendu).
STALE_AFTER = timedelta(minutes=3)
HOUSE_FIELDS = (
    "rest_kwh", "plan_kwh", "rest_grid", "plan_grid_before", "plan_grid_after", "grid_before", "grid_after",
    "export_before", "export_after", "cost_before", "cost_after",
)
INTERRUPTED = "interrupted"

_running: set[UUID] = set()
_lock = threading.Lock()


def _today() -> date:
    return datetime.now(LOCAL_TIMEZONE).date()


def day_result(plan_date: date, body: dict) -> dict:
    """Wynik dnia do zapisania w zleceniu: koszt urządzeń z planu i rachunek całego domu, jak w planerze."""
    pv = body.get("pv") or {}
    return {
        "date": plan_date.isoformat(),
        "cost_before": body["cost_before"],
        "cost_after": body["cost_after"],
        "house": body.get("house"),
        "export_kwh_before": (pv.get("before") or {}).get("export_kwh"),
        "export_kwh_after": (pv.get("after") or {}).get("export_kwh"),
    }


def summarize(days: list[dict]) -> dict:
    """Sumy okresu, miesiące i średnie. Rachunek całego domu tylko wtedy, gdy mają go wszystkie policzone dni."""
    counted = [day for day in days if not day.get("error")]
    with_house = bool(counted) and all(day.get("house") for day in counted)
    house = None
    if with_house:
        house = {name: round(sum(day["house"][name] for day in counted), 2) for name in HOUSE_FIELDS}
        house["export_kwh_before"] = round(sum(day.get("export_kwh_before") or 0.0 for day in counted), 2)
        house["export_kwh_after"] = round(sum(day.get("export_kwh_after") or 0.0 for day in counted), 2)
        # Kwoty „według planu” to kwoty „bez planu” minus te same zaokrąglone różnice, więc tabela i kafle
        # pokazują tę samą oszczędność co do grosza.
        grid_saving = round(sum(day["house"]["grid_before"] - day["house"]["grid_after"] for day in counted), 2)
        saving = round(sum(day["house"]["cost_before"] - day["house"]["cost_after"] for day in counted), 2)
        house["grid_after"] = round(house["grid_before"] - grid_saving, 2)
        house["plan_grid_after"] = round(house["plan_grid_before"] - grid_saving, 2)
        house["cost_after"] = round(house["cost_before"] - saving, 2)

    def bill(day: dict) -> tuple[float, float]:
        if with_house:
            return day["house"]["cost_before"], day["house"]["cost_after"]
        return day["cost_before"], day["cost_after"]

    months: dict[str, dict] = {}
    for day in counted:
        before, after = bill(day)
        month = months.setdefault(day["date"][:7], {"month": day["date"][:7], "days": 0, "before": 0.0, "after": 0.0})
        month["days"] += 1
        month["before"] += before
        month["after"] += after
    before = round(sum(bill(day)[0] for day in counted), 2)
    after = round(before - round(sum(bill(day)[0] - bill(day)[1] for day in counted), 2), 2)
    count = len(counted)
    return {
        "days_counted": count,
        "days_skipped": len(days) - count,
        "basis": "house" if with_house else "devices",
        "devices_before": round(sum(day["cost_before"] for day in counted), 2),
        "devices_after": round(sum(day["cost_after"] for day in counted), 2),
        "before": round(before, 2),
        "after": round(after, 2),
        "saving": round(before - after, 2),
        "saving_per_day": round((before - after) / count, 2) if count else None,
        "house": house,
        "months": [
            {**month, "before": round(month["before"], 2), "after": round(month["after"], 2),
             "saving": round(month["before"] - month["after"], 2)}
            for month in months.values()
        ],
    }


class PeriodPlanService:
    def __init__(self, repository: PeriodPlanRepository, plan_factory: Callable[[Session], PlanService],
                 today: Callable[[], date] = _today):
        self.repository = repository
        self.plan_factory = plan_factory
        self.today = today

    def period(self, data_start: date | None, data_end: date | None, date_from: date | None,
               date_to: date | None) -> tuple[date, date]:
        """Okres planów idealnych: w granicach pliku i najpóźniej wczoraj (plan idealny jest tylko dla przeszłości)."""
        if data_start is None or data_end is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Plik nie ma okresu danych.")
        last = min(data_end, self.today() - timedelta(days=1))
        first = max(date_from or data_start, data_start)
        last = min(date_to or last, last)
        if first > last:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Plan idealny liczymy tylko dla dni z przeszłości z okresu pliku.",
            )
        return first, last

    def resolve(self, user_id: UUID, tariff: TariffChoice) -> TariffChoice:
        """Taryfa z pustymi polami uzupełnionymi z profilu: wybór „z profilu” i ta sama taryfa wybrana na ekranie
        to ten sam wynik."""
        stored = UserRepository(self.repository.db).get_profile(user_id)
        try:
            group, dynamic = tariff.resolve(UserProfile.model_validate(stored))
        except (ValueError, ValidationError):
            return tariff
        return TariffChoice(group=group, dynamic=dynamic)

    def get(self, user: User, file_id: UUID, first: date, last: date, tariff: TariffChoice) -> PeriodPlanOut | None:
        """Wynik dla obecnych danych wejściowych, a bez niego ostatni (nieaktualny) wynik tego okresu i taryfy."""
        key = self.repository.inputs_key(user.id)
        job = self._job(user.id, file_id, first, last, tariff, key) or self._job(user.id, file_id, first, last, tariff)
        if job is None:
            return None
        return self.out(job, key)

    def start(self, user: User, file_id: UUID, first: date, last: date, tariff: TariffChoice,
              restart: bool = False) -> tuple[PeriodPlanOut, bool]:
        """Zlecenie dla okresu: gotowe albo liczone zostaje, przerwane wznawiamy, a nowe dane wejściowe
        (albo `restart`) liczą od nowa. Zwraca też, czy trzeba uruchomić liczenie w tle."""
        key = self.repository.inputs_key(user.id)
        # Wynik policzony z tymi samymi danymi (np. po powrocie do wcześniejszego profilu) wraca od razu, nawet gdy
        # w międzyczasie powstało zlecenie z innymi danymi.
        job = self._job(user.id, file_id, first, last, tariff, key)
        if job is not None and not restart:
            state = self._status(job)
            if state in (PeriodPlanJob.DONE, PeriodPlanJob.RUNNING):
                return self.out(job, key), False
            job.status, job.error = PeriodPlanJob.RUNNING, None
            self.repository.save(job)
            return self.out(job, key), True
        job = self.repository.add(PeriodPlanJob(
            user_id=user.id, file_id=file_id, date_from=first, date_to=last,
            tariff_group=tariff.group.value if tariff.group else None, tariff_dynamic=tariff.dynamic,
            inputs_key=key, status=PeriodPlanJob.RUNNING, days_total=(last - first).days + 1, days=[],
        ))
        return self.out(job, key), True

    def _job(self, user_id: UUID, file_id: UUID, first: date, last: date, tariff: TariffChoice, key: str | None = None):
        group = tariff.group.value if tariff.group else None
        return self.repository.latest(user_id, file_id, first, last, group, tariff.dynamic, key)

    @staticmethod
    def _status(job: PeriodPlanJob) -> str:
        if job.status == PeriodPlanJob.RUNNING and job.id not in _running:
            updated = job.updated_at if job.updated_at.tzinfo else job.updated_at.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) - updated > STALE_AFTER:
                return INTERRUPTED
        return job.status

    def out(self, job: PeriodPlanJob, key: str) -> PeriodPlanOut:
        days = list(job.days or [])
        return PeriodPlanOut(
            id=job.id,
            status=self._status(job),
            file_id=job.file_id,
            date_from=job.date_from,
            date_to=job.date_to,
            tariff_group=job.tariff_group,
            tariff_dynamic=job.tariff_dynamic,
            pricing=job.pricing,
            days_total=job.days_total,
            days_done=len(days),
            outdated=job.inputs_key != key,
            created_at=job.created_at,
            updated_at=job.updated_at,
            error=job.error,
            summary=summarize(days) if days else None,
            days=days,
        )

    def run(self, job_id: UUID, user: User, tariff: TariffChoice) -> None:
        """Liczy brakujące dni zlecenia i zapisuje wynik po każdym dniu."""
        with _lock:
            if job_id in _running:
                return
            _running.add(job_id)
        try:
            job = self.repository.get(job_id)
            plans = self.plan_factory(self.repository.db)
            done = {day["date"] for day in job.days}
            day = job.date_from
            while day <= job.date_to:
                if day.isoformat() not in done:
                    try:
                        body = plans.compute(user, day, tariff, readings_file=job.file_id)
                        result = day_result(day, body)
                        job.pricing = job.pricing or body.get("pricing")
                    except HTTPException as error:
                        detail = error.detail if isinstance(error.detail, str) else (error.detail or {}).get("message")
                        result = {"date": day.isoformat(), "error": detail or "Nie da się ułożyć planu tego dnia."}
                    job.days = [*job.days, result]
                    self.repository.save(job)
                day += timedelta(days=1)
            job.days = sorted(job.days, key=lambda item: item["date"])
            job.status = PeriodPlanJob.DONE
            self.repository.save(job)
        except Exception as error:
            logger.exception("Optymalizacja okresu %s przerwana", job_id)
            self.repository.db.rollback()
            job = self.repository.get(job_id)
            if job is not None:
                job.status, job.error = PeriodPlanJob.FAILED, str(error)[:500]
                self.repository.save(job)
        finally:
            with _lock:
                _running.discard(job_id)


def run_in_background(job_id: UUID, user_id: UUID, tariff: TariffChoice,
                      plan_factory: Callable[[Session], PlanService]) -> None:
    """Zadanie w tle z własną sesją bazy (sesja żądania jest już zamknięta)."""
    db = SessionLocal()
    try:
        user = db.get(User, user_id)
        if user is not None:
            PeriodPlanService(PeriodPlanRepository(db), plan_factory).run(job_id, user, tariff)
    finally:
        db.close()
