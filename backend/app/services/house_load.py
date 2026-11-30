"""Zwykłe zużycie reszty domu o każdej porze dnia w rachunku z PV (ZP-121): ile prądu z paneli dom zużyje sam,
zanim cokolwiek zostanie dla urządzeń z planu.

- Z plików urządzeń: średnie zużycie urządzeń stałych (lodówka, światło, płyta…) z ostatnich dni.
- Z licznika: zużycie domu (pobór − oddanie + produkcja PV, jak na ekranie „Fotowoltaika”, `pv_insights.meter_day`)
  minus średnie zużycie urządzeń elastycznych z plików urządzeń (te układa plan albo liczy doba urządzeń spoza
  planu). Bez tego dom z plikiem urządzeń z samą pralką i autem miałby prawie całą produkcję jako nadwyżkę.

W każdej godzinie bierzemy większą z dwóch wartości: plik urządzeń z kompletem urządzeń daje to samo co licznik,
a niepełny plik uzupełnia licznik (po równo w kwadransach godziny).
"""

from datetime import date, datetime, timedelta

from app.providers.prices.base import local_day_bounds_utc
from app.services.plan_history import average_by_clock
from app.services.pv_insights import meter_day

SLOT = timedelta(minutes=15)
DEVICES = "devices"
METER = "meter"


def _quarters(day: date) -> list[datetime]:
    start, end = local_day_bounds_utc(day)
    return [start + index * SLOT for index in range(int((end - start) / SLOT))]


def rest_of_home(
    fixed: list[tuple[datetime, float]],
    flexible: list[tuple[datetime, float]],
    readings: dict,
    files_with_export: set,
    production: dict[date, dict[datetime, float]],
    days: int,
) -> tuple[dict[int, float], str]:
    """Średnie zużycie reszty domu (minuta zegarowa -> kWh w kwadransie) i skąd głównie jest (`devices`/`meter`).

    `readings`: odczyty licznika (czas lokalny -> pobór, oddanie, plik), `production`: produkcja PV z modelu
    w dniach licznika (kWh na kwadrans UTC; bez niej licznik bez oddania liczy się jak dom bez paneli)."""
    devices_average, _ = average_by_clock(fixed, days)
    meter_days = sorted({moment.date() for moment in readings})[-days:]
    house = []
    for day in meter_days:
        data = meter_day(_quarters(day), readings, production.get(day, {}), files_with_export)
        if data is not None:
            house.extend(data.consumption.items())
    if not house:
        return devices_average, DEVICES
    house_average, _ = average_by_clock(house, days)
    flexible_average, _ = average_by_clock(flexible, days)
    meter_rest = {
        minute: max(kwh - flexible_average.get(minute, 0.0), 0.0) for minute, kwh in house_average.items()
    }
    # Licznik bywa godzinowy (godzina rozłożona po równo na kwadranse), więc porównujemy godziny, a nie kwadranse:
    # większa z dwóch wartości w każdym kwadransie zawyżałaby godzinę. Urządzenia stałe zostają w swoich kwadransach,
    # a to, czego licznik pokazał w godzinie więcej, dzielimy po równo na jej kwadranse.
    minutes = set(devices_average) | set(meter_rest)
    by_hour: dict[int, list[int]] = {}
    for minute in minutes:
        by_hour.setdefault(minute // 60, []).append(minute)
    combined = {}
    for quarters in by_hour.values():
        devices_hour = sum(devices_average.get(minute, 0.0) for minute in quarters)
        missing = max(sum(meter_rest.get(minute, 0.0) for minute in quarters) - devices_hour, 0.0) / len(quarters)
        for minute in quarters:
            combined[minute] = devices_average.get(minute, 0.0) + missing
    source = METER if sum(meter_rest.values()) > sum(devices_average.values()) + 1e-9 else DEVICES
    return combined, source
