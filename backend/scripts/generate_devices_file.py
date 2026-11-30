"""Generuje syntetyczny plik urządzeń (JSON) zgodny z docs/devices-file-format.md.

Użycie (z katalogu projektu):
    python backend/scripts/generate_devices_file.py --out devices.json
    python backend/scripts/generate_devices_file.py --start 2026-10-01 --days 30 --seed 42 \
        --devices full --with-pv --weather backend/tests/fixtures/weather_demo_30d.json \
        --out backend/tests/fixtures/devices_demo_30d.json --meter-out backend/tests/fixtures/meter_pv_demo_30d.csv

Produkcja PV wynika z historycznej pogody (Open-Meteo, plik --weather; gdy go nie ma, generator pobiera
pogodę i zapisuje ją pod tą ścieżką). --meter-out zapisuje plik licznika (CSV Tauron) tego samego domu:
pobór i oddanie do sieci to suma urządzeń minus produkcja PV w każdym kwadransie.

Pompa ciepła zużywa tyle, ile wynika z modelu aplikacji (app/services/heat_pump_model.py, ZP-119): ciepło na
stopniodzień z roku budowy i metrażu (--year-built, --area-m2), ciepła woda z liczby osób (--residents), COP
zależny od temperatury. Temperatura godzinowa pochodzi z --weather, a bez niego ze średnich miesięcznych dla
Polski z losowymi wahaniami z dnia na dzień.
    python backend/scripts/generate_devices_file.py --from-meter backend/tests/fixtures/meter_demo_30d.csv \
        --out backend/tests/fixtures/devices_from_meter_demo_30d.json

Z --from-meter urządzenia są dopasowane do pliku licznika: w każdym odczycie licznika (kwadrans albo godzina)
suma ich energii równa się poborowi z licznika, a to, czego nie da się przypisać, bierze urządzenie „Inne”.
Licznik godzinowy nie mówi, jak pobór rozkładał się w godzinie, więc program pralki może zużyć więcej na początku
godziny, a mniej pod koniec, byle suma w godzinie się zgadzała. Z --with-water-heater dom ma też bojler, który
dogrzewa wodę rano i wieczorem z tego, co licznik pokazał w tych godzinach.

Dom do demo, w którym produkcja odbiega od pogody jak w prawdziwej instalacji, z autem ładowanym 2 razy w tygodniu:
    python backend/scripts/generate_devices_file.py --start 2026-06-01 --days 178 --seed 7 --with-pv \
        --weather pogoda.json --weather-error --ev-charges-per-week 2 --out dom.json --meter-out licznik.csv

Ten sam seed i te same parametry dają identyczny plik.
"""

import argparse
import json
import math
import random
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from pv_weather import DEFAULT_LATITUDE, DEFAULT_LONGITUDE, Array, Weather, day_production, fetch_weather

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))
from app.services.heat_pump_model import (  # noqa: E402
    HeatModel,
    building_model,
    heating_cop,
    heating_degree_days,
    hot_water_cop,
)

TZ = ZoneInfo("Europe/Warsaw")
SLOT = timedelta(minutes=15)
SLOT_HOURS = 0.25
# Środek Polski: wystarcza do wyznaczenia wschodu i zachodu słońca z dokładnością do kilkunastu minut.
LATITUDE = 52.0
LONGITUDE = 19.0

# Średnia temperatura miesięcy w środkowej Polsce (°C, w przybliżeniu norma 1991–2020), gdy nie ma pliku pogody.
CLIMATE_C = {1: -1.5, 2: -0.5, 3: 3.0, 4: 8.5, 5: 13.5, 6: 17.0, 7: 19.0, 8: 18.5, 9: 14.0, 10: 9.0, 11: 4.0, 12: 0.0}
DAILY_SWING_C = 3.5
ANOMALY_SD_C = 3.0
ANOMALY_PERSISTENCE = 0.7
HEAT_PUMP_DEVICE = "dev_hp_01"
HEAT_PUMP_POWER_KW = 4.5
HEAT_PUMP_BLOCK_HOURS = (0, 6, 12, 18)
DESIGN_TEMPERATURE_C = -18.0
DEFAULT_AREA_M2 = 120.0
DEFAULT_YEAR_BUILT = 2010
DEFAULT_RESIDENTS = 3
DARK_MONTHS = {10, 11, 12, 1, 2}
DEFAULT_ARRAYS = [Array(6.0, 35, 0)]

FIXED = {"mode": "fixed"}
DAYTIME_WINDOW = {"from": "07:00", "to": "22:00"}


def device(device_id, name, device_type, category, room, flexibility, max_power_kw=None, programs=None,
           tank_liters=None) -> dict:
    result = {
        "device_id": device_id, "device_name": name, "device_type": device_type, "device_category": category,
        "room": room,
    }
    if max_power_kw is not None:
        result["max_power_kw"] = max_power_kw
    if tank_liters is not None:
        result["tank_liters"] = tank_liters
    result["flexibility"] = flexibility
    if programs:
        result["programs"] = programs
    return result


def program(program_id, name, profile_kwh) -> dict:
    return {"program_id": program_id, "program_name": name, "duration_min": len(profile_kwh) * 15,
            "profile_kwh": profile_kwh}


DEVICES = [
    device("dev_wm_01", "Pralka Bosch", "washing_machine", "AGD", "bathroom",
           {"mode": "shiftable", "allowed_window": DAYTIME_WINDOW},
           programs=[program("cotton_60", "Bawełna 60°C", [0.45, 0.45, 0.30, 0.10, 0.10, 0.15, 0.20, 0.20]),
                     program("quick_40", "Szybkie 40°C", [0.35, 0.25, 0.10, 0.10])]),
    device("dev_td_01", "Suszarka do ubrań Electrolux", "tumble_dryer", "AGD", "bathroom",
           {"mode": "shiftable", "allowed_window": DAYTIME_WINDOW},
           programs=[program("cotton_dry", "Bawełna do szafy", [0.30, 0.35, 0.35, 0.35, 0.30, 0.25, 0.15, 0.05])]),
    device("dev_dw_01", "Zmywarka Siemens", "dishwasher", "AGD", "kitchen",
           {"mode": "shiftable", "allowed_window": {"from": "19:00", "to": "07:00"}},
           programs=[program("eco", "Eco",
                             [0.15, 0.15, 0.05, 0.03, 0.03, 0.03, 0.03, 0.03, 0.12, 0.12, 0.06, 0.05])]),
    device("dev_ev_01", "Ładowarka EV", "ev_charger", "Pojazd elektryczny", "garage",
           {"mode": "interruptible", "allowed_window": {"from": "17:00", "to": "07:00"}}, max_power_kw=3.7),
    device("dev_hp_01", "Pompa ciepła Panasonic", "heat_pump", "Ogrzewanie", "technical",
           {"mode": "shiftable", "max_shift_min": 60}, max_power_kw=4.5),
    device("dev_pv_01", "Instalacja PV 6 kWp", "pv_inverter", "OZE", "roof", FIXED, max_power_kw=6.0),
    # Tylko z --with-water-heater: pliki demo i przykład w aplikacji go nie mają (ZP-112).
    device("dev_wh_01", "Bojler elektryczny 80 l", "water_heater", "Ogrzewanie", "bathroom",
           {"mode": "shiftable", "max_shift_min": 120}, max_power_kw=2.0, tank_liters=80),
    device("dev_vent_01", "Rekuperator", "ventilation", "Ogrzewanie", "technical", FIXED, max_power_kw=0.08),
    device("dev_fr_01", "Lodówka Samsung", "fridge", "AGD", "kitchen", FIXED, max_power_kw=0.15),
    device("dev_hob_01", "Płyta indukcyjna", "induction_hob", "AGD", "kitchen", FIXED, max_power_kw=7.2),
    device("dev_ov_01", "Piekarnik elektryczny", "oven", "AGD", "kitchen", FIXED, max_power_kw=3.0),
    device("dev_mw_01", "Kuchenka mikrofalowa", "microwave", "AGD", "kitchen", FIXED, max_power_kw=1.2),
    device("dev_kt_01", "Czajnik elektryczny", "kettle", "AGD", "kitchen", FIXED, max_power_kw=2.2),
    device("dev_cm_01", "Ekspres do kawy", "coffee_machine", "AGD", "kitchen", FIXED, max_power_kw=1.5),
    device("dev_lt_01", "Oświetlenie salon", "light", "Oświetlenie", "living_room", FIXED, max_power_kw=0.12),
    device("dev_lt_02", "Oświetlenie kuchnia", "light", "Oświetlenie", "kitchen", FIXED, max_power_kw=0.08),
    device("dev_lt_03", "Oświetlenie sypialnia", "light", "Oświetlenie", "bedroom", FIXED, max_power_kw=0.06),
    device("dev_lt_04", "Oświetlenie łazienka", "light", "Oświetlenie", "bathroom", FIXED, max_power_kw=0.04),
    device("dev_lt_05", "Oświetlenie przedpokój", "light", "Oświetlenie", "other", FIXED, max_power_kw=0.03),
    device("dev_lt_06", "Oświetlenie ogród", "light", "Oświetlenie", "other", FIXED, max_power_kw=0.05),
    device("dev_tv_01", "Telewizor salon", "tv", "RTV/IT", "living_room", FIXED, max_power_kw=0.15),
    device("dev_pc_01", "Komputer gabinet", "computer", "RTV/IT", "office", FIXED, max_power_kw=0.25),
    device("dev_rt_01", "Router Wi-Fi", "router", "RTV/IT", "technical", FIXED, max_power_kw=0.012),
    device("dev_vc_01", "Odkurzacz", "vacuum_cleaner", "Inne", "other", FIXED, max_power_kw=1.6),
    device("dev_hd_01", "Suszarka do włosów", "hair_dryer", "Inne", "bathroom", FIXED, max_power_kw=2.0),
]
PV_DEVICE = "dev_pv_01"
WATER_HEATER_DEVICE = "dev_wh_01"
FULL_ONLY = {"dev_ev_01", "dev_hp_01", "dev_vent_01"}


def floor2(value: float) -> float:
    """Zaokrągla w dół do 0,01 kWh, żeby energia nigdy nie przekroczyła mocy maksymalnej."""
    return math.floor(value * 100 + 1e-9) / 100


def at(day: date, minutes: float) -> datetime:
    """Czas lokalny `minutes` od północy (może wypaść następnego dnia), zaokrąglony do kwadransa, w UTC."""
    local = datetime.combine(day, time(), TZ) + timedelta(minutes=round(minutes / 15) * 15)
    return local.astimezone(timezone.utc)


def sun_times(day: date) -> tuple[float, float]:
    """Wschód i zachód słońca jako czas zegarowy (minuty od północy), zgodnie z `at`."""
    n = day.timetuple().tm_yday
    declination = math.radians(23.44) * math.sin(2 * math.pi * (284 + n) / 365)
    latitude = math.radians(LATITUDE)
    cos_hour_angle = (math.sin(math.radians(-0.833)) - math.sin(latitude) * math.sin(declination)) / (
        math.cos(latitude) * math.cos(declination)
    )
    half_day = 4 * math.degrees(math.acos(max(-1.0, min(1.0, cos_hour_angle))))
    b = 2 * math.pi * (n - 81) / 364
    equation_of_time = 9.87 * math.sin(2 * b) - 7.53 * math.cos(b) - 1.5 * math.sin(b)
    noon = datetime.combine(day, time(), timezone.utc) + timedelta(minutes=720 - 4 * LONGITUDE - equation_of_time)
    local = [(noon + timedelta(minutes=sign * half_day)).astimezone(TZ) for sign in (-1, 1)]
    return tuple(moment.hour * 60 + moment.minute + moment.second / 60 for moment in local)


class House:
    """Zbiera akcje i pilnuje reguł: brak nakładania się akcji urządzenia i limit mocy przyłącza."""

    def __init__(self, start: datetime, end: datetime, max_grid_kw: float, devices: dict):
        self.start, self.end = start, end
        self.devices = devices
        self.load = [0.0] * int((end - start) / SLOT)
        self.limit = max_grid_kw * SLOT_HOURS
        self.busy = defaultdict(list)
        self.actions = []

    def add(self, device_id: str, start: datetime, profile: list[float], max_delay_slots: int = 0,
            deadline: datetime | None = None, **fields) -> datetime | None:
        """Dodaje akcję najwcześniej, jak się da (opóźniając o kwadranse). Zwraca jej koniec albo None."""
        if device_id not in self.devices or start < self.start:
            return None
        for delay in range(max_delay_slots + 1):
            begin = start + delay * SLOT
            end = begin + len(profile) * SLOT
            if end > self.end or (deadline and end > deadline):
                return None
            if self._fits(device_id, begin, end, profile):
                first = int((begin - self.start) / SLOT)
                for index, value in enumerate(profile):
                    self.load[first + index] += max(value, 0)
                self.busy[device_id].append((begin, end))
                self.actions.append({"device_id": device_id, "start": begin, "end": end, "deadline": deadline,
                                     **fields})
                return end
        return None

    def add_constant(self, device_id: str, start: datetime, end: datetime, energy: float, **kwargs):
        slots = int((end - start) / SLOT)
        if slots < 1 or energy < 0.01:
            return None
        return self.add(device_id, start, [energy / slots] * slots, energy=energy, **kwargs)

    def add_program(self, device_id: str, program_id: str, start: datetime, **kwargs):
        if device_id not in self.devices:
            return None
        profile = next(p["profile_kwh"] for p in self.devices[device_id]["programs"] if p["program_id"] == program_id)
        return self.add(device_id, start, profile, energy=round(sum(profile), 2), program_id=program_id, **kwargs)

    def _fits(self, device_id: str, begin: datetime, end: datetime, profile: list[float]) -> bool:
        if any(other_begin < end and begin < other_end for other_begin, other_end in self.busy[device_id]):
            return False
        first = int((begin - self.start) / SLOT)
        return all(value <= 0 or self.load[first + index] + value <= self.limit + 1e-9
                   for index, value in enumerate(profile))


@dataclass
class PvSetup:
    weather: Weather
    arrays: list[Array]
    inverter_kw: float
    rng: random.Random
    weather_error: bool = False


@dataclass
class HeatingSetup:
    model: HeatModel
    weather: Weather | None
    rng: random.Random


def heat_pump_power_kw(model: HeatModel) -> float:
    """Moc pompy dobrana do domu: ciepło przy temperaturze projektowej z zapasem; najmniej typowe 4,5 kW."""
    heat_kw = model.heat_per_hdd * heating_degree_days(DESIGN_TEMPERATURE_C) / 24
    needed = 1.25 * heat_kw / heating_cop(DESIGN_TEMPERATURE_C, model.floor_heating)
    return max(HEAT_PUMP_POWER_KW, math.ceil(needed * 2) / 2)


class Generator:
    def __init__(self, house: House, start: date, days: int, rng: random.Random, pv: PvSetup | None = None,
                 heating: HeatingSetup | None = None, ev_per_week: int | None = None):
        self.house, self.rng, self.pv, self.heating = house, rng, pv, heating
        # Ile razy w tygodniu ładujemy auto; bez opcji 3–4 razy (jak dotąd, ten sam plik dla tego samego seeda).
        self.ev_per_week = ev_per_week
        self.dates = [start + timedelta(days=offset) for offset in range(days)]
        self.weeks = [self._plan_week() for _ in range(math.ceil(days / 7))]
        self.anomalies = self._anomalies() if heating and heating.weather is None else {}

    def _anomalies(self) -> dict:
        """Odchyłka temperatury doby od średniej miesiąca: zimne i ciepłe okresy trwają kilka dni."""
        value, result = 0.0, {}
        for day in self.dates:
            value = ANOMALY_PERSISTENCE * value + self.heating.rng.gauss(0.0, ANOMALY_SD_C * math.sqrt(1 - ANOMALY_PERSISTENCE ** 2))
            result[day] = value
        return result

    def _plan_week(self) -> dict:
        rng = self.rng
        return {
            "home_office": set(rng.sample(range(7), 3)),
            "wash": set(rng.sample(range(7), rng.randint(2, 4))),
            "ev": set(rng.sample(range(7), self.ev_per_week or rng.randint(3, 4))),
            "oven": set(rng.sample(range(7), rng.randint(2, 3))),
            "vacuum": set(rng.sample(range(7), rng.randint(1, 2))),
        }

    def run(self) -> None:
        for index, day in enumerate(self.dates):
            week = self.weeks[index // 7]
            self._day(day, {name: index % 7 in offsets for name, offsets in week.items()})

    def _constant(self, device_id: str, day: date, start_min: float, end_min: float, average_kw: float,
                  max_delay_slots: int = 2) -> None:
        """Akcja ze stałą średnią mocą `average_kw`, przycięta do mocy maksymalnej urządzenia."""
        start, end = at(day, start_min), at(day, end_min)
        hours = (end - start) / timedelta(hours=1)
        if hours <= 0 or device_id not in self.house.devices:
            return
        max_energy = self.house.devices[device_id]["max_power_kw"] * hours
        self.house.add_constant(device_id, start, end, floor2(min(average_kw * hours, max_energy)),
                                max_delay_slots=max_delay_slots)

    def _short(self, device_id: str, day: date, start_min: float, low: float, high: float, slots: int = 1) -> None:
        """Krótka akcja (np. czajnik) o energii losowanej z przedziału."""
        start = at(day, start_min)
        self.house.add_constant(device_id, start, start + slots * SLOT, floor2(self.rng.uniform(low, high)),
                                max_delay_slots=2)

    def _day(self, day: date, plan: dict) -> None:
        rng = self.rng
        weekend = day.weekday() >= 5
        home_office = plan["home_office"] and not weekend
        commute = not weekend and not home_office
        wake = rng.choice([360, 375, 390]) if not weekend else rng.choice([450, 480, 510, 540])
        leave = wake + 75 if commute else None
        back = rng.choice([1020, 1035, 1050, 1065, 1080]) if commute else None
        bedtime = rng.choice([1350, 1365, 1380, 1395]) + (30 if weekend else 0)
        dinner = back + 30 if commute else rng.choice([1050, 1080, 1110])
        sunrise, sunset = sun_times(day)

        self._always_on(day)
        self._lights(day, wake, leave, back, bedtime, sunrise, sunset)
        self._kitchen(day, plan, wake, dinner, weekend, home_office or weekend)
        self._other_appliances(day, plan, wake, back, bedtime, weekend, home_office)
        self._laundry_and_dishes(day, plan, back, bedtime, dinner, weekend, home_office)
        self._heat_pump(day)
        self._ev(day, plan, back, weekend, home_office)
        self._pv(day)
        self._water_heater(day, wake, bedtime)

    def _water_heater(self, day: date, wake: float, bedtime: float) -> None:
        """Bojler dogrzewa wodę po porannych prysznicach i wieczorem; zimą więcej (zimniejsza woda z sieci).
        Losuje tylko z bojlerem w pliku, więc pliki bez niego są takie jak wcześniej."""
        if WATER_HEATER_DEVICE not in self.house.devices:
            return
        rng = self.rng
        power = self.house.devices[WATER_HEATER_DEVICE]["max_power_kw"]
        winter = 1.15 if day.month in DARK_MONTHS else 1.0
        for start_min, base_kwh in ((wake + 30, 1.6), (bedtime - 120, 1.9)):
            energy = floor2(base_kwh * winter * rng.uniform(0.85, 1.15))
            slots = math.ceil(energy / (power * SLOT_HOURS))
            start = at(day, start_min)
            self.house.add_constant(WATER_HEATER_DEVICE, start, start + slots * SLOT, energy, max_delay_slots=4)

    def _always_on(self, day: date) -> None:
        start, end = at(day, 0), at(day + timedelta(days=1), 0)
        hours = (end - start) / timedelta(hours=1)
        fridge = self.rng.uniform(0.92, 1.08) * (1.12 if day.month in (6, 7, 8) else 1.0)
        for device_id, daily_kwh in (("dev_fr_01", fridge), ("dev_rt_01", self.rng.uniform(0.26, 0.27)),
                                     ("dev_vent_01", self.rng.uniform(0.78, 0.88))):
            self.house.add_constant(device_id, start, end, floor2(daily_kwh * hours / 24))

    def _lights(self, day, wake, leave, back, bedtime, sunrise, sunset) -> None:
        rng = self.rng
        dark_morning = wake < sunrise + 20
        morning_end = min(sunrise + 20, leave if leave else wake + 120)
        evening = max(sunset - 15, back or 0)
        power = {device_id: d["max_power_kw"] for device_id, d in self.house.devices.items() if d["device_type"] == "light"}
        if dark_morning:
            for device_id, start in (("dev_lt_01", wake + 15), ("dev_lt_02", wake), ("dev_lt_05", wake)):
                self._constant(device_id, day, start, morning_end, power.get(device_id, 0) * rng.uniform(0.8, 0.95))
            self._constant("dev_lt_03", day, wake - 15, wake + 15, power.get("dev_lt_03", 0) * 0.9)
        self._constant("dev_lt_04", day, wake, wake + 45, power.get("dev_lt_04", 0) * 0.8)
        self._constant("dev_lt_04", day, bedtime - 60, bedtime - 15, power.get("dev_lt_04", 0) * 0.8)
        if evening < bedtime:
            self._constant("dev_lt_01", day, evening, bedtime, power.get("dev_lt_01", 0) * rng.uniform(0.8, 0.9))
            self._constant("dev_lt_02", day, evening, max(evening + 60, 1260), power.get("dev_lt_02", 0) * 0.75)
            self._constant("dev_lt_05", day, evening, bedtime - 30, power.get("dev_lt_05", 0) * 0.7)
        self._constant("dev_lt_03", day, bedtime - 45, bedtime + 15, power.get("dev_lt_03", 0) * 0.85)
        if sunset < 1365:
            self._constant("dev_lt_06", day, sunset, 1380, power.get("dev_lt_06", 0) * 0.98)

    def _kitchen(self, day, plan, wake, dinner, weekend, home_daytime) -> None:
        rng = self.rng
        self._short("dev_kt_01", day, wake + 15, 0.10, 0.13)
        self._short("dev_cm_01", day, wake + 30, 0.04, 0.06)
        if rng.random() < 0.5:
            self._short("dev_hob_01", day, wake + 30, 0.20, 0.30)
        if home_daytime:
            if rng.random() < 0.7:
                self._short("dev_mw_01", day, rng.choice([735, 765, 795]), 0.09, 0.13)
            if rng.random() < 0.7:
                self._short("dev_kt_01", day, rng.choice([840, 900, 960]), 0.09, 0.11)
            if rng.random() < 0.5:
                self._short("dev_cm_01", day, rng.choice([810, 870]), 0.03, 0.05)
        if weekend and rng.random() < 0.6:
            self._short("dev_hob_01", day, 780, 0.90, 1.10, slots=3)
        self._short("dev_hob_01", day, dinner, 0.85, 1.20, slots=3)
        if plan["oven"]:
            self._short("dev_ov_01", day, dinner + 15, 1.40, 1.80, slots=4)
        if rng.random() < 0.8:
            self._short("dev_kt_01", day, rng.choice([1170, 1200, 1230, 1260, 1290]), 0.10, 0.12)

    def _other_appliances(self, day, plan, wake, back, bedtime, weekend, home_office) -> None:
        rng = self.rng
        tv_start = rng.choice([1080, 1110, 1140]) if weekend else rng.choice([1170, 1200, 1230])
        self._constant("dev_tv_01", day, tv_start, bedtime - 15, 0.15 * 0.85)
        if home_office:
            self._constant("dev_pc_01", day, rng.choice([510, 525, 540]), rng.choice([960, 990, 1020]),
                           rng.uniform(0.13, 0.16))
        elif weekend and rng.random() < 0.5:
            start = rng.choice([900, 960, 1020])
            self._constant("dev_pc_01", day, start, start + 120, 0.18)
        if plan["vacuum"]:
            self._short("dev_vc_01", day, 600 if weekend or home_office else max(back or 0, 1110), 0.50, 0.60, slots=2)
        if not weekend or rng.random() < 0.6:
            self._short("dev_hd_01", day, wake + 15, 0.15, 0.22)

    def _laundry_and_dishes(self, day, plan, back, bedtime, dinner, weekend, home_office) -> None:
        rng = self.rng
        if plan["wash"]:
            if weekend:
                start = rng.choice([600, 630, 660, 690, 720])
            elif home_office:
                start = rng.choice([540, 570, 600, 630, 660, 690])
            else:
                start = back + rng.choice([30, 45, 60, 90])
            program_id = "cotton_60" if rng.random() < 0.6 else "quick_40"
            wash_end = self.house.add_program("dev_wm_01", program_id, at(day, start), max_delay_slots=8)
            if wash_end and rng.random() < 0.5:
                self.house.add_program("dev_td_01", "cotton_dry", wash_end + SLOT, max_delay_slots=4)
        # Zmywanie zaraz po kolacji kończy się przed północą, późne przechodzi na kolejną dobę.
        dishwasher_start = rng.choice([dinner + 60, dinner + 90, bedtime - 60, bedtime - 30])
        self.house.add_program("dev_dw_01", "eco", at(day, dishwasher_start), max_delay_slots=4)

    def _temperatures(self, quarters: list[datetime], day: date) -> list[float]:
        weather = self.heating.weather
        if weather is not None:
            return [weather.temperature_c[weather.hour_index(moment)] for moment in quarters]
        base = CLIMATE_C[day.month] + self.anomalies[day]
        return [
            base - DAILY_SWING_C * math.cos(2 * math.pi * (moment.astimezone(TZ).hour + moment.astimezone(TZ).minute / 60 - 3) / 24)
            for moment in quarters
        ]

    def _heat_pump(self, day: date) -> None:
        """Pompa ciepła z modelu: ogrzewanie rozłożone na kwadranse według tego, jak zimno jest w danej chwili,
        i ciepła woda rano i wieczorem; prąd to ciepło przez COP przy temperaturze kwadransu. Cztery bloki na dobę
        (od 0, 6, 12 i 18), każdy przycięty do mocy pompy i limitu przyłącza."""
        if HEAT_PUMP_DEVICE not in self.house.devices or self.heating is None:
            return
        model, rng = self.heating.model, self.heating.rng
        day_start, day_end = at(day, 0), at(day + timedelta(days=1), 0)
        quarters = [day_start + index * SLOT for index in range(int((day_end - day_start) / SLOT))]
        temperatures = self._temperatures(quarters, day)
        mean = sum(temperatures) / len(temperatures)
        space_heat = model.heat_per_hdd * heating_degree_days(mean) * rng.uniform(0.88, 1.12)
        weights = [max(18.0 - value, 0.5) for value in temperatures]
        total_weight = sum(weights)
        energy = [
            space_heat * weight / total_weight / heating_cop(value, model.floor_heating)
            for weight, value in zip(weights, temperatures)
        ]
        hot_water = model.hot_water_kwh * rng.uniform(0.85, 1.15)
        for start_min, share in ((rng.choice([330, 345, 360, 375, 390]), 0.6), (rng.choice([1110, 1140, 1170, 1200]), 0.4)):
            first = int((at(day, start_min) - day_start) / SLOT)
            for index in range(first, min(first + 4, len(quarters))):
                energy[index] += hot_water * share / 4 / hot_water_cop(temperatures[index])
        cap = self.house.devices[HEAT_PUMP_DEVICE]["max_power_kw"] * SLOT_HOURS
        offset = int((day_start - self.house.start) / SLOT)
        values = [
            floor2(max(0.0, min(value, cap, self.house.limit - self.house.load[offset + index])))
            for index, value in enumerate(energy)
        ]
        bounds = [int((at(day, hour * 60) - day_start) / SLOT) for hour in HEAT_PUMP_BLOCK_HOURS] + [len(values)]
        for first, last in zip(bounds, bounds[1:]):
            while first < last and values[first] == 0:
                first += 1
            while last > first and values[last - 1] == 0:
                last -= 1
            profile = values[first:last]
            if sum(profile) >= 0.05:
                self.house.add(HEAT_PUMP_DEVICE, day_start + first * SLOT, profile, energy=round(sum(profile), 2),
                               profile_kwh=profile)

    def _ev(self, day, plan, back, weekend, home_office) -> None:
        if not plan["ev"] or "dev_ev_01" not in self.house.devices:
            return
        rng = self.rng
        if weekend:
            plugged_min = rng.choice([840, 900, 960, 1020])
        elif home_office:
            plugged_min = rng.choice([1080, 1110, 1140, 1170])
        else:
            plugged_min = back + rng.choice([0, 15])
        next_day = day + timedelta(days=1)
        departure = rng.choice([390, 420, 450]) if next_day.weekday() < 5 else rng.choice([540, 570, 600])
        plugged_in, deadline = at(day, plugged_min), at(next_day, departure)
        energy = floor2(rng.uniform(6.0, 15.0))
        slots = math.ceil(energy / (self.house.devices["dev_ev_01"]["max_power_kw"] * SLOT_HOURS))
        start = plugged_in + (SLOT if rng.random() < 0.25 else timedelta(0))
        self.house.add("dev_ev_01", start, [energy / slots] * slots, max_delay_slots=96, deadline=deadline,
                       energy=energy, plugged_in=plugged_in)

    def _pv(self, day: date) -> None:
        if PV_DEVICE not in self.house.devices or self.pv is None:
            return
        day_start, day_end = at(day, 0), at(day + timedelta(days=1), 0)
        production = day_production(self.pv.weather, self.pv.arrays, self.pv.inverter_kw, day_start, day_end,
                                     self.pv.rng, self.pv.weather_error)
        # + 0.0 zamienia -0.0 na 0.0
        profile = [-round(value, 2) + 0.0 for value in production]
        first = 0
        while profile and profile[0] == 0:
            profile.pop(0)
            first += 1
        while profile and profile[-1] == 0:
            profile.pop()
        if profile:
            self.house.add(PV_DEVICE, day_start + first * SLOT, profile, energy=round(sum(profile), 2),
                           profile_kwh=profile)


OTHER_DEVICE_ID = "dev_other_01"
METER_DECIMALS = 3
# Urządzenia o dużej mocy dostają akcje tam, gdzie licznik pokazuje nadwyżkę poboru; pozostałe
# dostają energię w swoich porach dnia, a resztę bierze urządzenie „Inne”.
SPIKES = (  # (urządzenie, okna w minutach od północy, maks. liczba kwadransów, minimalny pobór w kwadransie)
    ("dev_hob_01", ((390, 540), (720, 840), (1020, 1230)), 3, 0.15),
    ("dev_kt_01", ((360, 540), (780, 1020), (1140, 1380)), 1, 0.08),
    ("dev_mw_01", ((420, 540), (720, 840), (1080, 1200)), 1, 0.08),
    ("dev_cm_01", ((360, 600), (780, 960)), 1, 0.04),
    ("dev_hd_01", ((360, 480),), 1, 0.10),
)
LIGHT_WINDOWS = {
    "dev_lt_01": ((360, 480), (1020, 1410)),
    "dev_lt_02": ((360, 480), (1020, 1320)),
    "dev_lt_03": ((360, 420), (1260, 1440)),
    "dev_lt_04": ((360, 480), (1260, 1380)),
    "dev_lt_05": ((360, 480), (1020, 1380)),
    "dev_lt_06": ((1140, 1380),),
}


def floor3(value: float) -> float:
    """Zaokrągla w dół do 0,001 kWh, żeby urządzenia nigdy nie przekroczyły licznika."""
    return math.floor(value * 1000 + 1e-9) / 1000


def read_meter(path: str) -> tuple[datetime, datetime, list[float], int]:
    """Pobór z licznika w kwadransach UTC całych dób lokalnych pliku, wczytany parserami aplikacji, i liczba
    kwadransów w jednym odczycie (1 dla licznika 15-minutowego, 4 dla godzinowego)."""
    sys.path.insert(0, str(BACKEND_DIR))
    from app.parsers import EXPORTED_KWH, KWH, TIMESTAMP_START, parse_energy_file

    with open(path, "rb") as handle:
        parsed = parse_energy_file(handle)
    if parsed.devices is not None:
        raise SystemExit("--from-meter wymaga pliku z licznika (CSV), a nie pliku urządzeń.")
    if parsed.data[EXPORTED_KWH].sum() > 0:
        print("Uwaga: plik licznika ma energię oddaną do sieci; generator dzieli tylko pobór.", file=sys.stderr)

    per_record = parsed.resolution_minutes // 15
    local = defaultdict(float)
    for start, kwh in zip(parsed.data[TIMESTAMP_START], parsed.data[KWH]):
        for index in range(per_record):
            local[start.to_pydatetime() + index * SLOT] += float(kwh) / per_record
    period_start = datetime.combine(min(local).date(), time(), TZ).astimezone(timezone.utc)
    period_end = datetime.combine(max(local).date() + timedelta(days=1), time(), TZ).astimezone(timezone.utc)
    naive = [
        (period_start + index * SLOT).astimezone(TZ).replace(tzinfo=None)
        for index in range(int((period_end - period_start) / SLOT))
    ]
    # Powtórzona godzina przy zmianie czasu ma w pliku licznika jeden odczyt na dwa kwadranse UTC.
    repeats = Counter(naive)
    return period_start, period_end, [local.get(moment, 0.0) / repeats[moment] for moment in naive], per_record


class MeterHouse:
    """Rozdziela pobór z licznika na urządzenia, nigdy nie przekraczając licznika w żadnym kwadransie.

    Sumy liczy math.fsum: wbudowane sum() od Pythona 3.12 sumuje liczby zmiennoprzecinkowe inaczej,
    a od drobnych różnic zależy wybór startu akcji, więc plik wynikowy różniłby się między wersjami.
    """

    def __init__(self, start: datetime, end: datetime, meter: list[float], devices: dict, block: int = 1):
        self.start, self.end, self.devices = start, end, devices
        self.remaining = list(meter)
        # Kwadranse jednego odczytu licznika: w ich obrębie liczy się tylko suma (licznik godzinowy: 4).
        self.block = block
        self.days = [(start + index * SLOT).astimezone(TZ).date() for index in range(len(meter))]
        self.filled = defaultdict(lambda: [0.0] * len(meter))
        self.busy = defaultdict(list)
        self.actions = []

    def span(self, day: date, from_min: int, to_min: int) -> range:
        """Kwadranse od `from_min` do `to_min` minut od północy doby `day` (koniec może wypaść następnego dnia)."""
        first = int((at(day, from_min) - self.start) / SLOT)
        last = int((at(day, to_min) - self.start) / SLOT)
        return range(max(0, first), min(len(self.remaining), last))

    def clock_minutes(self, index: int) -> int:
        local = (self.start + index * SLOT).astimezone(TZ)
        return local.hour * 60 + local.minute

    def _cap(self, device_id: str) -> float:
        return self.devices[device_id]["max_power_kw"] * SLOT_HOURS

    def _free(self, device_id: str, first: int, last: int) -> bool:
        return all(last <= begin or end <= first for begin, end in self.busy[device_id])

    def _blocks(self, first: int, profile: list[float]) -> dict[int, float]:
        """Energia profilu w każdym odczycie licznika (numer pierwszego kwadransu odczytu -> kWh)."""
        used: dict[int, float] = defaultdict(float)
        for offset, value in enumerate(profile):
            used[(first + offset) // self.block * self.block] += value
        return used

    def _fits(self, first: int, profile: list[float]) -> bool:
        if self.block == 1:
            return all(self.remaining[first + i] >= value - 1e-9 for i, value in enumerate(profile))
        for start, energy in self._blocks(first, profile).items():
            if math.fsum(self.remaining[start:start + self.block]) < energy - 1e-9:
                return False
        return True

    def _take(self, device_id: str, first: int, profile: list[float], **fields) -> dict:
        for offset, value in enumerate(profile):
            self.remaining[first + offset] -= value
        if self.block > 1:
            # Licznik zna tylko sumę odczytu: to, co zostało, rozkładamy po równo na jego kwadranse.
            for start in self._blocks(first, profile):
                indices = range(start, min(start + self.block, len(self.remaining)))
                left = max(math.fsum(self.remaining[index] for index in indices), 0.0)
                share = floor3(left / len(indices))
                for index in indices:
                    self.remaining[index] = share
                # Reszta z zaokrąglenia w ostatnim kwadransie: suma odczytu zostaje taka jak w liczniku.
                self.remaining[indices[-1]] = round(left - share * (len(indices) - 1), 6)
        self.busy[device_id].append((first, first + len(profile)))
        action = {"device_id": device_id, "start": self.start + first * SLOT,
                  "end": self.start + (first + len(profile)) * SLOT, "deadline": None, **fields}
        self.actions.append(action)
        return action

    def program(self, device_id: str, program_id: str, window: range) -> int | None:
        """Program w kształcie z pliku tam, gdzie licznik ma na niego miejsce; wybiera start z największym poborem."""
        if device_id not in self.devices:
            return None
        profile = next(p["profile_kwh"] for p in self.devices[device_id]["programs"] if p["program_id"] == program_id)
        best, best_score = None, -1.0
        for first in window:
            last = first + len(profile)
            if last > len(self.remaining) or not self._free(device_id, first, last):
                continue
            if self._fits(first, profile):
                score = math.fsum(self.remaining[first:last])
                if score > best_score:
                    best, best_score = first, score
        if best is None:
            return None
        self._take(device_id, best, profile, energy=round(math.fsum(profile), 2), program_id=program_id)
        return best + len(profile)

    def heating(self, device_id: str, energy: float, window: range) -> int | None:
        """Grzanie pełną mocą urządzenia (bojler) w miejscu z największym poborem, w którym licznik je mieści."""
        if device_id not in self.devices:
            return None
        cap = self._cap(device_id)
        slots = max(1, math.ceil(energy / cap - 1e-9))
        profile = [floor3(min(cap, energy - index * cap)) for index in range(slots)]
        best, best_score = None, -1.0
        for first in window:
            last = first + slots
            if last > len(self.remaining) or not self._free(device_id, first, last) or not self._fits(first, profile):
                continue
            score = math.fsum(self.remaining[first:last])
            if score > best_score:
                best, best_score = first, score
        if best is None:
            return None
        self._take(device_id, best, profile, energy=round(math.fsum(profile), METER_DECIMALS), profile_kwh=profile)
        return best + slots

    def run(self, device_id: str, window: range, threshold: float, min_slots: int, max_slots: int,
            min_energy: float) -> dict | None:
        """Akcja z własnym profilem w najmocniejszym ciągu kwadransów z poborem ≥ threshold, do mocy urządzenia."""
        if device_id not in self.devices:
            return None
        cap = self._cap(device_id)
        runs, current = [], []
        for index in window:
            if self.remaining[index] < threshold:
                if current:
                    runs.append(current)
                current = []
            else:
                current.append(index)
        if current:
            runs.append(current)
        best = None
        for indices in runs:
            if len(indices) < min_slots:
                continue
            length = min(max_slots, len(indices))
            for first in indices[:len(indices) - length + 1]:
                if not self._free(device_id, first, first + length):
                    continue
                profile = [floor3(min(self.remaining[index], cap)) for index in range(first, first + length)]
                energy = math.fsum(profile)
                if energy >= min_energy and (best is None or energy > best[1] + 1e-9):
                    best = (first, energy, profile)
        if best is None:
            return None
        first, energy, profile = best
        return self._take(device_id, first, profile, energy=round(energy, METER_DECIMALS), profile_kwh=profile)

    def fill(self, device_id: str, indices, kwh_per_slot: float) -> None:
        """Stały pobór urządzenia w podanych kwadransach, ograniczony mocą urządzenia i licznikiem."""
        if device_id not in self.devices:
            return
        cap = self._cap(device_id)
        for index in indices:
            value = floor3(min(kwh_per_slot, cap - self.filled[device_id][index], self.remaining[index]))
            if value > 0:
                self.filled[device_id][index] += value
                self.remaining[index] -= value

    def finish(self) -> None:
        """Zamienia stały pobór na akcje (ciągi kwadransów w obrębie doby) i oddaje resztę urządzeniu „Inne”."""
        for device_id, values in self.filled.items():
            first = None
            for index in range(len(values) + 1):
                on = index < len(values) and values[index] > 0
                if first is not None and (not on or self.days[index] != self.days[first]):
                    profile = [round(value, METER_DECIMALS) for value in values[first:index]]
                    self._record(device_id, first, profile)
                    first = None
                if on and first is None:
                    first = index
        by_day = defaultdict(list)
        for index, day in enumerate(self.days):
            by_day[day].append(index)
        peak = 0.0
        for indices in by_day.values():
            profile = [round(max(self.remaining[index], 0.0), METER_DECIMALS) for index in indices]
            if math.fsum(profile) > 0:
                self._record(OTHER_DEVICE_ID, indices[0], profile)
                peak = max(peak, max(profile))
        self.devices[OTHER_DEVICE_ID]["max_power_kw"] = max(0.1, math.ceil(peak / SLOT_HOURS * 10) / 10)

    def _record(self, device_id: str, first: int, profile: list[float]) -> None:
        self.actions.append({"device_id": device_id, "start": self.start + first * SLOT,
                             "end": self.start + (first + len(profile)) * SLOT, "deadline": None,
                             "energy": round(math.fsum(profile), METER_DECIMALS), "profile_kwh": profile})


def split_meter(house: MeterHouse, rng: random.Random) -> None:
    days = sorted(set(house.days))
    for day in days:
        whole_day = house.span(day, 0, 1440)
        summer = 1.12 if day.month in (6, 7, 8) else 1.0
        for device_id, daily_kwh in (("dev_fr_01", rng.uniform(0.92, 1.08) * summer), ("dev_rt_01", 0.265),
                                     ("dev_vent_01", rng.uniform(0.78, 0.88))):
            house.fill(device_id, whole_day, daily_kwh / 96)

    if WATER_HEATER_DEVICE in house.devices:
        water = random.Random(rng.random())
        for day in days:
            # Bojler dogrzewa wodę po porannych prysznicach i wieczorem, tam gdzie licznik ma na to miejsce.
            for start, end, base_kwh in ((360, 600, 1.4), (1080, 1380, 1.7)):
                house.heating(WATER_HEATER_DEVICE, base_kwh * water.uniform(0.85, 1.15), house.span(day, start, end))

    for day in days:
        if rng.random() < 0.5:
            program_id = "cotton_60" if rng.random() < 0.6 else "quick_40"
            wash_end = house.program("dev_wm_01", program_id, house.span(day, 420, 1320))
            if wash_end is not None and rng.random() < 0.5:
                house.program("dev_td_01", "cotton_dry", range(wash_end, min(wash_end + 12, len(house.remaining))))
        house.program("dev_dw_01", "eco", house.span(day, 1140, 1860))
        session = house.run("dev_ev_01", house.span(day, 1020, 1860), 0.5, 4, 20, 3.0)
        if session:
            # Sesja zaczyna się przy podłączeniu auta; auto ma być gotowe rano.
            session["plugged_in"] = session["start"]
            session["deadline"] = max(session["end"], at(day + timedelta(days=1), 420))
        # Piekarnik tylko w części dni i przy poborze ponad typową moc pompy ciepła (ok. 1,6 kW).
        if rng.random() < 0.4:
            house.run("dev_ov_01", house.span(day, 960, 1260), 0.55, 2, 4, 1.0)
        for _ in range(2):
            house.run("dev_hp_01", house.span(day, 0, 1440), 0.2, 4, 28, 1.0)

    for day in days:
        weekend = day.weekday() >= 5
        sunrise, sunset = sun_times(day)
        for device_id, windows in LIGHT_WINDOWS.items():
            if device_id not in house.devices:
                continue
            dark = [index for start, end in windows for index in house.span(day, start, end)
                    if not sunrise + 30 <= house.clock_minutes(index) < sunset - 30]
            house.fill(device_id, dark, house.devices[device_id]["max_power_kw"] * 0.9 * SLOT_HOURS)
        house.fill("dev_tv_01", house.span(day, 600 if weekend else 1080, 1410), 0.15 * 0.85 * SLOT_HOURS)
        house.fill("dev_pc_01", house.span(day, 900, 1020) if weekend else house.span(day, 510, 1020), 0.15 * SLOT_HOURS)
        for device_id, windows, slots, minimum in SPIKES:
            for start, end in windows:
                house.run(device_id, house.span(day, start, end), minimum, 1, slots, minimum)
        if weekend:
            house.run("dev_vc_01", house.span(day, 600, 720), 0.2, 1, 2, 0.2)
    house.finish()


def generate_from_meter(meter_path: str, seed: int, device_set: str, with_water_heater: bool = False) -> str:
    start, end, meter, block = read_meter(meter_path)
    devices = {
        d["device_id"]: dict(d) for d in DEVICES
        if d["device_id"] != PV_DEVICE
        and (d["device_id"] != WATER_HEATER_DEVICE or with_water_heater)
        and (device_set == "full" or d["device_id"] not in FULL_ONLY)
    }
    devices[OTHER_DEVICE_ID] = device(OTHER_DEVICE_ID, "Inne urządzenia", "other", "Inne", "other", FIXED, max_power_kw=0.1)
    house = MeterHouse(start, end, meter, devices, block)
    split_meter(house, random.Random(seed))
    document = build_document(house)
    match_meter(document, start, meter, block)
    return dump(document, decimals=METER_DECIMALS) + "\n"


def _milli(value: float) -> int:
    return round(value * 1000)


def _shares(total: int, weights: list[float]) -> list[int]:
    """`total` (Wh) rozdzielone proporcjonalnie do wag metodą największych reszt; bez wag po równo."""
    weights = [max(weight, 0.0) for weight in weights]
    if math.fsum(weights) <= 0:
        weights = [1.0] * len(weights)
    scale = math.fsum(weights)
    exact = [total * weight / scale for weight in weights]
    parts = [math.floor(value) for value in exact]
    order = sorted(range(len(weights)), key=lambda index: exact[index] - parts[index], reverse=True)
    for index in order[: total - sum(parts)]:
        parts[index] += 1
    return parts


def match_meter(document: dict, start: datetime, meter: list[float], block: int) -> None:
    """Domyka każdy odczyt licznika co do 0,001 kWh: profile urządzeń zaokrąglone do 0,001 kWh (tak je czyta
    aplikacja), a „Inne” bierze resztę odczytu. Bez tego zaokrąglenia w kwadransach dawały ±0,002 kWh na godzinę
    i plik urządzeń miał inny pobór niż plik licznika. Gdy urządzenia po zaokrągleniu przekraczają odczyt,
    brakujące Wh zabieramy największym kwadransom urządzeń stałych."""
    devices = {item["device_id"]: item for item in document["devices"]}
    programs = {
        (item["device_id"], program["program_id"]): program["profile_kwh"]
        for item in document["devices"] for program in item.get("programs", [])
    }
    used = [0] * len(meter)
    fixed: dict[int, list[tuple[dict, int]]] = defaultdict(list)
    other_at: dict[int, tuple[dict, int]] = {}

    def first_index(action: dict) -> int:
        return int((datetime.fromisoformat(action["action_start"]).astimezone(timezone.utc) - start) / SLOT)

    for action in document["energy_usage"]:
        first = first_index(action)
        if action["device_id"] == OTHER_DEVICE_ID:
            for offset in range(len(action["profile_kwh"])):
                other_at[first + offset] = (action, offset)
            continue
        if "profile_kwh" in action:
            action["profile_kwh"] = [round(value, METER_DECIMALS) for value in action["profile_kwh"]]
            profile = action["profile_kwh"]
        else:
            profile = programs[(action["device_id"], action["program_id"])]
        is_fixed = "profile_kwh" in action and devices[action["device_id"]]["flexibility"]["mode"] == "fixed"
        for offset, value in enumerate(profile):
            index = first + offset
            if 0 <= index < len(meter):
                used[index] += _milli(value)
                if is_fixed:
                    fixed[index].append((action, offset))

    for begin in range(0, len(meter), block):
        indices = range(begin, min(begin + block, len(meter)))
        left = _milli(math.fsum(meter[index] for index in indices)) - sum(used[index] for index in indices)
        while left < 0:
            candidates = [(action, offset) for index in indices for action, offset in fixed[index]
                          if action["profile_kwh"][offset] > 0]
            if not candidates:
                raise ValueError(f"Urządzenia przekraczają odczyt licznika w kwadransie {begin}.")
            action, offset = max(candidates, key=lambda item: item[0]["profile_kwh"][item[1]])
            take = min(_milli(action["profile_kwh"][offset]), -left)
            action["profile_kwh"][offset] = round(action["profile_kwh"][offset] - take / 1000, METER_DECIMALS)
            left += take
        slots = [index for index in indices if index in other_at]
        if not slots:
            continue
        weights = [other_at[index][0]["profile_kwh"][other_at[index][1]] for index in slots]
        for index, part in zip(slots, _shares(left, weights)):
            action, offset = other_at[index]
            action["profile_kwh"][offset] = part / 1000
    peak = 0.0
    for action in document["energy_usage"]:
        if "profile_kwh" in action:
            action["energy_kwh"] = round(math.fsum(action["profile_kwh"]), METER_DECIMALS)
            if action["device_id"] == OTHER_DEVICE_ID:
                peak = max(peak, max(action["profile_kwh"], default=0.0))
    devices[OTHER_DEVICE_ID]["max_power_kw"] = max(0.1, math.ceil(peak / SLOT_HOURS * 10) / 10)


def local_iso(moment: datetime) -> str:
    return moment.astimezone(TZ).isoformat()


def build_document(house: House) -> dict:
    actions = sorted(house.actions, key=lambda action: (action["start"], action["device_id"]))
    width = max(4, len(str(len(actions))))
    energy_usage = []
    for number, action in enumerate(actions, start=1):
        entry = {"action_id": f"act_{number:0{width}d}", "device_id": action["device_id"]}
        if "program_id" in action:
            entry["program_id"] = action["program_id"]
        if "plugged_in" in action:
            entry["plugged_in"] = local_iso(action["plugged_in"])
        entry["action_start"] = local_iso(action["start"])
        entry["action_end"] = local_iso(action["end"])
        entry["energy_kwh"] = action["energy"]
        if "profile_kwh" in action:
            entry["profile_kwh"] = action["profile_kwh"]
        if action["deadline"]:
            entry["deadline"] = local_iso(action["deadline"])
        energy_usage.append(entry)
    return {
        "period": {"start": local_iso(house.start), "end": local_iso(house.end)},
        "devices": list(house.devices.values()),
        "energy_usage": energy_usage,
    }


def dump(value, indent: int = 0, key: str | None = None, decimals: int = 2) -> str:
    """JSON w układzie pliku przykładowego: krótkie obiekty i listy liczb w jednej linii."""
    pad = "  " * indent
    if isinstance(value, dict):
        if key == "allowed_window" or (key == "flexibility" and value == FIXED):
            return "{ " + ", ".join(f"{json.dumps(k)}: {dump(v, 0, k, decimals)}" for k, v in value.items()) + " }"
        items = [f"{pad}  {json.dumps(k, ensure_ascii=False)}: {dump(v, indent + 1, k, decimals)}"
                 for k, v in value.items()]
        return "{\n" + ",\n".join(items) + f"\n{pad}}}"
    if isinstance(value, list):
        if value and all(isinstance(item, (int, float)) for item in value):
            numbers = [f"{item:.{decimals}f}" for item in value]
            rows = [", ".join(numbers[i:i + 12]) for i in range(0, len(numbers), 12)]
            return "[" + (",\n" + " " * (len(pad) + len(json.dumps(key)) + 3)).join(rows) + "]"
        items = [f"{pad}  {dump(item, indent + 1, decimals=decimals)}" for item in value]
        return "[\n" + ",\n".join(items) + f"\n{pad}]"
    if key == "energy_kwh":
        return f"{value:.{decimals}f}"
    return json.dumps(value, ensure_ascii=False)


def pv_device(arrays: list[Array], inverter_kw: float) -> dict:
    total = round(sum(array.kwp for array in arrays), 3)
    return {**next(d for d in DEVICES if d["device_id"] == PV_DEVICE),
            "device_name": f"Instalacja PV {total:g} kWp", "max_power_kw": inverter_kw}


def build_house(start: date, days: int, seed: int, device_set: str, max_grid_kw: float,
                with_water_heater: bool = False, pv: PvSetup | None = None, weather: Weather | None = None,
                area_m2: float = DEFAULT_AREA_M2, year_built: int = DEFAULT_YEAR_BUILT,
                residents: int = DEFAULT_RESIDENTS, ev_per_week: int | None = None) -> House:
    devices = {
        d["device_id"]: d for d in DEVICES
        if (d["device_id"] != PV_DEVICE or pv) and (device_set == "full" or d["device_id"] not in FULL_ONLY)
        and (d["device_id"] != WATER_HEATER_DEVICE or with_water_heater)
    }
    if pv:
        devices[PV_DEVICE] = pv_device(pv.arrays, pv.inverter_kw)
    heating = None
    if HEAT_PUMP_DEVICE in devices:
        model = building_model(year_built, area_m2, residents, hot_water=not with_water_heater)
        heating = HeatingSetup(model, weather, random.Random(f"heat-{seed}"))
        devices[HEAT_PUMP_DEVICE] = {**devices[HEAT_PUMP_DEVICE], "max_power_kw": heat_pump_power_kw(model)}
    period_start = datetime.combine(start, time(), TZ).astimezone(timezone.utc)
    period_end = datetime.combine(start + timedelta(days=days), time(), TZ).astimezone(timezone.utc)
    house = House(period_start, period_end, max_grid_kw, devices)
    Generator(house, start, days, random.Random(seed), pv, heating=heating, ev_per_week=ev_per_week).run()
    return house


METER_HEADER = "Nr platnika;Nr punktu poboru energii;Rodzaj energii;Data i godzina;Strefa;Wartosc[kWh/kvar];Kompletnosc[%]"
METER_PREFIX = "10000002;590000000000001235"


def _zone(local_start: datetime) -> int:
    minutes = local_start.hour * 60 + local_start.minute
    return 1 if 360 <= minutes < 780 or 900 <= minutes < 1320 else 2


def _end_label(local_start: datetime, end: datetime) -> str:
    """Koniec kwadransu w zapisie licznika: przy cofnięciu zegara godzina 02:00–03:00 ma dwa razy 02:15…03:00."""
    wall_clock = local_start.replace(tzinfo=None) + SLOT
    return max(wall_clock, end.astimezone(TZ).replace(tzinfo=None)).strftime("%d.%m.%Y %H:%M")


def build_meter_csv(house: House) -> str:
    """Licznik domu: w każdym kwadransie pobór urządzeń minus produkcja PV, rozdzielone na pobór i oddanie."""
    production = [0.0] * len(house.load)
    for action in house.actions:
        if action["device_id"] == PV_DEVICE:
            first = int((action["start"] - house.start) / SLOT)
            for index, value in enumerate(action["profile_kwh"]):
                production[first + index] -= value
    lines = [METER_HEADER]
    for index, consumption in enumerate(house.load):
        local_start = (house.start + index * SLOT).astimezone(TZ)
        label = _end_label(local_start, house.start + (index + 1) * SLOT)
        balance = consumption - production[index]
        for kind, value in (("Pobór energii czynnej", max(balance, 0.0)), ("Oddanie energii czynnej", max(-balance, 0.0))):
            amount = f"{value:.3f}".replace(".", ",")
            lines.append(f"{METER_PREFIX};{kind};{label};{_zone(local_start)};{amount};100")
    return "\n".join(lines) + "\n"


def load_weather(args, parser, arrays: list[Array]) -> Weather:
    """Pogoda godzinowa z pliku --weather; gdy pliku nie ma, pobiera ją z Open-Meteo i zapisuje."""
    period_start = datetime.combine(args.start, time(), TZ).astimezone(timezone.utc)
    period_end = datetime.combine(args.start + timedelta(days=args.days), time(), TZ).astimezone(timezone.utc)
    path = Path(args.weather)
    if path.exists():
        weather = Weather.load(path)
        if (round(weather.latitude, 1), round(weather.longitude, 1)) != (round(args.latitude, 1), round(args.longitude, 1)):
            parser.error(f"Plik pogody {path} jest dla {weather.latitude}, {weather.longitude}, a dom dla "
                         f"{args.latitude}, {args.longitude}; podaj inny plik albo usuń ten, żeby pobrać pogodę.")
    else:
        print(f"Pobieram pogodę z Open-Meteo do {path}")
        weather = fetch_weather(args.latitude, args.longitude, period_start, period_end, arrays or DEFAULT_ARRAYS)
        path.write_text(weather.to_json(), encoding="utf-8", newline="\n")
    if not weather.covers(period_start, period_end, [array.key for array in arrays]):
        parser.error(f"Plik pogody {path} nie obejmuje całego okresu albo wszystkich grup paneli; usuń go, "
                     "żeby pobrać pogodę ponownie.")
    return weather


def load_pv(args, weather: Weather) -> PvSetup:
    arrays = pv_arrays(args)
    inverter_kw = args.inverter_kw or round(sum(array.kwp for array in arrays), 3)
    return PvSetup(weather, arrays, inverter_kw, random.Random(f"pv-{args.seed}"), args.weather_error)


def pv_arrays(args) -> list[Array]:
    return [Array.parse(text) for text in args.pv_array] if args.pv_array else DEFAULT_ARRAYS


def main() -> int:
    parser = argparse.ArgumentParser(description="Generator syntetycznego pliku urządzeń (JSON).")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 10, 1), help="pierwsza doba (RRRR-MM-DD)")
    parser.add_argument("--days", type=int, default=30, help="liczba dób (domyślnie 30)")
    parser.add_argument("--seed", type=int, default=42, help="ziarno losowania (domyślnie 42)")
    parser.add_argument("--devices", choices=["standard", "full"], default="full",
                        help="standard: bez EV, pompy ciepła i rekuperatora; full: wszystkie urządzenia")
    parser.add_argument("--with-pv", action="store_true", help="dodaje instalację PV (produkcja z pogody, wymaga --weather)")
    parser.add_argument("--weather", metavar="PLIK",
                        help="pogoda godzinowa (JSON); gdy pliku nie ma, generator pobiera ją z Open-Meteo i zapisuje")
    parser.add_argument("--latitude", type=float, default=DEFAULT_LATITUDE, help="szerokość domu (domyślnie Wrocław)")
    parser.add_argument("--longitude", type=float, default=DEFAULT_LONGITUDE, help="długość domu (domyślnie Wrocław)")
    parser.add_argument("--pv-array", action="append", metavar="KWP/NACHYLENIE/AZYMUT",
                        help="grupa paneli, np. 4/35/0 (można podać kilka; domyślnie 6/35/0)")
    parser.add_argument("--inverter-kw", type=float, help="moc falownika (domyślnie suma kWp)")
    parser.add_argument("--weather-error", action="store_true",
                        help="produkcja odbiega od pogody z archiwum jak w prawdziwej instalacji: dzienny błąd "
                             "zależny od zachmurzenia (ok. 5–30%%) i rzadkie kilkugodzinne przerwy falownika")
    parser.add_argument("--ev-charges-per-week", type=int, choices=range(1, 8), metavar="1-7",
                        help="ile razy w tygodniu ładujemy auto (domyślnie losowo 3–4)")
    parser.add_argument("--with-water-heater", action="store_true", help="dodaje bojler elektryczny (water_heater)")
    parser.add_argument("--area-m2", type=float, default=DEFAULT_AREA_M2,
                        help=f"ogrzewana powierzchnia domu (domyślnie {DEFAULT_AREA_M2:g} m²)")
    parser.add_argument("--year-built", type=int, default=DEFAULT_YEAR_BUILT,
                        help=f"rok budowy domu (domyślnie {DEFAULT_YEAR_BUILT})")
    parser.add_argument("--residents", type=int, default=DEFAULT_RESIDENTS,
                        help=f"liczba mieszkańców (domyślnie {DEFAULT_RESIDENTS})")
    parser.add_argument("--max-grid-kw", type=float, default=9.0, help="limit mocy przyłącza (domyślnie 9 kW)")
    parser.add_argument("--from-meter", metavar="PLIK",
                        help="plik licznika (CSV, np. Tauron); okres i pobór pochodzą z niego, bez PV")
    parser.add_argument("--out", required=True, help="ścieżka pliku wynikowego")
    parser.add_argument("--meter-out", metavar="PLIK", help="zapisuje też plik licznika (CSV Tauron) tego domu")
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days musi być dodatnie")
    if args.from_meter and args.with_pv:
        parser.error("--from-meter nie obsługuje jeszcze PV (--with-pv)")
    if args.from_meter and args.meter_out:
        parser.error("--from-meter już ma plik licznika; --meter-out jest dla domu generowanego od zera")
    if args.with_pv and not args.weather:
        parser.error("--with-pv wymaga --weather PLIK (pogoda z Open-Meteo, pobierana, gdy pliku nie ma)")
    if (args.pv_array or args.inverter_kw or args.weather_error) and not args.with_pv:
        parser.error("--pv-array, --inverter-kw i --weather-error wymagają --with-pv")
    if args.ev_charges_per_week and (args.from_meter or args.devices != "full"):
        parser.error("--ev-charges-per-week działa dla domu generowanego od zera z --devices full (z autem)")
    if args.area_m2 <= 0 or args.residents < 0 or not 1800 < args.year_built <= 2027:
        parser.error("--area-m2 musi być dodatnie, --residents nieujemne, a --year-built od 1801 do 2027")

    if args.from_meter:
        content = generate_from_meter(args.from_meter, args.seed, args.devices, args.with_water_heater)
    else:
        try:
            weather = load_weather(args, parser, pv_arrays(args) if args.with_pv else []) if args.weather else None
        except ValueError as error:
            parser.error(str(error))
        pv = load_pv(args, weather) if args.with_pv else None
        house = build_house(args.start, args.days, args.seed, args.devices, args.max_grid_kw,
                            args.with_water_heater, pv, weather, args.area_m2, args.year_built, args.residents,
                            ev_per_week=args.ev_charges_per_week)
        content = dump(build_document(house)) + "\n"
        if args.meter_out:
            with open(args.meter_out, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(build_meter_csv(house))
            print(f"Zapisano {args.meter_out}")
    with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
    print(f"Zapisano {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
