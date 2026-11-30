from collections import defaultdict
from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.DeviceAction import DeviceAction
from app.models.DeviceInstance import DeviceInstance
from app.models.DeviceSlotUsage import DeviceSlotUsage
from app.models.DeviceProgram import DeviceProgram
from app.models.EnergyDataFile import EnergyDataFile
from app.models.EnergyReading import EnergyReading
from app.repositories.energy_reading_repository import EnergyReadingRepository
from app.models.PlanningTemplate import PlanningTemplate
from app.models.UserProfile import UserProfile


FLEXIBLE_MODES = (DeviceInstance.SHIFTABLE, DeviceInstance.INTERRUPTIBLE)
EV_DEVICE_TYPE = "ev_charger"
# Planowane automatycznie z historii zużycia, bez programów (ZP-112).
AUTO_DEVICE_TYPES = ("heat_pump", "water_heater")


class PlanningRepository:
    """Urządzenia użytkownika, które da się planować, i jego ustawienia planu na jutro."""

    def __init__(self, db: Session):
        self.db = db

    def flexible_devices(self, user_id: UUID) -> list[tuple[DeviceInstance, list[DeviceProgram]]]:
        """Urządzenia do zaplanowania, po nazwie: shiftable i interruptible z programami, ładowarka EV
        oraz pompa ciepła i bojler (ich energię bierzemy z historii).

        Inne urządzenie elastyczne bez programów pomijamy: samo „pracuje jutro” nie mówi,
        ile energii i jak długo ma pracować.
        """
        devices = self.db.execute(
            select(DeviceInstance)
            .where(DeviceInstance.user_id == user_id, DeviceInstance.flexibility_mode.in_(FLEXIBLE_MODES))
            .order_by(DeviceInstance.name, DeviceInstance.source_device_id)
        ).scalars().all()
        programs = defaultdict(list)
        if devices:
            for program in self.db.execute(
                select(DeviceProgram)
                .where(DeviceProgram.device_instance_id.in_([device.id for device in devices]))
                .order_by(DeviceProgram.device_instance_id, DeviceProgram.source_program_id)
            ).scalars():
                programs[program.device_instance_id].append(program)
        return [
            (device, programs[device.id])
            for device in devices
            if programs[device.id] or device.device_type == EV_DEVICE_TYPE or device.device_type in AUTO_DEVICE_TYPES
        ]

    def action_profiles(self, action_ids: list) -> dict:
        """Zużycie akcji w kwadransach z plików: id akcji -> {początek kwadransa: kWh} (bez zastąpionych)."""
        result = defaultdict(dict)
        if action_ids:
            rows = self.db.execute(
                select(DeviceSlotUsage.device_action_id, DeviceSlotUsage.slot_start, DeviceSlotUsage.kwh)
                .where(DeviceSlotUsage.device_action_id.in_(action_ids), DeviceSlotUsage.superseded.is_(False))
            ).all()
            for action_id, slot, kwh in rows:
                result[action_id][slot] = result[action_id].get(slot, 0.0) + kwh
        return result

    def device_actions(self, device_instance_ids: list) -> dict:
        """Akcje urządzeń z plików (historia zużycia), po czasie startu: id urządzenia -> lista akcji.

        Bez akcji zastąpionych nowszym plikiem za ten sam okres (te same dni wgrane dwa razy): inaczej
        każdy blok pompy ciepła liczyłby się tyle razy, ile razy wgrano plik.
        """
        current = (
            select(DeviceSlotUsage.device_action_id)
            .where(DeviceSlotUsage.device_action_id == DeviceAction.id, DeviceSlotUsage.superseded.is_(False))
            .exists()
        )
        result = defaultdict(list)
        if device_instance_ids:
            for action in self.db.execute(
                select(DeviceAction)
                .where(DeviceAction.device_instance_id.in_(device_instance_ids), DeviceAction.energy_kwh > 0, current)
                .order_by(DeviceAction.action_start)
            ).scalars():
                result[action.device_instance_id].append(action)
        return result

    def day_readings(self, user_id: UUID, day: date, file_id: UUID | None = None) -> dict[datetime, tuple[float, float]]:
        """Odczyty pliku urządzeń z doby (czas lokalny -> pobór z sieci i oddanie, kWh), tak jak liczy je porównanie
        taryf: wskazanego pliku albo najnowszego pliku urządzeń, który obejmuje ten dzień. Pusty słownik, gdy takiego
        pliku nie ma."""
        if file_id is None:
            file_id = self.db.execute(
                select(EnergyDataFile.id).where(
                    EnergyDataFile.user_id == user_id,
                    EnergyDataFile.status == EnergyDataFile.STATUS_COMPLETED,
                    EnergyDataFile.source_type == EnergyDataFile.SOURCE_DEVICES,
                    EnergyDataFile.data_start <= day,
                    EnergyDataFile.data_end >= day,
                ).order_by(EnergyDataFile.uploaded_at.desc()).limit(1)
            ).scalar()
        if file_id is None:
            return {}
        start = datetime.combine(day, datetime.min.time())
        rows = self.db.execute(
            select(EnergyReading.measured_at, EnergyReading.energy_kwh, EnergyReading.exported_kwh).where(
                EnergyReading.energy_data_file_id == file_id,
                EnergyReading.measured_at >= start,
                EnergyReading.measured_at < start + timedelta(days=1),
            )
        ).all()
        return {measured_at: (float(kwh), float(exported or 0)) for measured_at, kwh, exported in rows}

    def device_file_periods(self, user_id: UUID) -> list[tuple[date, date]]:
        """Okresy wgranych plików urządzeń (pierwszy i ostatni dzień), po dacie początku. Pliki, które się nakładają
        albo stykają (np. ten sam okres wgrany dwa razy), są jednym okresem."""
        rows = self.db.execute(
            select(EnergyDataFile.data_start, EnergyDataFile.data_end).where(
                EnergyDataFile.user_id == user_id,
                EnergyDataFile.status == EnergyDataFile.STATUS_COMPLETED,
                EnergyDataFile.source_type == EnergyDataFile.SOURCE_DEVICES,
                EnergyDataFile.data_start.is_not(None),
                EnergyDataFile.data_end.is_not(None),
            ).order_by(EnergyDataFile.data_start)
        ).all()
        periods: list[tuple[date, date]] = []
        for start, end in rows:
            if periods and start <= periods[-1][1] + timedelta(days=1):
                periods[-1] = (periods[-1][0], max(periods[-1][1], end))
            else:
                periods.append((start, end))
        return periods

    def fixed_slot_usage(
        self, user_id: UUID, days: int, extra_instance_ids: list[UUID] | None = None, until: datetime | None = None,
    ) -> list[tuple[datetime, float]]:
        """Pobór urządzeń stałych (lodówka, światło, płyta…) w kwadransach z ostatnich `days` dni w plikach:
        (początek kwadransu, kWh), bez produkcji PV i bez kwadransów zastąpionych nowszym plikiem.

        `extra_instance_ids`: urządzenia elastyczne liczone jak stałe, bo plan ich nie układa, a i tak pracują
        (odznaczona pompa ciepła albo bojler). `until`: tylko kwadranse przed tą chwilą (plan dnia z plików)."""
        counted = DeviceInstance.flexibility_mode == DeviceInstance.FIXED
        if extra_instance_ids:
            counted = or_(counted, DeviceInstance.id.in_(extra_instance_ids))
        fixed = (
            select(DeviceSlotUsage.slot_start, DeviceSlotUsage.kwh)
            .join(DeviceAction, DeviceAction.id == DeviceSlotUsage.device_action_id)
            .join(DeviceInstance, DeviceInstance.id == DeviceAction.device_instance_id)
            .where(
                DeviceInstance.user_id == user_id,
                counted,
                DeviceSlotUsage.superseded.is_(False),
                DeviceSlotUsage.kwh > 0,
            )
        )
        if until is not None:
            fixed = fixed.where(DeviceSlotUsage.slot_start < until)
        latest = self.db.execute(select(func.max(fixed.subquery().c.slot_start))).scalar()
        if latest is None:
            return []
        # Doba więcej, żeby objąć całe doby lokalne; dokładne `days` dni wybiera plan_history.
        since = latest - timedelta(days=days + 1)
        return [tuple(row) for row in self.db.execute(fixed.where(DeviceSlotUsage.slot_start > since)).all()]

    def flexible_slot_usage(self, user_id: UUID, days: int, until: datetime | None = None) -> list[tuple[datetime, float]]:
        """Pobór urządzeń elastycznych (pralka, auto, bojler, pompa…) w kwadransach z ostatnich `days` dni w plikach
        urządzeń, bez PV i bez kwadransów przykrytych nowszym plikiem. Odejmujemy go od licznika, żeby została reszta
        domu (ZP-121): te urządzenia układa plan albo liczy je doba urządzeń spoza planu."""
        flexible = (
            select(DeviceSlotUsage.slot_start, DeviceSlotUsage.kwh)
            .join(DeviceAction, DeviceAction.id == DeviceSlotUsage.device_action_id)
            .join(DeviceInstance, DeviceInstance.id == DeviceAction.device_instance_id)
            .where(
                DeviceInstance.user_id == user_id,
                DeviceInstance.flexibility_mode != DeviceInstance.FIXED,
                DeviceSlotUsage.superseded.is_(False),
                DeviceSlotUsage.kwh > 0,
            )
        )
        if until is not None:
            flexible = flexible.where(DeviceSlotUsage.slot_start < until)
        latest = self.db.execute(select(func.max(flexible.subquery().c.slot_start))).scalar()
        if latest is None:
            return []
        since = latest - timedelta(days=days + 1)
        return [tuple(row) for row in self.db.execute(flexible.where(DeviceSlotUsage.slot_start > since)).all()]

    def meter_readings(self, user_id: UUID, before: datetime, days: int) -> tuple[dict, set]:
        """Odczyty licznika (czas lokalny -> pobór, oddanie, plik) z ostatnich `days` dób z odczytami przed `before`
        (czas lokalny) i pliki licznika z jakimkolwiek oddaniem do sieci; przy nakładaniu wygrywa nowszy plik."""
        files = self.db.execute(
            select(EnergyDataFile.id).where(
                EnergyDataFile.user_id == user_id,
                EnergyDataFile.status == EnergyDataFile.STATUS_COMPLETED,
                EnergyDataFile.source_type == EnergyDataFile.SOURCE_METER,
            ).order_by(EnergyDataFile.uploaded_at, EnergyDataFile.id)
        ).scalars().all()
        if not files:
            return {}, set()
        readings = EnergyReadingRepository(self.db)
        latest = self.db.execute(
            select(func.max(EnergyReading.measured_at)).where(
                EnergyReading.energy_data_file_id.in_(files), EnergyReading.measured_at < before,
            )
        ).scalar()
        if latest is None:
            return {}, set()
        end = datetime.combine(latest.date() + timedelta(days=1), datetime.min.time())
        rows = readings.merged_with_file(list(files), end - timedelta(days=days), end)
        return (
            {measured_at: (used, exported, file_id) for measured_at, used, exported, file_id in rows},
            readings.files_with_export(list(files)),
        )

    def flat_tariff(self, user_id: UUID) -> bool:
        """Taryfa ze stałą ceną przez całą dobę (G11 bez ceny dynamicznej): przesuwanie nic nie oszczędza."""
        profile = self.db.get(UserProfile, user_id)
        tariff = (profile.consumption_and_tariff or {}) if profile else {}
        dynamic = tariff.get("dynamic_price") or tariff.get("tariff_type") == "dynamic"
        return tariff.get("tariff_type") == "G11" and not dynamic

    def residents(self, user_id: UUID) -> int | None:
        """Liczba osób z profilu (potrzebna bojlerowi); None bez profilu."""
        profile = self.db.get(UserProfile, user_id)
        value = (profile.base_info or {}).get("number_of_residents") if profile else None
        return int(value) if value else None

    def base_info(self, user_id: UUID) -> dict:
        """Dane domu z profilu (rok budowy, metraż, liczba osób, lokalizacja); pusty słownik bez profilu."""
        profile = self.db.get(UserProfile, user_id)
        return dict(profile.base_info or {}) if profile else {}

    def get_template(self, user_id: UUID) -> PlanningTemplate | None:
        return self.db.get(PlanningTemplate, user_id)

    def save_template(self, user_id: UUID, devices: list[dict]) -> PlanningTemplate:
        template = self.get_template(user_id)
        if template is None:
            template = PlanningTemplate(user_id=user_id, devices=devices)
            self.db.add(template)
        else:
            template.devices = devices
            # Wprost, bo onupdate nie zadziała, gdy zapisano te same ustawienia (SQLAlchemy pomija wtedy UPDATE),
            # a „Ostatnio zapisano” ma pokazać czas ostatniego zapisu.
            template.updated_at = func.now()
        self.db.commit()
        self.db.refresh(template)
        return template
