"""Harmonogramowanie akcji urządzeń: najtańsze rozmieszczenie przy cenach kwadransów (docs/scheduling.md).

Czysta funkcja bez bazy i bez wiedzy o taryfach. Ta sama służy do poprawy historycznego okresu
i do planu na przyszłość: różni je tylko to, skąd pochodzą akcje i ceny.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, timezone

from app.parsers.device_records import DeviceRecord
from app.providers.prices.base import MARKET_TIMEZONE
from app.services.pv_balance import HouseBalance, hour_of


SLOT = timedelta(minutes=15)
SLOT_HOURS = 0.25
SLOT_MINUTES = 15
# Doba ma najwyżej 100 kwadransów, a start musi zostać w tej samej dobie.
MAX_SLOTS_IN_DAY = 100
MAX_PASSES = 3
POWER_TOLERANCE_KWH = 1e-9
# Energia sesji EV po rozłożeniu może różnić się od oryginału tylko o błąd zaokrągleń.
ENERGY_TOLERANCE_KWH = 1e-6
# Plan EV musi być tańszy od oryginału co najmniej o tyle (zł), inaczej zostaje ładowanie z pliku.
COST_TOLERANCE = 1e-6
# Ładowarka nie ładuje poniżej 6 A na fazę: 1 faza ok. 1,4 kW, 3 fazy ok. 4,1 kW. Ładowarka do 7,4 kW (32 A
# na jednej fazie) jest 1-fazowa, mocniejsza 3-fazowa; plik nie podaje liczby faz ładowania.
EV_MIN_CURRENT_A = 6
PHASE_VOLTAGE_V = 230
SINGLE_PHASE_MAX_KW = 7.4
# Suszarka startująca najwyżej tyle po końcu prania jest z nim powiązana.
DRYER_AFTER_WASH = timedelta(minutes=60)

FIXED = "fixed"
SHIFTABLE = "shiftable"
# Energia sesji (ładowanie EV) rozłożona na dowolne kwadranse okna sesji, z przerwami.
INTERRUPTIBLE = "interruptible"

MOVED = "moved"
UNCHANGED = "unchanged"
CONFLICT = "conflict"

MISSING_PRICES = "missing_prices"
OUTSIDE_WINDOW = "outside_window"
GRID_LIMIT = "grid_limit"
OTHER_DAY = "other_day"
DEVICE_BUSY = "device_busy"


@dataclass(frozen=True)
class TimeWindow:
    """Pora dnia w czasie lokalnym; `start` późniejszy niż `end` oznacza okno przez północ."""

    start: time
    end: time

    def contains(self, moment: time) -> bool:
        if self.start == self.end:
            return True
        if self.start < self.end:
            return self.start <= moment < self.end
        return moment >= self.start or moment < self.end


@dataclass
class ScheduleAction:
    action_id: str
    device_id: str
    start: datetime
    profile_kwh: list[float]
    mode: str = FIXED
    program_id: str | None = None
    allowed_window: TimeWindow | None = None
    max_shift_min: int | None = None
    # Akcja przesuwa się razem ze wskazaną, o to samo przesunięcie (np. suszarka z praniem).
    after_action_id: str | None = None
    # Tylko INTERRUPTIBLE: okno sesji [window_start, window_end) i najwięcej kWh w jednym kwadransie.
    window_start: datetime | None = None
    window_end: datetime | None = None
    max_slot_kwh: float | None = None
    # Najmniejsza moc ładowania × 0,25 h: kwadrans z mniejszym zapasem pod limitem nie nadaje się do ładowania.
    min_slot_kwh: float = 0.0
    # Tylko obciążenie domu do limitu przyłącza (produkcja PV, akcje z doby przed albo po okresie):
    # nie przesuwa się, nie ma kosztu i nie trafia do wyniku.
    load_only: bool = False
    # Plan na jutro (ZP-112): dozwolone starty (UTC) wyliczone z przedziałów użytkownika i zakresu planu.
    # Zastępują `allowed_window`, `max_shift_min` i zasadę tej samej doby; `start` to start bazowy.
    allowed_starts: frozenset[datetime] | None = None
    # Tylko INTERRUPTIBLE: kwadranse (UTC), w których sesja może pobierać energię, np. kilka przedziałów
    # podłączenia auta; bez tego cały zakres [window_start, window_end).
    allowed_slots: frozenset[datetime] | None = None


@dataclass
class ScheduledAction:
    action_id: str
    device_id: str
    program_id: str | None
    original_start: datetime
    start: datetime
    end: datetime
    # Profil od `start`; dla INTERRUPTIBLE z zerami w przerwach ładowania.
    profile_kwh: list[float]
    cost_before: float | None
    cost_after: float | None
    status: str
    reason: str | None = None
    # Profil od `original_start`; różni się od `profile_kwh` tylko dla INTERRUPTIBLE.
    original_profile_kwh: list[float] | None = None

    def __post_init__(self):
        if self.original_profile_kwh is None:
            self.original_profile_kwh = self.profile_kwh


@dataclass
class ScheduleResult:
    actions: list[ScheduledAction]
    # Bez akcji, dla których brakuje cen: inaczej porównanie byłoby niepełne.
    cost_before: float
    cost_after: float

    @property
    def conflicts(self) -> list[ScheduledAction]:
        return [action for action in self.actions if action.status == CONFLICT]


@dataclass
class _Group:
    """Akcje przesuwane razem: pojedyncza akcja albo łańcuch, np. pranie i suszarka."""

    actions: list[ScheduleAction]
    offset: int = 0
    placed: bool = False
    reason: str | None = None
    energy_kwh: float = field(init=False)
    movable: bool = field(init=False)
    max_offset: int = field(init=False)

    def __post_init__(self):
        self.energy_kwh = sum(sum(action.profile_kwh) for action in self.actions)
        self.movable = all(action.mode == SHIFTABLE for action in self.actions)
        limits = [action.max_shift_min // SLOT_MINUTES for action in self.actions if action.max_shift_min is not None]
        self.max_offset = min(limits, default=MAX_SLOTS_IN_DAY)

    def offsets(self) -> Iterable[int]:
        """Przesunięcia do sprawdzenia: w `max_shift_min` i w tym samym wystąpieniu okna co oryginał.

        Okno 19:00-7:00 obejmuje też 3:00 tego samego dnia, ale to noc wcześniejsza: bez tego zmywarka
        z wieczora przeskoczyłaby na noc przed kolacją. Akcje z `allowed_starts` mają przesunięcia
        wprost z dozwolonych startów (wspólne dla całej grupy, bo grupa przesuwa się razem).
        """
        explicit = [action for action in self.actions if action.allowed_starts is not None]
        if explicit:
            common = None
            for action in explicit:
                offsets = {int((start - action.start) / SLOT) for start in action.allowed_starts}
                common = offsets if common is None else common & offsets
            return sorted(common | {0})
        low, high = -self.max_offset, self.max_offset
        for action in self.actions:
            window = action.allowed_window
            if window is None or not window.contains(_local_time(action.start)):
                continue
            in_window = lambda offset: window.contains(_local_time(action.start + offset * SLOT))  # noqa: E731
            below = next((offset for offset in range(-1, low - 1, -1) if not in_window(offset)), low - 1)
            above = next((offset for offset in range(1, high + 1) if not in_window(offset)), high + 1)
            low, high = below + 1, above - 1
        return range(low, high + 1)

    def slots(self, offset: int):
        """Pary (urządzenie, początek kwadransa, kWh) dla grupy przesuniętej o `offset` kwadransów."""
        for action in self.actions:
            start = action.start + offset * SLOT
            for index, kwh in enumerate(action.profile_kwh):
                yield action.device_id, start + index * SLOT, kwh


def _utc(moment: datetime) -> datetime:
    return moment.astimezone(timezone.utc)


def _local_date(moment: datetime) -> date:
    return moment.astimezone(MARKET_TIMEZONE).date()


def _local_time(moment: datetime) -> time:
    return moment.astimezone(MARKET_TIMEZONE).time()


def _cost(start: datetime, profile_kwh: list[float], prices: dict) -> float | None:
    """Koszt profilu; kwadrans bez energii (przerwa w ładowaniu) nie potrzebuje ceny."""
    total = 0.0
    for index, kwh in enumerate(profile_kwh):
        if not kwh:
            continue
        price = prices.get(start + index * SLOT)
        if price is None:
            return None
        total += price * kwh
    return total


def _slot_ceil(moment: datetime) -> datetime:
    """Początek pierwszego pełnego kwadransa od `moment`."""
    seconds = moment.timestamp() % SLOT.total_seconds()
    return moment + timedelta(seconds=SLOT.total_seconds() - seconds) if seconds else moment


def _profile_from(plan: dict[datetime, float]) -> tuple[datetime, list[float]]:
    """Plan kwadransów jako start i profil z zerami w przerwach."""
    start, last = min(plan), max(plan)
    return start, [plan.get(start + index * SLOT, 0.0) for index in range(int((last - start) / SLOT) + 1)]


def _groups(actions: list[ScheduleAction]) -> list[_Group]:
    by_id = {action.action_id: action for action in actions}

    def root(action: ScheduleAction) -> str:
        while action.after_action_id in by_id:
            action = by_id[action.after_action_id]
        return action.action_id

    members = defaultdict(list)
    for action in actions:
        members[root(action)].append(action)
    return [_Group(group_actions) for group_actions in members.values()]


@dataclass
class _Session:
    """Sesja INTERRUPTIBLE: energia rozkładana na najtańsze kwadranse okna, plan to kwadrans -> kWh."""

    action: ScheduleAction
    reason: str | None = None
    original: dict[datetime, float] = field(init=False)
    plan: dict[datetime, float] = field(init=False)
    energy_kwh: float = field(init=False)

    def __post_init__(self):
        self.original = {
            self.action.start + index * SLOT: kwh for index, kwh in enumerate(self.action.profile_kwh) if kwh
        }
        self.plan = dict(self.original)
        self.energy_kwh = sum(self.action.profile_kwh)

    @property
    def max_slot_kwh(self) -> float:
        # Bez mocy urządzenia: najwięcej tyle, ile sesja pobrała w swoim najmocniejszym kwadransie.
        if self.action.max_slot_kwh is not None:
            return self.action.max_slot_kwh
        return max(self.action.profile_kwh)

    def slots(self):
        """Kwadranse planu jak w `_Group.slots`: (urządzenie, kwadrans, kWh)."""
        return ((self.action.device_id, slot, kwh) for slot, kwh in self.plan.items())

    def window_slots(self):
        slot, end = _slot_ceil(self.action.window_start), self.action.window_end
        allowed = self.action.allowed_slots
        while slot + SLOT <= end:
            if allowed is None or slot in allowed:
                yield slot
            slot += SLOT


class _NoPlaceLeft(Exception):
    """Grupa nie ma dozwolonego miejsca, bo jej oryginalne miejsce zajęła inna grupa."""


class _Plan:
    """Bieżące rozmieszczenie: zajęte kwadranse urządzeń i obciążenie domu."""

    def __init__(self, prices: dict, max_grid_kw: float | None, retry_without_place: bool,
                 balance: HouseBalance | None = None):
        self.prices = prices
        self.retry_without_place = retry_without_place
        self.slot_limit_kwh = None if max_grid_kw is None else max_grid_kw * SLOT_HOURS
        self.busy = defaultdict(set)
        self.load = defaultdict(float)
        # Z prognozą PV (ZP-121) koszt to zmiana rachunku domu w godzinach, a nie cena kwadransu razy energia.
        self.balance = balance
        # Zużycie ułożonych akcji (bez obciążenia `load_only`): przy PV od niego zależy, ile zostaje nadwyżki.
        self.planned = defaultdict(float)
        # Grupy, które algorytm przesuwa; bez nich zostaje obciążenie, którego ułożenie nie zmieni.
        self.movable: list[_Group] = []

    def _occupy(self, slots: Iterable[tuple[str, datetime, float]], planned: bool = True) -> None:
        """Zajmuje kwadranse (urządzenie, kwadrans, kWh): urządzenie jest w nich zajęte, a dom obciążony."""
        for device_id, slot, kwh in slots:
            self.busy[device_id].add(slot)
            self.load[slot] += kwh
            if planned:
                self.planned[slot] += kwh

    def _free(self, slots: Iterable[tuple[str, datetime, float]]) -> None:
        for device_id, slot, kwh in slots:
            self.busy[device_id].discard(slot)
            self.load[slot] -= kwh
            self.planned[slot] -= kwh

    def place(self, group: _Group) -> None:
        group.placed = True
        self._occupy(group.slots(group.offset))

    def release(self, group: _Group) -> None:
        group.placed = False
        self._free(group.slots(group.offset))

    def place_session(self, session: _Session) -> None:
        self._occupy(session.slots())

    def release_session(self, session: _Session) -> None:
        self._free(session.slots())

    def _occupied(self, group: _Group) -> bool:
        return any(slot in self.busy[device_id] for device_id, slot, _ in group.slots(group.offset))

    def rejection(self, group: _Group, offset: int) -> str | None:
        """Powód, dla którego grupy nie można ustawić z tym przesunięciem; None, gdy można."""
        added = defaultdict(float)
        for action in group.actions:
            if action.allowed_starts is not None:
                # Plan na jutro (ZP-112): dozwolone starty wprost, akcja może przechodzić przez północ.
                if action.start + offset * SLOT not in action.allowed_starts:
                    return OUTSIDE_WINDOW
                continue
            # Start zostaje w dobie oryginału, a ostatni kwadrans w dobie startu albo w dobie, w której
            # kończył się w pliku: akcja z jednej doby nie przechodzi przez północ, a ta, która w pliku
            # przez nią przechodzi, może dalej albo zmieścić się w całości przed północą.
            start_day = _local_date(action.start)
            last = action.start + max(len(action.profile_kwh) - 1, 0) * SLOT
            if (
                _local_date(action.start + offset * SLOT) != start_day
                or _local_date(last + offset * SLOT) not in (start_day, _local_date(last))
            ):
                return OTHER_DAY
        for action in group.actions:
            window = action.allowed_window
            start = action.start + offset * SLOT
            if window and not all(
                window.contains(_local_time(start + index * SLOT)) for index in range(len(action.profile_kwh))
            ):
                return OUTSIDE_WINDOW
        for device_id, slot, kwh in group.slots(offset):
            if slot in self.busy[device_id]:
                return DEVICE_BUSY
            if slot not in self.prices:
                return MISSING_PRICES
            added[slot] += kwh
        if self.slot_limit_kwh is not None:
            for slot, kwh in added.items():
                if self.load[slot] + kwh > self.slot_limit_kwh + POWER_TOLERANCE_KWH:
                    return GRID_LIMIT
        return None

    def cost(self, group: _Group, offset: int) -> float:
        if self.balance is not None:
            added = defaultdict(float)
            for _, slot, kwh in group.slots(offset):
                added[slot] += kwh
            return self.balance.delta(self.planned, added)
        return sum(self.prices[slot] * kwh for _, slot, kwh in group.slots(offset))

    def improve(self, group: _Group) -> bool:
        """Ustawia grupę w najtańszym dozwolonym miejscu. Zwraca True, gdy zmieniła położenie."""
        previous = group.offset
        if group.placed:
            self.release(group)
        options = [
            offset for offset in group.offsets()
            if self.rejection(group, offset) is None
        ]
        if options:
            group.offset = min(options, key=lambda offset: (round(self.cost(group, offset), 6), abs(offset), offset))
            group.reason = None
        else:
            group.reason = self.rejection(group, previous)
            if self.retry_without_place and (self._occupied(group) or group.reason == GRID_LIMIT):
                raise _NoPlaceLeft
        self.place(group)
        return group.offset != previous

    def fill(self, session: _Session) -> None:
        """Rozkłada energię sesji na najtańsze wolne kwadranse okna; przy równej cenie na wcześniejsze.

        Kwadrans przyjmuje najwyżej moc urządzenia × 0,25 h i tyle, ile zostało pod limitem przyłącza.
        Gdy energia się nie mieści, sesja zostaje w oryginalnym kształcie z powodem konfliktu.
        """
        self.release_session(session)
        plan, remaining, grid_bound = self._spread(session, self.load)
        if remaining > ENERGY_TOLERANCE_KWH or not plan:
            # Ułożenie od nowa z rezerwacją oryginałów pomaga tylko wtedy, gdy miejsce zabrały przesuwane grupy.
            # Sesja, która nie mieści się nawet bez nich (np. moc umowna niższa niż samo ładowanie),
            # zostaje konfliktem i nie psuje ułożenia reszty domu.
            retry = self.retry_without_place and self._fits_without_movable(session)
            session.plan = dict(session.original)
            session.reason = GRID_LIMIT if grid_bound else MISSING_PRICES
            self.place_session(session)
            if retry:
                raise _NoPlaceLeft
            return
        # Plan bez oszczędności (np. płaska cena) zostawia ładowanie jak w pliku, zamiast zmieniać samą moc,
        # ale tylko gdy oryginał mieści się pod limitem: inne urządzenia mogły już zająć jego kwadranse.
        keep_original = (
            self._fits(session.original)
            and self._cost_of(plan) >= self._cost_of(session.original) - COST_TOLERANCE
        )
        session.plan = dict(session.original) if keep_original else plan
        session.reason = None
        self.place_session(session)

    def _room(self, session: _Session, load: dict, slot: datetime) -> tuple[float, bool]:
        """Ile sesja może wziąć w kwadransie (moc urządzenia i zapas pod limitem) i czy ogranicza to limit."""
        room = session.max_slot_kwh
        if self.slot_limit_kwh is None:
            return room, False
        headroom = self.slot_limit_kwh - load[slot]
        return min(room, headroom), headroom < room

    def _spread(self, session: _Session, load: dict) -> tuple[dict[datetime, float], float, bool]:
        """Zachłanny rozkład energii sesji przy danym obciążeniu domu: (plan, energia bez miejsca, czy brakło limitu)."""
        device_id = session.action.device_id
        candidates = [slot for slot in session.window_slots() if slot in self.prices and slot not in self.busy[device_id]]
        if self.balance is not None:
            return self._spread_with_pv(session, load, candidates)
        candidates.sort(key=lambda slot: (round(self.prices[slot], 6), slot))
        remaining, plan, grid_bound = session.energy_kwh, {}, False
        for slot in candidates:
            if remaining <= ENERGY_TOLERANCE_KWH:
                break
            room, bound = self._room(session, load, slot)
            grid_bound = grid_bound or bound
            # Poniżej minimalnej mocy ładowarka nie ładuje; ostatnia porcja może być mniejsza (krótsze ładowanie).
            if room < session.action.min_slot_kwh - POWER_TOLERANCE_KWH:
                continue
            take = min(room, remaining)
            if take > POWER_TOLERANCE_KWH:
                plan[slot] = take
                remaining -= take
        return plan, remaining, grid_bound

    def _spread_with_pv(self, session: _Session, load: dict, candidates: list[datetime]):
        """Jak `_spread`, ale kolejny kwadrans to ten, w którym kWh ładowania najmniej podnosi rachunek domu:
        nadwyżka paneli w godzinie jest tańsza niż prąd z sieci, dopóki jej starcza."""
        remaining, plan, grid_bound = session.energy_kwh, {}, False
        rooms = {}
        for slot in candidates:
            room, bound = self._room(session, load, slot)
            grid_bound = grid_bound or bound
            if room >= session.action.min_slot_kwh - POWER_TOLERANCE_KWH and room > POWER_TOLERANCE_KWH:
                rooms[slot] = room
        while remaining > ENERGY_TOLERANCE_KWH and rooms:
            best = None
            for slot, room in rooms.items():
                take = min(room, remaining)
                unit = self.balance.delta(self.planned, {slot: take}, plan) / take
                key = (round(unit, 6), 0, slot)
                if best is None or key < best[0]:
                    best = (key, {slot: take})
            # Przy ujemnej cenie zakupu godzina jest tańsza w całości niż kwadrans po kwadransie: pierwsze kWh
            # zjadają nadwyżkę paneli (warta tyle, co oddanie), a dopiero kolejne pobierają z sieci za ujemną cenę.
            by_hour: dict[datetime, list[datetime]] = defaultdict(list)
            for slot in rooms:
                by_hour[hour_of(slot)].append(slot)
            for hour, slots in by_hour.items():
                if len(slots) < 2:
                    continue
                block, left = {}, remaining
                for slot in sorted(slots):
                    if left <= ENERGY_TOLERANCE_KWH:
                        break
                    block[slot] = min(rooms[slot], left)
                    left -= block[slot]
                energy = sum(block.values())
                unit = self.balance.delta(self.planned, block, plan) / energy
                key = (round(unit, 6), 1, hour)
                if key < best[0]:
                    best = (key, block)
            for slot, take in best[1].items():
                plan[slot] = take
                remaining -= take
                del rooms[slot]
        return plan, remaining, grid_bound

    def _fits_without_movable(self, session: _Session) -> bool:
        """Czy sesja zmieściłaby się, gdyby przesuwane grupy nie zajmowały kwadransów (bez nich zostaje
        to, czego żadne ułożenie nie zmieni: akcje fixed, obciążenie z sąsiednich dób i inne sesje)."""
        load = defaultdict(float, self.load)
        for group in self.movable:
            if group.placed:
                for _, slot, kwh in group.slots(group.offset):
                    load[slot] -= kwh
        plan, remaining, _ = self._spread(session, load)
        return bool(plan) and remaining <= ENERGY_TOLERANCE_KWH

    def _cost_of(self, plan: dict[datetime, float]) -> float:
        if self.balance is not None:
            return self.balance.delta(self.planned, plan)
        return sum(self.prices[slot] * kwh for slot, kwh in plan.items())

    def _fits(self, plan: dict[datetime, float]) -> bool:
        """Plan sesji mieści się pod limitem przyłącza przy obecnym obciążeniu domu (bez tej sesji)."""
        if self.slot_limit_kwh is None:
            return True
        return all(self.load[slot] + kwh <= self.slot_limit_kwh + POWER_TOLERANCE_KWH for slot, kwh in plan.items())

    def add_load(self, action: ScheduleAction) -> None:
        self._occupy(
            ((action.device_id, action.start + index * SLOT, kwh) for index, kwh in enumerate(action.profile_kwh)),
            planned=False,
        )


def _arrange(actions: list[ScheduleAction], prices: dict, max_grid_kw: float | None,
             reserve_originals: bool, balance: HouseBalance | None = None) -> tuple[list[_Group], list[_Session]]:
    sessions = [_Session(action) for action in actions if action.mode == INTERRUPTIBLE and not action.load_only]
    groups = _groups([action for action in actions if action.mode != INTERRUPTIBLE and not action.load_only])
    plan = _Plan(prices, max_grid_kw, retry_without_place=not reserve_originals, balance=balance)
    for action in actions:
        if action.load_only:
            plan.add_load(action)
    flexible_sessions = []
    for session in sessions:
        if session.energy_kwh <= ENERGY_TOLERANCE_KWH:
            # Auto podłączone już naładowane: nie ma czego rozkładać, sesja zostaje bez zmian.
            continue
        if _cost(session.action.start, session.action.profile_kwh, prices) is None:
            # Bez cen oryginału nie ma z czym porównać planu: sesja zostaje bez zmian.
            session.reason = MISSING_PRICES
            plan.place_session(session)
            continue
        flexible_sessions.append(session)
        if reserve_originals:
            plan.place_session(session)

    movable = []
    for group in groups:
        # Akcje bez cen na oryginalnym miejscu zostają: nie ma z czym porównać nowego miejsca.
        priced = all(_cost(action.start, action.profile_kwh, prices) is not None for action in group.actions)
        if not priced:
            group.reason = MISSING_PRICES
        if group.movable and priced:
            movable.append(group)
        if reserve_originals or not group.movable or not priced:
            plan.place(group)
    movable.sort(key=lambda group: (-group.energy_kwh, group.actions[0].start, group.actions[0].action_id))
    plan.movable = movable

    for _ in range(MAX_PASSES):
        changed = [plan.improve(group) for group in movable]
        if not any(changed):
            break

    # Ładowanie EV na końcu: jest najbardziej elastyczne, więc dopasowuje się do reszty domu.
    flexible_sessions.sort(key=lambda session: (session.action.window_start, session.action.action_id))
    for session in flexible_sessions:
        if not reserve_originals:
            plan.place_session(session)
        plan.fill(session)
    return groups, sessions


def schedule(actions: list[ScheduleAction], prices: dict, max_grid_kw: float | None = None,
             balance: HouseBalance | None = None) -> ScheduleResult:
    """Rozmieszcza akcje `shiftable` i `interruptible` tak, żeby koszt był najmniejszy; `fixed` zostają bez zmian.

    `prices` to słownik: początek kwadransa w UTC -> cena za kWh. Start jest dozwolony, gdy wypada
    co 15 minut, akcja zaczyna się i kończy w tych samych dobach lokalnych co oryginalna, w `max_shift_min`, a akcja mieści się
    w `allowed_window`, nie nakłada się na inną akcję urządzenia, ma ceny we wszystkich kwadransach
    i nie przekracza `max_grid_kw`.

    Grupy układamy od największej energii, bo najwięcej tracą na gorszym starcie, a kolejne przebiegi
    wykorzystują miejsca zwolnione przez inne grupy. Przy równym koszcie wygrywa start najbliższy
    oryginalnemu. Układamy bez rezerwowania miejsc grup, które czekają na swoją kolej, bo duża akcja
    powinna móc zająć miejsce małej. Jeśli przez to jakaś grupa zostanie bez miejsca, układamy od nowa
    z rezerwacją: wtedy każda grupa ma przynajmniej swoje oryginalne miejsce.

    Sesje `interruptible` (ładowanie EV) układamy po pozostałych akcjach: energię sesji dzielimy
    na najtańsze kwadranse okna [window_start, window_end), najwyżej `max_slot_kwh` na kwadrans
    i w zapasie pod `max_grid_kw`. Plan sesji może mieć przerwy; plan bez oszczędności zostaje jak w pliku.

    Akcje `load_only` tylko obciążają dom w limicie przyłącza: produkcja PV (ujemna) zmniejsza pobór z sieci,
    a akcje z sąsiednich dób pokazują obciążenie poza okresem. Nie ma ich w wyniku ani w kosztach.

    `balance` (plan na jutro z prognozą PV, ZP-121): miejsca wybieramy po zmianie rachunku domu w godzinach
    (pv_balance.py), więc urządzenie idzie w godziny nadwyżki paneli. Koszty w wyniku zostają cenami kwadransów;
    rachunek z PV liczy plan (`HouseBalance.allocate`).
    """
    utc_prices = {_utc(slot): price for slot, price in prices.items()}
    utc_actions = [
        replace(action, start=_utc(action.start), window_start=_utc(action.window_start), window_end=_utc(action.window_end))
        if action.mode == INTERRUPTIBLE and not action.load_only
        else replace(action, start=_utc(action.start))
        for action in actions
    ]
    try:
        groups, sessions = _arrange(utc_actions, utc_prices, max_grid_kw, reserve_originals=False, balance=balance)
    except _NoPlaceLeft:
        groups, sessions = _arrange(utc_actions, utc_prices, max_grid_kw, reserve_originals=True, balance=balance)

    scheduled = []
    for group in groups:
        for action in group.actions:
            start = action.start + group.offset * SLOT
            cost_before = _cost(action.start, action.profile_kwh, utc_prices)
            status = CONFLICT if group.reason else MOVED if group.offset else UNCHANGED
            scheduled.append(ScheduledAction(
                action_id=action.action_id,
                device_id=action.device_id,
                program_id=action.program_id,
                original_start=action.start,
                start=start,
                end=start + len(action.profile_kwh) * SLOT,
                profile_kwh=action.profile_kwh,
                cost_before=cost_before,
                cost_after=_cost(start, action.profile_kwh, utc_prices),
                status=status,
                reason=group.reason,
            ))
    for session in sessions:
        action = session.action
        # Sesja bez zmian (także bez energii, gdy plan jest pusty) zostaje z profilem z pliku: odbudowa z planu
        # gubiłaby zera na początku i końcu, a start różniłby się od oryginału.
        changed = session.plan != session.original
        start, profile = _profile_from(session.plan) if changed else (action.start, action.profile_kwh)
        scheduled.append(ScheduledAction(
            action_id=action.action_id,
            device_id=action.device_id,
            program_id=action.program_id,
            original_start=action.start,
            start=start,
            end=start + len(profile) * SLOT,
            profile_kwh=profile,
            original_profile_kwh=action.profile_kwh,
            cost_before=_cost(action.start, action.profile_kwh, utc_prices),
            cost_after=_cost(start, profile, utc_prices),
            status=CONFLICT if session.reason else MOVED if changed else UNCHANGED,
            reason=session.reason,
        ))
    scheduled.sort(key=lambda action: (action.original_start, action.action_id))
    priced_actions = [action for action in scheduled if action.cost_before is not None]
    return ScheduleResult(
        actions=scheduled,
        cost_before=sum(action.cost_before for action in priced_actions),
        cost_after=sum(action.cost_after for action in priced_actions),
    )


def ev_min_slot_kwh(max_power_kw: float | None) -> float:
    """Najmniejsza energia kwadransu ładowania (6 A na fazę), nie większa niż moc ładowarki."""
    if max_power_kw is None:
        return 0.0
    phases = 1 if max_power_kw <= SINGLE_PHASE_MAX_KW else 3
    min_kw = phases * PHASE_VOLTAGE_V * EV_MIN_CURRENT_A / 1000
    return min(min_kw, max_power_kw) * SLOT_HOURS


def _load_only(device: DeviceRecord, action) -> ScheduleAction:
    """Akcja urządzenia tylko jako obciążenie domu w limicie przyłącza: nie przesuwa się i nie ma kosztu."""
    return ScheduleAction(
        action_id=action.action_id, device_id=device.device_id, start=_utc(action.start),
        profile_kwh=action.slots_kwh, load_only=True,
    )


def load_from_devices(devices: list[DeviceRecord]) -> list[ScheduleAction]:
    """Akcje urządzeń (także produkcja PV) tylko jako obciążenie domu, np. z doby przed albo po okresie."""
    return [_load_only(device, action) for device in devices for action in device.actions]


def actions_from_devices(devices: list[DeviceRecord]) -> list[ScheduleAction]:
    """Akcje urządzeń z pliku jako wejście `schedule`.

    Produkcja PV (ujemna energia) wchodzi tylko jako obciążenie domu w limicie przyłącza: w kwadransie produkcji
    pobór z sieci jest mniejszy. Kosztu nie obniża, bo cenę nadwyżki uwzględniają już ceny kwadransów.
    Sesja ładowania EV (tryb interruptible z deadline) ma okno od podłączenia do deadline, także po końcu okresu
    (energia sesji należy do doby, w której się zaczęła). `allowed_window` ładowarki nie ogranicza sesji.
    """
    actions, washes, dryers = [], [], []
    for device in devices:
        window = None
        if device.allowed_window_from is not None and device.allowed_window_to is not None:
            window = TimeWindow(device.allowed_window_from, device.allowed_window_to)
        for action in device.actions:
            start = _utc(action.start)
            if action.energy_kwh < 0:
                actions.append(_load_only(device, action))
                continue
            if device.flexibility_mode == INTERRUPTIBLE and action.deadline is not None:
                original_end = start + len(action.slots_kwh) * SLOT
                window_end = _utc(action.deadline)
                actions.append(ScheduleAction(
                    action_id=action.action_id,
                    device_id=device.device_id,
                    start=start,
                    profile_kwh=action.slots_kwh,
                    mode=INTERRUPTIBLE,
                    program_id=action.program_id,
                    window_start=min(_utc(action.plugged_in or action.start), start),
                    window_end=max(window_end, original_end),
                    max_slot_kwh=None if device.max_power_kw is None else device.max_power_kw * SLOT_HOURS,
                    min_slot_kwh=ev_min_slot_kwh(device.max_power_kw),
                ))
                continue
            item = ScheduleAction(
                action_id=action.action_id,
                device_id=device.device_id,
                start=start,
                profile_kwh=action.slots_kwh,
                mode=SHIFTABLE if device.flexibility_mode == SHIFTABLE else FIXED,
                program_id=action.program_id,
                allowed_window=window,
                max_shift_min=device.max_shift_min,
            )
            actions.append(item)
            if device.device_type == "washing_machine":
                washes.append(item)
            elif device.device_type == "tumble_dryer":
                dryers.append(item)

    for dryer in dryers:
        for wash in washes:
            wash_end = wash.start + len(wash.profile_kwh) * SLOT
            if timedelta(0) <= dryer.start - wash_end <= DRYER_AFTER_WASH:
                dryer.after_action_id = wash.action_id
                break
    return actions
