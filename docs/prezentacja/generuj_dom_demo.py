"""Dom demo (plik 4_dom_demo_2026_caly_rok.json): generator z repozytorium z bardziej zróżnicowanym domem.

Zmiany względem backend/scripts/generate_devices_file.py:
- auto 3-4 razy w tygodniu po 8-18 kWh (czasem 18-26 kWh przed wyjazdem), ładowane po powrocie, z timera
  w nocy, w dzień (praca zdalna, weekend) albo rano; ładowarka 11 kW jak w pliku z licznika (1_licznik_Tauron_2025.csv);
- pralka, suszarka i zmywarka startują o różnych porach: rano, w południe, po kolacji, późno wieczorem;
- więcej urządzeń stałych: zamrażarka, laptop, telewizor w sypialni, konsola, grzejnik łazienkowy (chłodne dni),
  akwarium, klimatyzator latem, robot koszący;
- okna urządzeń takie jak w 2_urzadzenia_z_licznika.json (te same device_id na jednym koncie).

Uruchomienie w kontenerze backendu (generator jest w /app/scripts), z katalogu głównego repozytorium.
Ta komenda odtwarza zawartość pliku 4_dom_demo_2026_caly_rok.json (ten sam seed daje ten sam plik):
    docker compose run --rm --no-deps -v ./docs/prezentacja:/demo backend python /demo/generuj_dom_demo.py \
        --start 2026-01-01 --days 333 --seed 21 --devices full --with-pv --with-water-heater --max-grid-kw 17 \
        --weather /demo/pogoda_wroclaw_2026.json --out /demo/dom_demo.json
"""

import math
import sys
from datetime import timedelta

sys.path.insert(0, "/app/scripts")
import generate_devices_file as g  # noqa: E402

FIXED = {"mode": "fixed"}
for d in g.DEVICES:
    if d["device_id"] == "dev_ev_01":
        d["max_power_kw"] = 11.0
    elif d["device_id"] == "dev_dw_01":
        d["flexibility"] = {"mode": "shiftable", "allowed_window": {"from": "10:00", "to": "07:00"}}
    elif d["device_id"] == "dev_hp_01":
        d["flexibility"] = {"mode": "shiftable", "max_shift_min": 180}
g.DEVICES += [
    g.device("dev_fz_01", "Zamrażarka", "freezer", "AGD", "other", FIXED, max_power_kw=0.12),
    g.device("dev_pc_02", "Laptop", "computer", "RTV/IT", "living_room", FIXED, max_power_kw=0.07),
    g.device("dev_tv_02", "Telewizor sypialnia", "tv", "RTV/IT", "bedroom", FIXED, max_power_kw=0.08),
    g.device("dev_gc_01", "Konsola do gier", "tv", "RTV/IT", "living_room", FIXED, max_power_kw=0.2),
    g.device("dev_eh_01", "Grzejnik łazienkowy", "electric_heater", "Ogrzewanie", "bathroom", FIXED, max_power_kw=0.6),
    g.device("dev_aq_01", "Akwarium 200 l", "other", "Inne", "living_room", FIXED, max_power_kw=0.15),
    g.device("dev_ac_01", "Klimatyzator przenośny", "other", "Inne", "bedroom", FIXED, max_power_kw=1.0),
    g.device("dev_rm_01", "Robot koszący", "other", "Inne", "other", FIXED, max_power_kw=0.03),
]

original_always_on = g.Generator._always_on
original_other = g.Generator._other_appliances


def _always_on(self, day):
    original_always_on(self, day)
    start, end = g.at(day, 0), g.at(day + timedelta(days=1), 0)
    self.house.add_constant("dev_fz_01", start, end, g.floor2(self.rng.uniform(0.6, 0.75)))
    winter = day.month in (11, 12, 1, 2, 3)
    self.house.add_constant("dev_aq_01", start, end, g.floor2(self.rng.uniform(1.1, 1.4) if winter else self.rng.uniform(0.7, 0.9)))


def _other_appliances(self, day, plan, wake, back, bedtime, weekend, home_office):
    original_other(self, day, plan, wake, back, bedtime, weekend, home_office)
    rng = self.rng
    evening = back or rng.choice([1020, 1080])
    if rng.random() < 0.6:
        start = rng.choice([evening + 60, 1200, 1230])
        self._constant("dev_pc_02", day, start, start + rng.choice([60, 90, 120]), 0.05)
    if home_office and rng.random() < 0.5:
        self._constant("dev_pc_02", day, rng.choice([480, 510]), rng.choice([720, 780]), 0.045)
    if rng.random() < 0.45:
        self._constant("dev_tv_02", day, bedtime - 60, bedtime + 15, 0.07)
    if weekend and rng.random() < 0.6:
        start = rng.choice([600, 660, 840, 900, 960])
        self._constant("dev_gc_01", day, start, start + rng.choice([90, 120, 180]), 0.15)
    elif rng.random() < 0.25:
        start = rng.choice([1200, 1230, 1260])
        self._constant("dev_gc_01", day, start, start + rng.choice([60, 90]), 0.15)
    if day.month in (6, 7, 8) and rng.random() < 0.45:
        start = rng.choice([780, 840, 900, 1320])
        self._constant("dev_ac_01", day, start, start + rng.choice([120, 180, 240]), rng.uniform(0.5, 0.8))
    if 4 <= day.month <= 10 and day.weekday() in (1, 4) and rng.random() < 0.8:
        self._constant("dev_rm_01", day, 600, 600 + rng.choice([180, 240]), 0.025)
    if day.month in (10, 11, 12, 1, 2, 3, 4) and rng.random() < (0.7 if day.month != 4 else 0.35):
        self._constant("dev_eh_01", day, wake - 15, wake + rng.choice([30, 45, 60]), 0.5)


def _laundry_and_dishes(self, day, plan, back, bedtime, dinner, weekend, home_office):
    rng = self.rng
    home = weekend or home_office
    if plan["wash"]:
        if home:
            start = rng.choice([510, 570, 630, 690, 750, 810, 900, 1110, 1200])
        else:
            start = rng.choice([back + 30, back + 60, back + 90, 1260, 1290, 390])
        program_id = "cotton_60" if rng.random() < 0.6 else "quick_40"
        wash_end = self.house.add_program("dev_wm_01", program_id, g.at(day, start), max_delay_slots=8)
        if wash_end and rng.random() < 0.5:
            self.house.add_program("dev_td_01", "cotton_dry", wash_end + g.SLOT, max_delay_slots=4)
    roll = rng.random()
    if home and roll < 0.3:
        start = rng.choice([780, 840, 900, 960])
    elif roll < 0.45:
        start = rng.choice([480, 510, 540]) if home else bedtime - 30
    elif roll < 0.8:
        start = rng.choice([dinner + 45, dinner + 60, dinner + 90])
    else:
        start = rng.choice([bedtime - 30, bedtime, 1410])
    self.house.add_program("dev_dw_01", "eco", g.at(day, start), max_delay_slots=4)
    if weekend and rng.random() < 0.35:
        self.house.add_program("dev_dw_01", "eco", g.at(day, rng.choice([810, 840, 870])), max_delay_slots=4)


def _ev(self, day, plan, back, weekend, home_office):
    if not plan["ev"] or "dev_ev_01" not in self.house.devices:
        return
    rng = self.rng
    home = weekend or home_office
    arrival = back if back else rng.choice([1020, 1080, 1140])
    roll = rng.random()
    if roll < 0.4:
        start = arrival + rng.choice([0, 15, 30])
    elif roll < 0.6:
        start = rng.choice([1320, 1350, 1380])
    elif roll < 0.85 and home:
        start = rng.choice([600, 660, 720, 780, 840])
    elif roll < 0.85:
        start = rng.choice([1260, 1290])
    else:
        start = rng.choice([450, 480, 510]) if home else arrival + 15
    next_day = day + timedelta(days=1)
    departure = rng.choice([390, 420, 450]) if next_day.weekday() < 5 else rng.choice([540, 570, 600])
    trip = weekend and rng.random() < 0.3
    energy = g.floor2(rng.uniform(18.0, 26.0) if trip else rng.uniform(8.0, 18.0))
    slots = math.ceil(energy / (self.house.devices["dev_ev_01"]["max_power_kw"] * g.SLOT_HOURS))
    begin = g.at(day, start)
    deadline = g.at(next_day, departure)
    self.house.add("dev_ev_01", begin, [energy / slots] * slots, max_delay_slots=8, deadline=deadline,
                   energy=energy, plugged_in=begin)


g.Generator._always_on = _always_on
g.Generator._other_appliances = _other_appliances
g.Generator._laundry_and_dishes = _laundry_and_dishes
g.Generator._ev = _ev
sys.exit(g.main())
