import secrets
from typing import Iterator
from uuid import UUID
import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session
from fastapi.security import OAuth2PasswordBearer


from app.models.User import User
from app.database import get_db
from app.repositories.device_repository import DeviceRepository
from app.repositories.dynamic_price_repository import DynamicPriceRepository
from app.repositories.energy_data_file_repository import EnergyDataFileRepository
from app.repositories.energy_reading_repository import EnergyReadingRepository
from app.repositories.home_event_repository import HomeEventRepository
from app.repositories.home_repository import HomeRepository
from app.repositories.simulation_repository import SimulationRepository
from app.repositories.user_repository import UserRepository
from app.repositories.weather_repository import WeatherRepository
from app.services.auth_service import AuthService
from app.services.calculation_service import CalculationService
from app.services.device_usage_service import DeviceUsageService
from app.services.new_calculations_service import CalculationsService
from app.repositories.tariff_definition_repository import TariffDefinitionRepository
from app.services.dynamic_price_service import DynamicPriceService
from app.services.energy_file_service import EnergyFileService
from app.services.home_control_service import HomeControlService
from app.services.planning_service import PlanningService
from app.repositories.period_plan_repository import PeriodPlanRepository
from app.repositories.planning_repository import PlanningRepository
from app.services.home_event_service import HomeEventService
from app.services.home_service import HomeService
from app.services.home_state_service import HomeStateService
from app.services.price_sync_service import PriceSyncService
from app.services.simulation_service import SimulationService
from app.services.tariff_catalog_service import TariffCatalogService
from app.services.tariff_costs import TariffCostService
from app.services.upload_service import UploadService
from app.services.user_service import UserService
from app.services.weather_service import WeatherService
from app.services.pv_forecast import PvForecastService
from app.services.pv_insights import PvInsightsService
from app.services.pv_service import DynamicMarketPriceResolver
from app.services.schedule_prices import SchedulePriceService
from app.services.heat_pump import HeatPumpService
from app.services.day_background import DayBackgroundService
from app.services.period_plan_service import PeriodPlanService
from app.services.plan_service import PlanService
from app.services.price_insights import PriceInsightsService
from app.repositories.day_plan_repository import DayPlanRepository
from app.repositories.plan_run_repository import PlanRunRepository
from app.services.plan_run_service import PlanRunService
from app.providers.prices.pse_provider import PseRcePriceProvider
from app.core.price_sync_factory import build_http_client, build_price_sync_service
from app.clients.hub_client import API_KEY_HEADER, HubClient
from app.config import HUB_API_KEY, HUB_HOME_USER_EMAIL, PRICE_SYNC_ADMIN_KEY, SECRET_KEY, SIGNATURE_ALGORITHM
from app.core.price_settings import FLAT_PRICE_SPREAD_PLN_KWH, PRICE_PUBLICATION_TIME
from app.core.errors import ContractError



def get_user_repository(db: Session = Depends(get_db)) -> UserRepository:
    return UserRepository(db)


def get_auth_service(repository: UserRepository = Depends(get_user_repository)) -> AuthService:
    return AuthService(repository)


def get_tariff_definition_repository(db: Session = Depends(get_db)) -> TariffDefinitionRepository:
    return TariffDefinitionRepository(db)


def get_user_service(
    repository: UserRepository = Depends(get_user_repository),
    definition_repository: TariffDefinitionRepository = Depends(get_tariff_definition_repository),
) -> UserService:
    return UserService(repository, definition_repository)


def get_weather_service(db: Session = Depends(get_db)) -> WeatherService:
    return WeatherService(WeatherRepository(db), interactive=True)


def get_pv_forecast_service(
    db: Session = Depends(get_db),
    weather: WeatherService = Depends(get_weather_service),
) -> PvForecastService:
    return PvForecastService(weather, DeviceRepository(db))


def get_tariff_catalog_service(
    repository: TariffDefinitionRepository = Depends(get_tariff_definition_repository),
) -> TariffCatalogService:
    return TariffCatalogService(repository)


def get_simulation_repository(db: Session = Depends(get_db)) -> SimulationRepository:
    return SimulationRepository(db)


def get_simulation_service(repository: SimulationRepository = Depends(get_simulation_repository)) -> SimulationService:
    return SimulationService(repository)


def get_dynamic_price_repository(db: Session = Depends(get_db)) -> DynamicPriceRepository:
    return DynamicPriceRepository(db)


def get_calculation_service() -> CalculationService:
    return CalculationService()


def get_energy_file_repository(db: Session = Depends(get_db)) -> EnergyDataFileRepository:
    return EnergyDataFileRepository(db)


def get_energy_reading_repository(db: Session = Depends(get_db)) -> EnergyReadingRepository:
    return EnergyReadingRepository(db)


def get_market_price_resolver(
    dynamic_price_repository: DynamicPriceRepository = Depends(get_dynamic_price_repository),
) -> DynamicMarketPriceResolver:
    return DynamicMarketPriceResolver(dynamic_price_repository)


def get_new_calculations_service(
    user_repository: UserRepository = Depends(get_user_repository),
    energy_file_repository: EnergyDataFileRepository = Depends(get_energy_file_repository),
    energy_reading_repository: EnergyReadingRepository = Depends(get_energy_reading_repository),
    tariff_repository: TariffDefinitionRepository = Depends(get_tariff_definition_repository),
    market_prices: DynamicMarketPriceResolver = Depends(get_market_price_resolver),
) -> CalculationsService:
    return CalculationsService(
        user_repository=user_repository,
        energy_file_repository=energy_file_repository,
        energy_reading_repository=energy_reading_repository,
        tariff_repository=tariff_repository,
        market_prices=market_prices,
    )


def get_tariff_cost_service(
    user_repository: UserRepository = Depends(get_user_repository),
    tariff_repository: TariffDefinitionRepository = Depends(get_tariff_definition_repository),
    market_prices: DynamicMarketPriceResolver = Depends(get_market_price_resolver),
) -> TariffCostService:
    return TariffCostService(tariff_repository, user_repository, market_prices)


def get_dynamic_price_service(
    repository: DynamicPriceRepository = Depends(get_dynamic_price_repository),
    tariff_costs: TariffCostService = Depends(get_tariff_cost_service),
) -> DynamicPriceService:
    return DynamicPriceService(repository, source=PseRcePriceProvider.source, tariff_costs=tariff_costs)


def get_price_sync_service(db: Session = Depends(get_db)) -> Iterator[PriceSyncService]:
    http_client = build_http_client()
    try:
        yield build_price_sync_service(db, http_client)
    finally:
        http_client.close()


def get_price_sync_admin_key() -> str | None:
    return PRICE_SYNC_ADMIN_KEY


def require_price_sync_admin_key(
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
    admin_key: str | None = Depends(get_price_sync_admin_key),
) -> None:
    if not admin_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Ręczna synchronizacja jest wyłączona (brak PRICE_SYNC_ADMIN_KEY).",
        )
    if not x_admin_key or not secrets.compare_digest(x_admin_key, admin_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Nieprawidłowy klucz administracyjny.",
        )


def get_device_repository(db: Session = Depends(get_db)) -> DeviceRepository:
    return DeviceRepository(db)


def get_hub_client(request: Request) -> HubClient | None:
    """Klient huba utworzony w lifespanie aplikacji; None = Smart Home wyłączony."""
    return request.app.state.hub_client


def get_home_owner_email() -> str | None:
    return HUB_HOME_USER_EMAIL


def get_home_service(
    db: Session = Depends(get_db),
    hub_client: HubClient | None = Depends(get_hub_client),
    owner_email: str | None = Depends(get_home_owner_email),
) -> HomeService:
    return HomeService(HomeRepository(db), hub_client, owner_email)


def get_hub_api_key() -> str | None:
    return HUB_API_KEY


def require_hub_api_key(
    x_hub_api_key: str | None = Header(default=None, alias=API_KEY_HEADER),
    api_key: str | None = Depends(get_hub_api_key),
) -> None:
    provided = (x_hub_api_key or "").encode()
    if not api_key or not secrets.compare_digest(provided, api_key.encode()):
        raise ContractError(status.HTTP_401_UNAUTHORIZED, "invalid_api_key", "Brak albo błędny X-Hub-Api-Key")


def get_home_control_service(
    db: Session = Depends(get_db),
    hub_client: HubClient | None = Depends(get_hub_client),
) -> HomeControlService:
    return HomeControlService(HomeRepository(db), hub_client)


def get_plan_run_service(
    db: Session = Depends(get_db),
    hub_client: HubClient | None = Depends(get_hub_client),
) -> PlanRunService:
    return PlanRunService(
        HomeRepository(db), DayPlanRepository(db), PlanRunRepository(db), HomeEventRepository(db), hub_client,
    )


def get_planning_service(db: Session = Depends(get_db)) -> PlanningService:
    return PlanningService(PlanningRepository(db))


def get_home_event_service(db: Session = Depends(get_db)) -> HomeEventService:
    return HomeEventService(HomeEventRepository(db), HomeRepository(db))


def get_schedule_price_service(
    user_repository: UserRepository = Depends(get_user_repository),
    tariff_repository: TariffDefinitionRepository = Depends(get_tariff_definition_repository),
    dynamic_price_repository: DynamicPriceRepository = Depends(get_dynamic_price_repository),
) -> SchedulePriceService:
    return SchedulePriceService(
        user_repository, tariff_repository, DynamicMarketPriceResolver(dynamic_price_repository)
    )


def get_price_insights_service(
    price_service: SchedulePriceService = Depends(get_schedule_price_service),
) -> PriceInsightsService:
    return PriceInsightsService(
        price_service, flat_spread_pln_kwh=FLAT_PRICE_SPREAD_PLN_KWH, publication_time=PRICE_PUBLICATION_TIME
    )


def build_plan_service(db: Session) -> PlanService:
    """Planer na sesji spoza żądania (optymalizacja okresu liczona w tle)."""
    dynamic_price_repository = DynamicPriceRepository(db)
    weather = WeatherService(WeatherRepository(db), interactive=True)
    price_service = SchedulePriceService(
        UserRepository(db), TariffDefinitionRepository(db), DynamicMarketPriceResolver(dynamic_price_repository),
    )
    heat_pumps = HeatPumpService(weather, DeviceRepository(db))
    return PlanService(
        PlanningRepository(db), DayPlanRepository(db), price_service, dynamic_price_repository,
        heat_pumps=heat_pumps,
        background=DayBackgroundService(
            HomeRepository(db), UserRepository(db).valid_profile,
            PvForecastService(weather, DeviceRepository(db)), heat_pumps,
        ),
        market=DynamicMarketPriceResolver(dynamic_price_repository),
    )


def get_plan_service(
    db: Session = Depends(get_db),
    price_service: SchedulePriceService = Depends(get_schedule_price_service),
    dynamic_price_repository: DynamicPriceRepository = Depends(get_dynamic_price_repository),
    weather: WeatherService = Depends(get_weather_service),
) -> PlanService:
    heat_pumps = HeatPumpService(weather, DeviceRepository(db))
    return PlanService(
        PlanningRepository(db), DayPlanRepository(db), price_service, dynamic_price_repository,
        heat_pumps=heat_pumps,
        background=DayBackgroundService(
            HomeRepository(db), UserRepository(db).valid_profile,
            PvForecastService(weather, DeviceRepository(db)), heat_pumps,
        ),
        market=DynamicMarketPriceResolver(dynamic_price_repository),
    )


def get_plan_factory():
    """Jak zbudować planer w zadaniu w tle (testy podmieniają go na planer z cenami testowymi)."""
    return build_plan_service


def get_period_plan_service(
    db: Session = Depends(get_db), plan_factory=Depends(get_plan_factory),
) -> PeriodPlanService:
    return PeriodPlanService(PeriodPlanRepository(db), plan_factory)


def get_home_state_service(
    db: Session = Depends(get_db),
    hub_client: HubClient | None = Depends(get_hub_client),
    price_service: SchedulePriceService = Depends(get_schedule_price_service),
) -> HomeStateService:
    return HomeStateService(
        HomeRepository(db), HomeEventRepository(db), hub_client, price_service, PlanRunRepository(db),
    )


def get_energy_file_service(
    file_repository: EnergyDataFileRepository = Depends(get_energy_file_repository),
    simulation_repository: SimulationRepository = Depends(get_simulation_repository),
    device_repository: DeviceRepository = Depends(get_device_repository),
    schedule_prices: SchedulePriceService = Depends(get_schedule_price_service),
    calculations_service: CalculationsService = Depends(get_new_calculations_service),
    home_service: HomeService = Depends(get_home_service),
    tariff_costs: TariffCostService = Depends(get_tariff_cost_service),
) -> EnergyFileService:
    return EnergyFileService(
        file_repository, simulation_repository, device_repository, schedule_prices, calculations_service,
        home_service=home_service, tariff_costs=tariff_costs,
    )


def get_device_usage_service(
    file_repository: EnergyDataFileRepository = Depends(get_energy_file_repository),
    simulation_repository: SimulationRepository = Depends(get_simulation_repository),
    device_repository: DeviceRepository = Depends(get_device_repository),
    energy_reading_repository: EnergyReadingRepository = Depends(get_energy_reading_repository),
    tariff_costs: TariffCostService = Depends(get_tariff_cost_service),
) -> DeviceUsageService:
    return DeviceUsageService(
        file_repository,
        simulation_repository,
        device_repository,
        energy_reading_repository,
        tariff_costs,
    )


def get_upload_service(
    calculation_service: CalculationService = Depends(get_calculation_service),
    simulation_repository: SimulationRepository = Depends(get_simulation_repository),
    energy_file_repository: EnergyDataFileRepository = Depends(get_energy_file_repository),
    energy_reading_repository: EnergyReadingRepository = Depends(get_energy_reading_repository),
    device_repository: DeviceRepository = Depends(get_device_repository),
    home_service: HomeService = Depends(get_home_service),
) -> UploadService:
    return UploadService(
        calculation_service=calculation_service,
        simulation_repository=simulation_repository,
        energy_file_repository=energy_file_repository,
        energy_reading_repository=energy_reading_repository,
        device_repository=device_repository,
        home_service=home_service,
    )


oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")

def get_authenticated_user(token: str = Depends(oauth2_scheme), user_repository: UserRepository = Depends(get_user_repository)) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Nie udało się zweryfikować danych uwierzytelniających",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[SIGNATURE_ALGORITHM])
        user_id_str = payload.get("sub")

        if user_id_str is None or payload.get("type") != "access":
            raise credentials_exception

        user_id = UUID(user_id_str)

    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token wygasł",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except (jwt.InvalidTokenError, ValueError):
        raise credentials_exception

    user = user_repository.get_by_id(user_id)

    if user is None:
        raise credentials_exception

    return user


def get_home_owner(
    user: User = Depends(get_authenticated_user),
    service: HomeService = Depends(get_home_service),
) -> User:
    """Zalogowany właściciel domu Smart Home; inne konta dostają 403, a przy wyłączonym hubie 503."""
    service.require_owner(user)
    return user


def get_pv_insights_service(
    db: Session = Depends(get_db),
    forecasts: PvForecastService = Depends(get_pv_forecast_service),
    prices: SchedulePriceService = Depends(get_schedule_price_service),
) -> PvInsightsService:
    return PvInsightsService(
        forecasts, EnergyReadingRepository(db), EnergyDataFileRepository(db), prices,
        DynamicMarketPriceResolver(DynamicPriceRepository(db)),
    )
