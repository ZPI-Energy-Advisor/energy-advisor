import hashlib
import json
from datetime import date, datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.EnergyDataFile import EnergyDataFile
from app.models.PeriodPlanJob import PeriodPlanJob
from app.models.PlanningTemplate import PlanningTemplate
from app.models.UserProfile import UserProfile


# Zmiana sposobu liczenia planów dni (np. pompa i bojler z plików w dniu z plików): wyniki policzone wcześniej
# są nieaktualne.
CALCULATION_VERSION = 7


class PeriodPlanRepository:
    def __init__(self, db: Session):
        self.db = db

    def inputs_key(self, user_id: UUID) -> str:
        """Skrót danych, od których zależą plany idealne dni: pliki, profil i ustawienia planu."""
        files = self.db.execute(
            select(EnergyDataFile.id, EnergyDataFile.uploaded_at)
            .where(EnergyDataFile.user_id == user_id)
            .order_by(EnergyDataFile.id)
        ).all()
        profile = self.db.get(UserProfile, user_id)
        template = self.db.get(PlanningTemplate, user_id)
        data = {
            "version": CALCULATION_VERSION,
            "files": [[str(file_id), uploaded.isoformat() if uploaded else None] for file_id, uploaded in files],
            "profile": None if profile is None else [profile.base_info, profile.consumption_and_tariff, profile.pv_config],
            "plan": None if template is None else template.devices,
        }
        return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()

    def latest(
        self, user_id: UUID, file_id: UUID, date_from: date, date_to: date, group: str | None, dynamic: bool | None,
        inputs_key: str | None = None,
    ) -> PeriodPlanJob | None:
        """Ostatnie zlecenie okresu i taryfy, a z `inputs_key` tylko policzone z tymi danymi wejściowymi. Gotowy wynik
        ma pierwszeństwo przed nowszym, które się nie powiodło."""
        return self.db.execute(
            select(PeriodPlanJob)
            .where(
                *([PeriodPlanJob.inputs_key == inputs_key] if inputs_key is not None else []),
                PeriodPlanJob.user_id == user_id,
                PeriodPlanJob.file_id == file_id,
                PeriodPlanJob.date_from == date_from,
                PeriodPlanJob.date_to == date_to,
                PeriodPlanJob.tariff_group.is_(None) if group is None else PeriodPlanJob.tariff_group == group,
                PeriodPlanJob.tariff_dynamic.is_(None) if dynamic is None else PeriodPlanJob.tariff_dynamic == dynamic,
            )
            .order_by((PeriodPlanJob.status == PeriodPlanJob.FAILED).asc(), PeriodPlanJob.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()

    def get(self, job_id: UUID) -> PeriodPlanJob | None:
        return self.db.get(PeriodPlanJob, job_id)

    def add(self, job: PeriodPlanJob) -> PeriodPlanJob:
        job.updated_at = datetime.now(timezone.utc)
        self.db.add(job)
        self.db.commit()
        self.db.refresh(job)
        return job

    def save(self, job: PeriodPlanJob) -> None:
        job.updated_at = datetime.now(timezone.utc)
        self.db.commit()
