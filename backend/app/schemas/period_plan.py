from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class PeriodPlanHouseOut(BaseModel):
    # Rachunek całego domu za okres: sumy `PlanHouseOut` dni i energia oddana do sieci (kWh).
    rest_kwh: float
    plan_kwh: float
    rest_grid: float
    plan_grid_before: float
    plan_grid_after: float
    grid_before: float
    grid_after: float
    export_before: float
    export_after: float
    cost_before: float
    cost_after: float
    export_kwh_before: float
    export_kwh_after: float


class PeriodPlanMonthOut(BaseModel):
    month: str
    days: int
    before: float
    after: float
    saving: float


class PeriodPlanSummaryOut(BaseModel):
    days_counted: int
    days_skipped: int
    # `house`: kwoty to rachunek całego domu po odjęciu depozytu; `devices`: koszt samych urządzeń z planu
    # (dom bez paneli).
    basis: Literal["house", "devices"]
    devices_before: float
    devices_after: float
    before: float
    after: float
    saving: float
    saving_per_day: float | None
    house: PeriodPlanHouseOut | None = None
    months: list[PeriodPlanMonthOut] = []


class PeriodPlanDayOut(BaseModel):
    date: date
    cost_before: float | None = None
    cost_after: float | None = None
    house: dict | None = None
    export_kwh_before: float | None = None
    export_kwh_after: float | None = None
    # Dzień, dla którego planu nie da się ułożyć (np. brak cen): powód zamiast kwot.
    error: str | None = None


class PeriodTariffBillOut(BaseModel):
    # Rachunek tej taryfy za okres z porównania taryf (ten sam plik i okres): do zapłaty, część za kWh i opłaty
    # miesięczne, które są takie same bez planu i z planem.
    label: str
    payable_gross: float
    energy_cost: float
    monthly_fees: float


class PeriodPlanOut(BaseModel):
    """Optymalizacja okresu (ZP-155): plan idealny każdego dnia liczony w tle i suma okresu."""

    id: UUID
    # `interrupted`: liczenie stanęło (np. restart backendu); ponowne zlecenie wznawia je od brakującego dnia.
    status: Literal["running", "done", "failed", "interrupted"]
    file_id: UUID
    date_from: date
    date_to: date
    tariff_group: str | None = None
    tariff_dynamic: bool | None = None
    pricing: str | None = None
    days_total: int
    days_done: int
    # Od policzenia zmieniły się pliki, profil albo ustawienia planu: wynik warto przeliczyć.
    outdated: bool = False
    created_at: datetime
    updated_at: datetime
    error: str | None = None
    summary: PeriodPlanSummaryOut | None = None
    tariff_bill: PeriodTariffBillOut | None = None
    days: list[PeriodPlanDayOut] = []
