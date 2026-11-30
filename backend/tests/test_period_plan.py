# ruff: noqa: F811 (fikstury db, home i weather_cell są parametrami testów)
"""Optymalizacja okresu jako suma planów idealnych dni liczona w tle (ZP-155)."""

from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi import Depends

from app.api.v1.deps import get_period_plan_service, get_plan_factory
from app.database import get_db
from app.models.DayPlan import DayPlan
from app.models.EnergyReading import EnergyReading
from app.models.PeriodPlanJob import PeriodPlanJob
from app.repositories.period_plan_repository import PeriodPlanRepository
from app.services.period_plan_service import PeriodPlanService, summarize
from main import app
from test_day_background import _house, _weather_day, weather_cell  # noqa: F401 (fixture)
from test_energy_files import _headers, client
from test_home import db  # noqa: F401 (fixture)
from test_home_control import home  # noqa: F401 (fixture)
from test_ideal_plan import WASHER_SETTINGS, _settings
from test_plan_run import _pv_action
from test_pv_plan import NOW, _Market, _service

TODAY = date(2026, 10, 8)
DAYS = ["2026-10-05", "2026-10-06", "2026-10-07"]


def _day(day, before, after, house=None, error=None):
    if error:
        return {"date": day, "error": error}
    return {"date": day, "cost_before": before, "cost_after": after, "house": house,
            "export_kwh_before": 1.0, "export_kwh_after": 0.5}


def _house_bill(before, after):
    return {"rest_kwh": 2.0, "plan_kwh": 3.0, "rest_grid": 1.0, "plan_grid_before": before, "plan_grid_after": after,
            "grid_before": before + 1.0, "grid_after": after + 1.0, "export_before": 0.5, "export_after": 0.2,
            "cost_before": before + 0.5, "cost_after": after + 0.8}


def test_summary_sums_whole_house_by_month_and_skips_days_without_plan():
    days = [
        _day("2026-01-31", 4.0, 1.0, _house_bill(4.0, 1.0)),
        _day("2026-02-01", 6.0, 2.0, _house_bill(6.0, 2.0)),
        _day("2026-02-02", None, None, error="Brak cen."),
    ]

    summary = summarize(days)

    assert (summary["days_counted"], summary["days_skipped"], summary["basis"]) == (2, 1, "house")
    assert (summary["before"], summary["after"]) == (11.0, 4.6)
    assert summary["saving"] == pytest.approx(6.4) and summary["saving_per_day"] == pytest.approx(3.2)
    assert (summary["devices_before"], summary["devices_after"]) == (10.0, 3.0)
    assert summary["house"]["grid_before"] == 12.0 and summary["house"]["export_kwh_after"] == 1.0
    assert [(month["month"], month["days"], month["saving"]) for month in summary["months"]] == [
        ("2026-01", 1, 2.7), ("2026-02", 1, 3.7),
    ]


def test_summary_without_house_bill_on_every_day_counts_devices_only():
    summary = summarize([_day("2026-01-31", 4.0, 1.0, _house_bill(4.0, 1.0)), _day("2026-02-01", 6.0, 2.0)])

    assert summary["basis"] == "devices" and summary["house"] is None
    assert (summary["before"], summary["after"]) == (10.0, 3.0)


@pytest.fixture
def period(db, home, weather_cell):
    owner = _house(db, home, [_pv_action(day, -6.4) for day in DAYS])
    for day in DAYS:
        _weather_day(db, date.fromisoformat(day), "archive", 14.0, 500.0, NOW)
    _settings(owner, WASHER_SETTINGS)
    file_id = client.get("/api/v1/energy-files", headers=_headers(owner)).json()["items"][0]["id"]
    factory = lambda session: _service(session, _Market(rce=0.3))  # noqa: E731
    app.dependency_overrides[get_plan_factory] = lambda: factory
    app.dependency_overrides[get_period_plan_service] = lambda session=Depends(get_db): PeriodPlanService(
        PeriodPlanRepository(session), factory, today=lambda: TODAY,
    )
    yield owner, file_id, factory
    app.dependency_overrides.pop(get_plan_factory, None)
    app.dependency_overrides.pop(get_period_plan_service, None)


def _start(owner, file_id, **params):
    return client.post(f"/api/v1/energy-files/{file_id}/ideal-period", params=params, headers=_headers(owner))


def _get(owner, file_id, **params):
    return client.get(f"/api/v1/energy-files/{file_id}/ideal-period", params=params, headers=_headers(owner))


def test_period_is_ideal_plan_of_every_day_with_the_same_amounts_as_the_planner(db, period):
    owner, file_id, factory = period
    assert _get(owner, file_id).json() is None

    started = _start(owner, file_id)

    assert started.status_code == 202, started.text
    job = _get(owner, file_id).json()
    assert (job["status"], job["date_from"], job["date_to"], job["days_done"]) == ("done", "2026-10-05", "2026-10-07", 3)
    assert job["tariff_group"] == "G11" and job["tariff_dynamic"] is False
    planner = factory(db)
    washing, *idle = job["days"]
    plan = planner.compute(owner, date.fromisoformat(washing["date"]))
    assert (washing["cost_before"], washing["cost_after"]) == (plan["cost_before"], plan["cost_after"])
    assert washing["house"] == plan["house"] and washing["house"] is not None
    # Pralka pierze w plikach tylko 05.10, więc kolejnych dni planer nie ułoży: zostaje powód zamiast kwot.
    assert all("nie pracowało żadne z zaznaczonych urządzeń" in day["error"] for day in idle)
    summary = job["summary"]
    assert (summary["basis"], summary["days_counted"], summary["days_skipped"]) == ("house", 1, 2)
    # Bez planu jak w porównaniu taryf: pobór z odczytów pliku po 1 zł/kWh minus oddanie po RCE 0,3 × 1,23.
    readings = [r for r in db.query(EnergyReading).filter(EnergyReading.energy_data_file_id == file_id)
                if r.measured_at.date() == date(2026, 10, 5)]
    imported = sum(float(r.energy_kwh) for r in readings)
    exported = sum(float(r.exported_kwh) for r in readings)
    assert exported > 0
    assert washing["house"]["grid_before"] == pytest.approx(imported, abs=0.001)
    assert washing["house"]["export_before"] == pytest.approx(exported * 0.3 * 1.23, abs=0.001)
    assert summary["before"] == pytest.approx(washing["house"]["cost_before"], abs=0.005)
    assert db.query(DayPlan).filter(DayPlan.user_id == owner.id).count() == 0


def test_without_panels_the_bill_before_plan_is_exactly_the_file_readings_like_the_tariff_comparison(db, home, weather_cell):
    owner = _house(db, home, [], pv_config={"mode": "none"})
    _settings(owner, WASHER_SETTINGS)
    file_id = client.get("/api/v1/energy-files", headers=_headers(owner)).json()["items"][0]["id"]
    factory = lambda session: _service(session, _Market(rce=0.3))  # noqa: E731
    app.dependency_overrides[get_plan_factory] = lambda: factory
    app.dependency_overrides[get_period_plan_service] = lambda session=Depends(get_db): PeriodPlanService(
        PeriodPlanRepository(session), factory, today=lambda: TODAY,
    )
    try:
        _start(owner, file_id, **{"from": "2026-10-05", "to": "2026-10-05"})
        job = _get(owner, file_id, **{"from": "2026-10-05", "to": "2026-10-05"}).json()
    finally:
        app.dependency_overrides.pop(get_plan_factory, None)
        app.dependency_overrides.pop(get_period_plan_service, None)

    readings = db.query(EnergyReading).filter(EnergyReading.energy_data_file_id == file_id).all()
    day_kwh = sum(float(r.energy_kwh) for r in readings if r.measured_at.date() == date(2026, 10, 5))
    summary = job["summary"]
    # Cena 1 zł/kWh przez całą dobę: rachunek bez planu to kWh z odczytów pliku z tego dnia.
    assert summary["basis"] == "house" and summary["before"] == pytest.approx(day_kwh, abs=0.005)
    assert summary["before"] - summary["after"] == pytest.approx(summary["devices_before"] - summary["devices_after"], abs=0.011)
    house = summary["house"]
    assert house["rest_grid"] + house["plan_grid_before"] == pytest.approx(house["grid_before"], abs=0.011)


def test_finished_result_returns_at_once_for_the_same_inputs_and_tariff_from_profile(period):
    owner, file_id, _ = period
    first = _start(owner, file_id).json()

    again = _start(owner, file_id, tariff="G11", dynamic=False).json()
    restarted = _start(owner, file_id, restart=True).json()

    assert again["id"] == first["id"] and again["status"] == "done"
    assert restarted["id"] != first["id"]


def test_changed_plan_settings_make_the_result_outdated(period):
    owner, file_id, _ = period
    first = _start(owner, file_id).json()

    _settings(owner, {**WASHER_SETTINGS, "program_id": "cotton_60"})

    assert _get(owner, file_id).json()["outdated"] is True
    assert _start(owner, file_id).json()["id"] != first["id"]


def test_going_back_to_earlier_settings_shows_the_result_counted_with_them_at_once(period):
    owner, file_id, _ = period
    first = _start(owner, file_id).json()
    _settings(owner, {**WASHER_SETTINGS, "program_id": "cotton_60"})
    other = _start(owner, file_id).json()

    _settings(owner, WASHER_SETTINGS)
    shown = _get(owner, file_id).json()
    again = _start(owner, file_id).json()

    assert other["id"] != first["id"]
    assert (shown["id"], shown["outdated"], shown["status"]) == (first["id"], False, "done")
    assert again["id"] == first["id"]


def test_interrupted_job_resumes_from_the_first_missing_day(db, period):
    owner, file_id, _ = period
    job = _start(owner, file_id).json()
    row = db.get(PeriodPlanJob, job["id"])
    kept = row.days[0]
    row.days = [{**kept, "cost_before": 99.0}]
    row.status = PeriodPlanJob.RUNNING
    row.updated_at = datetime.now(timezone.utc) - timedelta(minutes=10)
    db.commit()

    assert _get(owner, file_id).json()["status"] == "interrupted"
    resumed = _start(owner, file_id).json()
    done = _get(owner, file_id).json()

    assert resumed["id"] == job["id"]
    assert done["status"] == "done" and [day["date"] for day in done["days"]] == DAYS
    assert done["days"][0]["cost_before"] == 99.0


def test_range_is_clipped_to_the_file_and_to_yesterday(period):
    owner, file_id, _ = period

    job = _start(owner, file_id, **{"from": "2026-10-06", "to": "2026-10-20"}).json()
    future = _start(owner, file_id, **{"from": "2026-10-09", "to": "2026-10-10"})

    assert (job["date_from"], job["date_to"], job["days_total"]) == ("2026-10-06", "2026-10-07", 2)
    assert future.status_code == 422


def test_other_users_file_is_not_found(period, home):
    _, file_id, _ = period

    assert _start(home.other, file_id).status_code == 404
    assert _get(home.other, file_id).status_code == 404


def _job_with_summary(before, saving):
    from datetime import datetime as dt
    from uuid import uuid4

    from app.schemas.period_plan import PeriodPlanOut

    days = [_day("2025-07-01", 10.0, 10.0 - saving, {**_house_bill(10.0, 10.0 - saving), "cost_before": before,
                                                       "cost_after": before - saving, "export_before": 0,
                                                       "export_after": 0})]
    return PeriodPlanOut(
        id=uuid4(), status="done", file_id=uuid4(), date_from=date(2025, 7, 1), date_to=date(2025, 7, 1),
        tariff_group="G13", tariff_dynamic=True, days_total=1, days_done=1, created_at=dt.now(timezone.utc),
        updated_at=dt.now(timezone.utc), summary=summarize(days), days=days,
    )


class _Comparison:
    def __init__(self, energy_cost):
        from types import SimpleNamespace

        self.tariffs = [SimpleNamespace(key="G13-dynamic", label="G13 z ceną dynamiczną", payable_gross=energy_cost + 51.99,
                                        energy_cost_pln=energy_cost, monthly_fees_pln=51.99)]


class _Files:
    def __init__(self, energy_cost):
        self.energy_cost = energy_cost

    def get_tariff_comparison(self, source_id, user_id, date_from, date_to):
        return _Comparison(self.energy_cost)


def test_rounding_gap_to_the_tariff_comparison_is_closed_and_monthly_fees_come_from_it():
    from types import SimpleNamespace

    from app.api.v1.energy_files import _with_tariff_bill

    job = _with_tariff_bill(_job_with_summary(554.12, 56.07), _Files(554.11), SimpleNamespace(id=None))

    assert (job.summary.before, job.summary.after, job.summary.saving) == (554.11, 498.04, 56.07)
    assert job.summary.house.cost_before == 554.11
    assert (job.tariff_bill.monthly_fees, job.tariff_bill.payable_gross) == (51.99, pytest.approx(606.10))


def test_a_real_difference_to_the_tariff_comparison_is_not_hidden():
    from types import SimpleNamespace

    from app.api.v1.energy_files import _with_tariff_bill

    job = _with_tariff_bill(_job_with_summary(560.0, 5.0), _Files(554.11), SimpleNamespace(id=None))

    assert job.summary.before == 560.0 and job.tariff_bill.energy_cost == 554.11
