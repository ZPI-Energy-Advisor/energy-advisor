import uuid

from sqlalchemy import Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.database import Base


class PeriodPlanJob(Base):
    """Optymalizacja okresu pliku (ZP-155): plan idealny każdego dnia okresu liczony w tle.

    `days` to wyniki kolejnych dni (kształt `PeriodPlanDayOut`), dopisywane po każdym dniu, więc przerwane
    liczenie wznawia się od miejsca, w którym stanęło. `inputs_key` to skrót danych, od których zależy wynik
    (pliki, profil, ustawienia planu): gotowy wynik z tym samym kluczem pokazujemy bez liczenia.
    """

    __tablename__ = "period_plan_jobs"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'done', 'failed')", name="ck_period_plan_job_status"),
        Index("ix_period_plan_jobs_lookup", "user_id", "file_id", "date_from", "date_to"),
    )

    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    file_id = Column(UUID(as_uuid=True), ForeignKey("energy_data_files.id", ondelete="CASCADE"), nullable=False)
    date_from = Column(Date, nullable=False)
    date_to = Column(Date, nullable=False)
    tariff_group = Column(String(20), nullable=True)
    tariff_dynamic = Column(Boolean, nullable=True)
    inputs_key = Column(String(64), nullable=False)
    status = Column(String(20), nullable=False, default=RUNNING)
    days_total = Column(Integer, nullable=False)
    days = Column(JSONB, nullable=False, default=list)
    pricing = Column(String(200), nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
