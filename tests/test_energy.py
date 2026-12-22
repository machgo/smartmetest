"""Unit tests for smart-me shared solar / ZEV energy & power calculations."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

_ENERGY_PATH = (
    Path(__file__).resolve().parent.parent
    / "custom_components"
    / "smart_me"
    / "energy.py"
)
_SPEC = importlib.util.spec_from_file_location("smart_me_energy", _ENERGY_PATH)
assert _SPEC and _SPEC.loader
energy = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = energy
_SPEC.loader.exec_module(energy)

MeterCounters = energy.MeterCounters
calculate_energy_step = energy.calculate_energy_step
calculate_power_snapshot = energy.calculate_power_snapshot
extract_meter_counters = energy.extract_meter_counters
to_kwh = energy.to_kwh
to_watts = energy.to_watts


class TestUnitConversion(unittest.TestCase):
    def test_to_kwh(self) -> None:
        self.assertAlmostEqual(to_kwh(1500.0, "Wh"), 1.5)
        self.assertAlmostEqual(to_kwh(2.5, "kWh"), 2.5)
        self.assertAlmostEqual(to_kwh(0.5, "MWh"), 500.0)
        self.assertAlmostEqual(to_kwh(3.0, None), 3.0)

    def test_to_watts(self) -> None:
        self.assertAlmostEqual(to_watts(2.5, "kW"), 2500.0)
        self.assertAlmostEqual(to_watts(450.0, "W"), 450.0)
        self.assertAlmostEqual(to_watts(0.002, "MW"), 2000.0)
        self.assertAlmostEqual(to_watts(120.0, None), 120.0)


class TestZevEnergyCalculation(unittest.TestCase):
    def test_night_no_solar(self) -> None:
        prev = MeterCounters(100.0, 500.0, grid_import_kwh=1000.0, grid_export_kwh=200.0)
        curr = MeterCounters(102.0, 500.0, grid_import_kwh=1020.0, grid_export_kwh=200.0)
        step = calculate_energy_step(prev, curr)
        self.assertAlmostEqual(step.apartment_total_kwh, 2.0)
        self.assertAlmostEqual(step.apartment_solar_kwh, 0.0)
        self.assertAlmostEqual(step.apartment_grid_kwh, 2.0)
        self.assertAlmostEqual(step.solar_share, 0.0)

    def test_sunny_building_exporting_gives_100_percent_solar(self) -> None:
        # Roof produces 10 kWh, building exports 4 kWh and imports 0 kWh.
        # Even if apartment uses 3 kWh (more than 1/16), it gets 100% solar.
        prev = MeterCounters(100.0, 500.0, grid_import_kwh=1000.0, grid_export_kwh=200.0)
        curr = MeterCounters(103.0, 510.0, grid_import_kwh=1000.0, grid_export_kwh=204.0)
        step = calculate_energy_step(prev, curr)
        self.assertAlmostEqual(step.apartment_solar_kwh, 3.0)
        self.assertAlmostEqual(step.apartment_grid_kwh, 0.0)
        self.assertAlmostEqual(step.solar_share, 1.0)

    def test_cloudy_mixed_supply_proportional_share(self) -> None:
        # Roof produces 8 kWh (0 exported), grid supplies 4 kWh -> building uses 12 kWh.
        # Solar share = 8 / 12 = 2/3. Apartment uses 3 kWh -> 2 kWh solar, 1 kWh grid.
        prev = MeterCounters(100.0, 500.0, grid_import_kwh=1000.0, grid_export_kwh=200.0)
        curr = MeterCounters(103.0, 508.0, grid_import_kwh=1004.0, grid_export_kwh=200.0)
        step = calculate_energy_step(prev, curr)
        self.assertAlmostEqual(step.solar_share, 8.0 / 12.0)
        self.assertAlmostEqual(step.apartment_solar_kwh, 2.0)
        self.assertAlmostEqual(step.apartment_grid_kwh, 1.0)
        self.assertAlmostEqual(
            step.apartment_solar_kwh + step.apartment_grid_kwh,
            step.apartment_total_kwh,
        )

    def test_both_import_and_export_within_same_interval(self) -> None:
        # Passing clouds within 60s: roof produces 6 kWh, 1 kWh exported, 5 kWh imported.
        # Building solar used = 6 - 1 = 5 kWh; total supply = 5 + 5 = 10 kWh -> 50% solar.
        prev = MeterCounters(10.0, 100.0, grid_import_kwh=50.0, grid_export_kwh=20.0)
        curr = MeterCounters(12.0, 106.0, grid_import_kwh=55.0, grid_export_kwh=21.0)
        step = calculate_energy_step(prev, curr)
        self.assertAlmostEqual(step.solar_share, 0.5)
        self.assertAlmostEqual(step.apartment_solar_kwh, 1.0)
        self.assertAlmostEqual(step.apartment_grid_kwh, 1.0)

    def test_counter_reset_or_negative_delta_clamped_to_zero(self) -> None:
        prev = MeterCounters(100.0, 500.0, grid_import_kwh=1000.0, grid_export_kwh=200.0)
        curr = MeterCounters(95.0, 490.0, grid_import_kwh=990.0, grid_export_kwh=195.0)
        step = calculate_energy_step(prev, curr)
        self.assertAlmostEqual(step.apartment_total_kwh, 0.0)
        self.assertAlmostEqual(step.apartment_solar_kwh, 0.0)
        self.assertAlmostEqual(step.apartment_grid_kwh, 0.0)


class TestSolarPoolFallback(unittest.TestCase):
    def test_full_solar_pool_divisor_1(self) -> None:
        prev = MeterCounters(100.0, 500.0)
        curr = MeterCounters(102.0, 505.0)
        step = calculate_energy_step(prev, curr, solar_divisor=1.0)
        self.assertAlmostEqual(step.apartment_solar_kwh, 2.0)
        self.assertAlmostEqual(step.apartment_grid_kwh, 0.0)
        self.assertAlmostEqual(step.solar_share, 1.0)

    def test_partial_solar_pool_divisor_16(self) -> None:
        # Roof produces 16 kWh -> 1/16 share = 1.0 kWh available.
        # Apartment consumes 2.5 kWh -> 1.0 kWh solar, 1.5 kWh grid.
        prev = MeterCounters(100.0, 500.0)
        curr = MeterCounters(102.5, 516.0)
        step = calculate_energy_step(prev, curr, solar_divisor=16.0)
        self.assertAlmostEqual(step.apartment_solar_kwh, 1.0)
        self.assertAlmostEqual(step.apartment_grid_kwh, 1.5)
        self.assertAlmostEqual(step.solar_share, 1.0 / 2.5)


class TestCounterExtractionAndPersistence(unittest.TestCase):
    def test_extract_mixed_units_and_negative_pv(self) -> None:
        apt = {
            "counterReading": 1500.0,
            "counterReadingImport": 1500.0,
            "counterReadingUnit": "Wh",
        }
        solar = {
            "counterReading": -250.5,
            "counterReadingExport": 251.0,  # preferred over abs(counterReading)
            "counterReadingUnit": "kWh",
        }
        grid = {
            "counterReadingImport": 400.0,
            "counterReadingExport": 120.0,
            "counterReadingUnit": "kWh",
        }
        counters = extract_meter_counters(apt, solar, grid, require_grid=True)
        assert counters is not None
        self.assertAlmostEqual(counters.apartment_kwh, 1.5)
        self.assertAlmostEqual(counters.solar_kwh, 251.0)
        self.assertAlmostEqual(counters.grid_import_kwh, 400.0)
        self.assertAlmostEqual(counters.grid_export_kwh, 120.0)

        # Round-trip serialization for RestoreSensor attributes
        restored = MeterCounters.from_dict(counters.to_dict())
        self.assertEqual(restored, counters)

    def test_missing_required_grid_returns_none(self) -> None:
        apt = {"counterReading": 10.0, "counterReadingUnit": "kWh"}
        solar = {"counterReading": -50.0, "counterReadingUnit": "kWh"}
        self.assertIsNone(
            extract_meter_counters(apt, solar, None, require_grid=True)
        )


class TestPowerSnapshot(unittest.TestCase):
    def test_zev_live_power_exporting_and_mixed_units(self) -> None:
        apt = {"activePower": 1200.0, "activePowerUnit": "W"}
        solar = {
            "activePower": -8.0,
            "activePowerUnit": "kW",
            "counterReading": -500.0,
        }
        grid = {"activePower": -3.5, "activePowerUnit": "kW"}  # exporting 3500 W

        snap = calculate_power_snapshot(apt, solar, grid, require_grid=True)
        assert snap is not None
        self.assertAlmostEqual(snap.apartment_solar_w, 1200.0)
        self.assertAlmostEqual(snap.apartment_grid_w, 0.0)
        self.assertAlmostEqual(snap.building_solar_share_pct, 100.0)
        self.assertAlmostEqual(snap.building_surplus_w, 3500.0)

    def test_negative_pv_meter_night_standby_is_zero_solar(self) -> None:
        # PV meter wired negatively: at night, +10 W is inverter standby consumption, NOT solar!
        apt = {"activePower": 500.0, "activePowerUnit": "W"}
        solar = {
            "activePower": 0.01,
            "activePowerUnit": "kW",
            "counterReading": -500.0,
        }
        grid = {"activePower": 4.0, "activePowerUnit": "kW"}

        snap = calculate_power_snapshot(apt, solar, grid, require_grid=True)
        assert snap is not None
        self.assertAlmostEqual(snap.apartment_solar_w, 0.0)
        self.assertAlmostEqual(snap.apartment_grid_w, 500.0)
        self.assertAlmostEqual(snap.building_solar_share_pct, 0.0)
        self.assertAlmostEqual(snap.building_surplus_w, 0.0)

    def test_zev_live_power_partial_solar(self) -> None:
        # Solar 6 kW, grid importing 4 kW -> 60% solar share
        apt = {"activePower": 1.0, "activePowerUnit": "kW"}
        solar = {
            "activePower": 6.0,
            "activePowerUnit": "kW",
            "counterReading": 500.0,  # positive-wired PV meter
        }
        grid = {"activePower": 4.0, "activePowerUnit": "kW"}

        snap = calculate_power_snapshot(apt, solar, grid, require_grid=True)
        assert snap is not None
        self.assertAlmostEqual(snap.apartment_solar_w, 600.0)
        self.assertAlmostEqual(snap.apartment_grid_w, 400.0)
        self.assertAlmostEqual(snap.building_solar_share_pct, 60.0)
        self.assertAlmostEqual(snap.building_surplus_w, 0.0)


class TestWallboxIntegration(unittest.TestCase):
    def test_zev_wallbox_energy_split(self) -> None:
        # Roof 8 kWh, Grid import 4 kWh -> 2/3 solar share.
        # Apartment uses 3 kWh (2 solar, 1 grid), Wallbox uses 6 kWh (4 solar, 2 grid).
        prev = MeterCounters(
            100.0, 500.0, grid_import_kwh=1000.0, grid_export_kwh=200.0, wallbox_kwh=50.0
        )
        curr = MeterCounters(
            103.0, 508.0, grid_import_kwh=1004.0, grid_export_kwh=200.0, wallbox_kwh=56.0
        )
        step = calculate_energy_step(prev, curr)
        self.assertAlmostEqual(step.apartment_solar_kwh, 2.0)
        self.assertAlmostEqual(step.apartment_grid_kwh, 1.0)
        self.assertAlmostEqual(step.wallbox_total_kwh, 6.0)
        self.assertAlmostEqual(step.wallbox_solar_kwh, 4.0)
        self.assertAlmostEqual(step.wallbox_grid_kwh, 2.0)

    def test_surplus_charging_target_is_oscillation_free(self) -> None:
        apt = {"activePower": 500.0, "activePowerUnit": "W"}
        solar = {
            "activePower": -10.0,
            "activePowerUnit": "kW",
            "counterReading": -500.0,
        }

        # Before wallbox starts: building exports 4000 W -> available = 4000 W
        grid_idle = {"activePower": -4.0, "activePowerUnit": "kW"}
        wb_idle = {"activePower": 0.0, "activePowerUnit": "W"}
        snap_idle = calculate_power_snapshot(
            apt, solar, grid_idle, wb_idle, require_grid=True, require_wallbox=True
        )
        assert snap_idle is not None
        self.assertAlmostEqual(snap_idle.building_surplus_w, 4000.0)
        self.assertAlmostEqual(snap_idle.wallbox_available_solar_w, 4000.0)

        # Wallbox ramps up to 3680 W -> building surplus drops to 320 W,
        # but wallbox_available_solar_w stays steady at 320 + 3680 = 4000 W!
        grid_charging = {"activePower": -0.32, "activePowerUnit": "kW"}
        wb_charging = {"activePower": 3680.0, "activePowerUnit": "W"}
        snap_charging = calculate_power_snapshot(
            apt,
            solar,
            grid_charging,
            wb_charging,
            require_grid=True,
            require_wallbox=True,
        )
        assert snap_charging is not None
        self.assertAlmostEqual(snap_charging.building_surplus_w, 320.0)
        self.assertAlmostEqual(snap_charging.wallbox_solar_w, 3680.0)
        self.assertAlmostEqual(snap_charging.wallbox_grid_w, 0.0)
        self.assertAlmostEqual(snap_charging.wallbox_available_solar_w, 4000.0)

    def test_pool_fallback_with_wallbox(self) -> None:
        # No main grid meter: 6 kWh solar pool shared between 2 kWh apt + 6 kWh wallbox = 8 kWh total (75% solar).
        prev = MeterCounters(10.0, 100.0, wallbox_kwh=20.0)
        curr = MeterCounters(12.0, 106.0, wallbox_kwh=26.0)
        step = calculate_energy_step(prev, curr, solar_divisor=1.0)
        self.assertAlmostEqual(step.solar_share, 0.75)
        self.assertAlmostEqual(step.apartment_solar_kwh, 1.5)
        self.assertAlmostEqual(step.apartment_grid_kwh, 0.5)
        self.assertAlmostEqual(step.wallbox_solar_kwh, 4.5)
        self.assertAlmostEqual(step.wallbox_grid_kwh, 1.5)

    def test_extract_and_serialize_with_wallbox(self) -> None:
        apt = {"counterReadingImport": 100.0, "counterReadingUnit": "kWh"}
        solar = {"counterReadingExport": 500.0, "counterReadingUnit": "kWh"}
        grid = {
            "counterReadingImport": 200.0,
            "counterReadingExport": 80.0,
            "counterReadingUnit": "kWh",
        }
        wb = {"counterReadingImport": 15000.0, "counterReadingUnit": "Wh"}
        counters = extract_meter_counters(
            apt, solar, grid, wb, require_grid=True, require_wallbox=True
        )
        assert counters is not None
        self.assertAlmostEqual(counters.wallbox_kwh, 15.0)
        self.assertEqual(MeterCounters.from_dict(counters.to_dict()), counters)


if __name__ == "__main__":
    unittest.main()
