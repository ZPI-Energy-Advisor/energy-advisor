from datetime import date
from enum import Enum
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status

from app.api.v1.deps import (
    get_authenticated_user,
    get_device_usage_service,
    get_energy_file_service,
    get_period_plan_service,
    get_plan_factory,
)
from app.models.EnergyDataFile import EnergyDataFile
from app.models.User import User
from app.schemas.energy_file import (
    ALL_DEVICE_FILES_SOURCE_ID,
    ALL_FILES_SOURCE_ID,
    EnergyDataFileDataResponse,
    EnergyDataFileListResponse,
)
from app.schemas.calculation import TariffChoice
from app.schemas.device_usage import DeviceUsageGroupBy, DeviceUsageResolution, DeviceUsageResponse
from app.schemas.other import TariffTypeEnum
from app.schemas.period_plan import PeriodPlanOut, PeriodTariffBillOut
from app.schemas.schedule import ScheduleResponse
from app.schemas.tariff_comparison import TariffComparisonResponse
from app.services.device_usage_service import DeviceUsageService
from app.services.dynamic_price_service import DynamicTariffNotFoundError
from app.services.energy_file_service import EnergyFileService
from app.services.period_plan_service import PeriodPlanService, run_in_background



router = APIRouter(
    prefix="/energy-files",
    tags=["Energy Files"],
)


@router.get("", response_model=EnergyDataFileListResponse)
def list_energy_files(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_authenticated_user),
    service: EnergyFileService = Depends(get_energy_file_service),
):
    return service.list_files(user.id, page, page_size)


DATE_FROM_QUERY = Query(None, alias="from", description="Początek zakresu (RRRR-MM-DD), włącznie.")
DATE_TO_QUERY = Query(None, alias="to", description="Koniec zakresu (RRRR-MM-DD), włącznie.")


class TariffScope(str, Enum):
    PROFILE = "profile"
    ALL = "all"


TARIFFS_QUERY = Query(
    TariffScope.PROFILE,
    description=(
        "profile = rachunek taryfy z profilu i jej ceny do wykresów; all = ceny do wykresów wszystkich taryf "
        "operatora, bez rachunku (rachunki wszystkich taryf: /tariff-comparison)."
    ),
)
COMPARISON_TARIFFS_QUERY = Query(
    TariffScope.ALL,
    description="all = rachunki wszystkich taryf operatora z profilu, profile = tylko taryfy z profilu.",
)


# Musi być zarejestrowany przed /{file_id}/data, inaczej "all" trafiłoby do walidacji UUID.
@router.get(f"/{ALL_FILES_SOURCE_ID}/data", response_model=EnergyDataFileDataResponse)
def get_all_files_data(
    date_from: date | None = DATE_FROM_QUERY,
    date_to: date | None = DATE_TO_QUERY,
    tariffs: TariffScope = TARIFFS_QUERY,
    user: User = Depends(get_authenticated_user),
    service: EnergyFileService = Depends(get_energy_file_service),
):
    return service.get_all_files_data(user.id, EnergyDataFile.SOURCE_METER, date_from, date_to, tariffs == TariffScope.ALL)


@router.get(f"/{ALL_DEVICE_FILES_SOURCE_ID}/data", response_model=EnergyDataFileDataResponse)
def get_all_device_files_data(
    date_from: date | None = DATE_FROM_QUERY,
    date_to: date | None = DATE_TO_QUERY,
    tariffs: TariffScope = TARIFFS_QUERY,
    user: User = Depends(get_authenticated_user),
    service: EnergyFileService = Depends(get_energy_file_service),
):
    return service.get_all_files_data(user.id, EnergyDataFile.SOURCE_DEVICES, date_from, date_to, tariffs == TariffScope.ALL)


@router.get("/{file_id}/data", response_model=EnergyDataFileDataResponse)
def get_energy_file_data(
    file_id: UUID,
    date_from: date | None = DATE_FROM_QUERY,
    date_to: date | None = DATE_TO_QUERY,
    tariffs: TariffScope = TARIFFS_QUERY,
    user: User = Depends(get_authenticated_user),
    service: EnergyFileService = Depends(get_energy_file_service),
):
    return service.get_file_data(file_id, user.id, date_from, date_to, tariffs == TariffScope.ALL)


@router.get("/{source_id}/tariff-comparison", response_model=TariffComparisonResponse)
def get_tariff_comparison(
    source_id: str,
    date_from: date | None = DATE_FROM_QUERY,
    date_to: date | None = DATE_TO_QUERY,
    tariffs: TariffScope = COMPARISON_TARIFFS_QUERY,
    user: User = Depends(get_authenticated_user),
    service: EnergyFileService = Depends(get_energy_file_service),
):
    return service.get_tariff_comparison(source_id, user.id, date_from, date_to, tariffs == TariffScope.ALL)


@router.get("/{source_id}/devices/usage", response_model=DeviceUsageResponse)
def get_device_usage(
    source_id: str,
    group_by: DeviceUsageGroupBy = Query(DeviceUsageGroupBy.CATEGORY, description="Podział: kategoria, typ albo urządzenie."),
    resolution: DeviceUsageResolution = Query(DeviceUsageResolution.HOUR, description="Długość okresu na osi czasu."),
    date_from: date | None = DATE_FROM_QUERY,
    date_to: date | None = DATE_TO_QUERY,
    tariff: str | None = Query(None, description="Klucz taryfy operatora z profilu (np. G12 albo G12-dynamic); domyślnie taryfa z profilu, a bez profilu PGE G11."),
    category: str | None = Query(None, description="Tylko urządzenia z tej kategorii, np. AGD."),
    device_type: str | None = Query(None, alias="type", description="Tylko urządzenia tego typu, np. ev_charger."),
    flexible: bool = Query(False, description="Tylko urządzenia, które można przenieść na inne godziny."),
    meter: str | None = Query(
        None, description="Plik z licznika albo „all”: dodaje grupę „Reszta domu” = licznik − urządzenia."
    ),
    user: User = Depends(get_authenticated_user),
    service: DeviceUsageService = Depends(get_device_usage_service),
):
    """Zużycie i koszt urządzeń pliku albo „Wszystkich plików urządzeń” (source_id = all-devices)."""
    return service.get_usage(
        source_id,
        user.id,
        group_by=group_by,
        resolution=resolution,
        date_from=date_from,
        date_to=date_to,
        tariff=tariff,
        category=category,
        device_type=device_type,
        flexible_only=flexible,
        meter=meter,
    )


@router.get("/{file_id}/schedule", response_model=ScheduleResponse)
def get_energy_file_schedule(
    file_id: UUID,
    date_from: date | None = DATE_FROM_QUERY,
    date_to: date | None = DATE_TO_QUERY,
    tariff: TariffTypeEnum | None = Query(
        None, description="Grupa taryfowa zamiast tej z profilu (operator zawsze z profilu), np. G12."
    ),
    dynamic: bool | None = Query(None, description="Umowa z ceną dynamiczną zamiast ustawienia z profilu."),
    user: User = Depends(get_authenticated_user),
    service: EnergyFileService = Depends(get_energy_file_service),
):
    """Optymalizacja historyczna pliku urządzeń; domyślnie taryfa z profilu, a `tariff`/`dynamic` sprawdzają inną."""
    if tariff == TariffTypeEnum.DYNAMIC:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Podaj grupę taryfową (np. G12), a umowę z ceną dynamiczną parametrem dynamic.",
        )
    try:
        return service.get_file_schedule(
            file_id, user.id, date_from, date_to, TariffChoice(group=tariff, dynamic=dynamic),
        )
    except DynamicTariffNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error


def _period_tariff(tariff: TariffTypeEnum | None, dynamic: bool | None) -> TariffChoice:
    if tariff == TariffTypeEnum.DYNAMIC:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Podaj grupę taryfową (np. G12), a umowę z ceną dynamiczną parametrem dynamic.",
        )
    return TariffChoice(group=tariff, dynamic=dynamic)


_tariff_bills: dict[tuple, PeriodTariffBillOut | None] = {}
# Różnica między sumą dni a porównaniem taryf, którą uznajemy za zaokrąglenia rachunku (zł).
ROUNDING_GAP = 0.05


def _with_tariff_bill(job: PeriodPlanOut | None, files: EnergyFileService, user: User) -> PeriodPlanOut | None:
    """Gotowy wynik z rachunkiem tej taryfy z porównania taryf (te same kwoty co na ekranie Taryfy): opłaty
    miesięczne doliczamy bez planu i z planem tak samo."""
    if job is None or job.status != "done" or job.summary is None or job.tariff_group is None:
        return job
    key = (job.id, job.updated_at)
    if key not in _tariff_bills:
        try:
            comparison = files.get_tariff_comparison(str(job.file_id), user.id, job.date_from, job.date_to)
        except HTTPException:
            # Porównanie taryf nie policzy tego okresu (np. brak stawek): wynik bez opłat miesięcznych.
            comparison = None
        wanted = f"{job.tariff_group}-dynamic" if job.tariff_dynamic else job.tariff_group
        tariffs = comparison.tariffs if comparison is not None else []
        item = next((tariff for tariff in tariffs if tariff.key == wanted), None)
        _tariff_bills[key] = None if item is None or item.payable_gross is None else PeriodTariffBillOut(
            label=item.label,
            payable_gross=item.payable_gross,
            energy_cost=item.energy_cost_pln or 0.0,
            monthly_fees=item.monthly_fees_pln or 0.0,
        )
    bill = _tariff_bills[key]
    summary = job.summary
    gap = None if bill is None else round(bill.energy_cost - summary.before, 2)
    if gap is not None and summary.basis == "house" and not summary.days_skipped and abs(gap) <= ROUNDING_GAP:
        # Ten sam pobór i te same ceny kwadransów, a różnica to tylko kolejność zaokrągleń rachunku: bez planu
        # pokazujemy dokładnie kwotę z porównania taryf, a z planem tę kwotę minus oszczędność.
        house = summary.house.model_copy(update={
            name: round(getattr(summary.house, name) + gap, 2)
            for name in ("rest_grid", "grid_before", "grid_after", "cost_before", "cost_after")
        })
        house = house.model_copy(update={"cost_after": round(house.cost_before - summary.saving, 2)})
        summary = summary.model_copy(update={
            "before": bill.energy_cost, "after": round(bill.energy_cost - summary.saving, 2), "house": house,
        })
    return job.model_copy(update={"tariff_bill": bill, "summary": summary})


@router.get("/{file_id}/ideal-period", response_model=PeriodPlanOut | None)
def get_ideal_period(
    file_id: UUID,
    date_from: date | None = DATE_FROM_QUERY,
    date_to: date | None = DATE_TO_QUERY,
    tariff: TariffTypeEnum | None = Query(None, description="Grupa taryfowa zamiast tej z profilu."),
    dynamic: bool | None = Query(None, description="Umowa z ceną dynamiczną zamiast ustawienia z profilu."),
    user: User = Depends(get_authenticated_user),
    files: EnergyFileService = Depends(get_energy_file_service),
    service: PeriodPlanService = Depends(get_period_plan_service),
):
    """Optymalizacja okresu (ZP-155): ostatnie zlecenie planów idealnych dni okresu z postępem i wynikiem."""
    energy_file = files.own_devices_file(file_id, user.id)
    first, last = service.period(energy_file.data_start, energy_file.data_end, date_from, date_to)
    job = service.get(user, file_id, first, last, service.resolve(user.id, _period_tariff(tariff, dynamic)))
    return _with_tariff_bill(job, files, user)


@router.post("/{file_id}/ideal-period", response_model=PeriodPlanOut, status_code=status.HTTP_202_ACCEPTED)
def start_ideal_period(
    file_id: UUID,
    background_tasks: BackgroundTasks,
    date_from: date | None = DATE_FROM_QUERY,
    date_to: date | None = DATE_TO_QUERY,
    tariff: TariffTypeEnum | None = Query(None, description="Grupa taryfowa zamiast tej z profilu."),
    dynamic: bool | None = Query(None, description="Umowa z ceną dynamiczną zamiast ustawienia z profilu."),
    restart: bool = Query(False, description="Policz od nowa, także gdy jest gotowy wynik."),
    user: User = Depends(get_authenticated_user),
    files: EnergyFileService = Depends(get_energy_file_service),
    service: PeriodPlanService = Depends(get_period_plan_service),
    plan_factory=Depends(get_plan_factory),
):
    """Zleca plan idealny każdego dnia okresu w tle. Gotowy wynik dla tych samych danych wraca od razu,
    a przerwane liczenie wznawia się od brakującego dnia."""
    energy_file = files.own_devices_file(file_id, user.id)
    first, last = service.period(energy_file.data_start, energy_file.data_end, date_from, date_to)
    choice = service.resolve(user.id, _period_tariff(tariff, dynamic))
    job, launch = service.start(user, file_id, first, last, choice, restart=restart)
    if launch:
        background_tasks.add_task(run_in_background, job.id, user.id, choice, plan_factory)
    return _with_tariff_bill(job, files, user)


@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_energy_file(
    file_id: UUID,
    user: User = Depends(get_authenticated_user),
    service: EnergyFileService = Depends(get_energy_file_service),
):
    service.delete_file(file_id, user)
