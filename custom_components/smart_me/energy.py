"""Pure-Python energy and power calculation logic for shared solar / ZEV setups."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


def to_kwh(value: float, unit: str | None) -> float:
    """Convert an energy counter value to kWh."""
    unit_norm = (unit or "kWh").strip().lower()
    if unit_norm == "wh":
        return value / 1000.0
    if unit_norm == "mwh":
        return value * 1000.0
    return float(value)


def to_watts(value: float, unit: str | None) -> float:
    """Convert a power measurement to Watts (W)."""
    unit_norm = (unit or "W").strip().lower()
    if unit_norm == "kw":
        return value * 1000.0
    if unit_norm == "mw":
        return value * 1_000_000.0
    return float(value)


@dataclass(frozen=True)
class MeterCounters:
    """Normalized cumulative meter readings (all in kWh)."""

    apartment_kwh: float
    solar_kwh: float
    grid_import_kwh: float | None = None
    grid_export_kwh: float | None = None

    def to_dict(self) -> dict[str, float | None]:
        """Serialize to a JSON-friendly dict for RestoreSensor attributes."""
        return {
            "apartment_kwh": self.apartment_kwh,
            "solar_kwh": self.solar_kwh,
            "grid_import_kwh": self.grid_import_kwh,
            "grid_export_kwh": self.grid_export_kwh,
        }

    @classmethod
    def from_dict(cls, data: Any) -> MeterCounters | None:
        """Deserialize from a dict saved in RestoreSensor attributes."""
        if not isinstance(data, dict):
            return None
        apt = data.get("apartment_kwh")
        solar = data.get("solar_kwh")
        if not isinstance(apt, (int, float)) or not isinstance(solar, (int, float)):
            return None
        grid_in = data.get("grid_import_kwh")
        grid_out = data.get("grid_export_kwh")
        if grid_in is not None and not isinstance(grid_in, (int, float)):
            grid_in = None
        if grid_out is not None and not isinstance(grid_out, (int, float)):
            grid_out = None
        return cls(
            apartment_kwh=float(apt),
            solar_kwh=float(solar),
            grid_import_kwh=float(grid_in) if grid_in is not None else None,
            grid_export_kwh=float(grid_out) if grid_out is not None else None,
        )


@dataclass(frozen=True)
class EnergyStep:
    """Result of splitting one interval's apartment energy into solar and grid."""

    apartment_total_kwh: float
    apartment_solar_kwh: float
    apartment_grid_kwh: float
    solar_share: float  # 0.0 .. 1.0


@dataclass(frozen=True)
class PowerSnapshot:
    """Instantaneous power split for the apartment and building (all in W / %)."""

    apartment_solar_w: float
    apartment_grid_w: float
    building_solar_share_pct: float  # 0.0 .. 100.0
    building_surplus_w: float


def _extract_apartment_kwh(device: dict[str, Any]) -> float | None:
    unit = device.get("counterReadingUnit")
    imp = device.get("counterReadingImport")
    net = device.get("counterReading")
    if imp is not None and (imp > 0 or not net):
        return to_kwh(float(imp), unit)
    if net is not None:
        return to_kwh(abs(float(net)), unit)
    return None


def _extract_solar_kwh(device: dict[str, Any]) -> float | None:
    unit = device.get("counterReadingUnit")
    exp = device.get("counterReadingExport")
    net = device.get("counterReading")
    # Prefer counterReadingExport when populated so inverter night standby
    # import cannot cause the solar production counter to dip.
    if exp is not None and (exp > 0 or not net):
        return to_kwh(float(exp), unit)
    if net is not None:
        return to_kwh(abs(float(net)), unit)
    return None


def _extract_grid_kwh(device: dict[str, Any]) -> tuple[float, float] | None:
    unit = device.get("counterReadingUnit")
    imp = device.get("counterReadingImport")
    exp = device.get("counterReadingExport")
    if imp is not None or exp is not None:
        return (
            to_kwh(float(imp or 0.0), unit),
            to_kwh(float(exp or 0.0), unit),
        )
    net = device.get("counterReading")
    if net is not None:
        val = to_kwh(float(net), unit)
        return (max(0.0, val), max(0.0, -val))
    return None


def extract_meter_counters(
    apartment_device: dict[str, Any] | None,
    solar_device: dict[str, Any] | None,
    grid_device: dict[str, Any] | None = None,
    *,
    require_grid: bool = False,
) -> MeterCounters | None:
    """Extract normalized kWh counters from raw smart-me device dicts."""
    if not apartment_device or not solar_device:
        return None

    apt_kwh = _extract_apartment_kwh(apartment_device)
    solar_kwh = _extract_solar_kwh(solar_device)
    if apt_kwh is None or solar_kwh is None:
        return None

    grid_in: float | None = None
    grid_out: float | None = None
    if require_grid or grid_device is not None:
        if not grid_device:
            return None
        grid_pair = _extract_grid_kwh(grid_device)
        if grid_pair is None:
            return None
        grid_in, grid_out = grid_pair

    return MeterCounters(
        apartment_kwh=apt_kwh,
        solar_kwh=solar_kwh,
        grid_import_kwh=grid_in,
        grid_export_kwh=grid_out,
    )


def calculate_energy_step(
    previous: MeterCounters,
    current: MeterCounters,
    solar_divisor: float = 1.0,
) -> EnergyStep:
    """Calculate apartment solar & grid energy deltas between two counter snapshots.

    When main grid meter counters (grid_import_kwh / grid_export_kwh) are present
    on both snapshots, uses the exact ZEV building solar-share formula:
      - Building solar self-consumption = max(0, d_solar - d_grid_out)
      - If d_grid_in == 0 and solar was produced/exported: solar_share = 1.0
      - Otherwise: solar_share = d_solar_used / (d_solar_used + d_grid_in)
      - apartment_solar = d_apt * solar_share
      - apartment_grid  = d_apt - apartment_solar

    Without a main grid meter, falls back to the solar pool model with
    available solar = d_solar / max(1.0, solar_divisor).
    """
    d_apt = max(0.0, current.apartment_kwh - previous.apartment_kwh)
    d_solar = max(0.0, current.solar_kwh - previous.solar_kwh)

    has_grid = (
        previous.grid_import_kwh is not None
        and current.grid_import_kwh is not None
        and previous.grid_export_kwh is not None
        and current.grid_export_kwh is not None
    )

    if has_grid:
        d_grid_in = max(0.0, current.grid_import_kwh - previous.grid_import_kwh)  # type: ignore[operator]
        d_grid_out = max(0.0, current.grid_export_kwh - previous.grid_export_kwh)  # type: ignore[operator]
        d_solar_used = max(0.0, d_solar - d_grid_out)

        if d_grid_in == 0.0:
            solar_share = 1.0 if (d_solar > 0.0 or d_grid_out > 0.0) else 0.0
        else:
            total_supply = d_solar_used + d_grid_in
            solar_share = (
                min(1.0, max(0.0, d_solar_used / total_supply))
                if total_supply > 0.0
                else 0.0
            )

        apt_solar = d_apt * solar_share
        apt_grid = d_apt - apt_solar
    else:
        divisor = max(1.0, float(solar_divisor))
        d_solar_avail = d_solar / divisor
        apt_solar = min(d_apt, d_solar_avail)
        apt_grid = max(0.0, d_apt - apt_solar)
        if d_apt > 0.0:
            solar_share = apt_solar / d_apt
        else:
            solar_share = 1.0 if d_solar_avail > 0.0 else 0.0

    return EnergyStep(
        apartment_total_kwh=d_apt,
        apartment_solar_kwh=apt_solar,
        apartment_grid_kwh=apt_grid,
        solar_share=solar_share,
    )


def _solar_production_watts(solar_device: dict[str, Any]) -> float | None:
    raw = solar_device.get("activePower")
    if raw is None:
        return None
    watts = to_watts(float(raw), solar_device.get("activePowerUnit"))

    # Detect meter wiring polarity: in smart-me, PV meters wired in export
    # direction report negative net counterReading and negative activePower
    # during production (and small positive standby power at night).
    net_reading = solar_device.get("counterReading")
    exp_reading = solar_device.get("counterReadingExport")
    imp_reading = solar_device.get("counterReadingImport")

    negative_is_production = (
        (net_reading is not None and float(net_reading) < 0.0)
        or (
            exp_reading is not None
            and float(exp_reading) > float(imp_reading or 0.0)
        )
    )
    if negative_is_production:
        return max(0.0, -watts)
    return max(0.0, watts)


def calculate_power_snapshot(
    apartment_device: dict[str, Any] | None,
    solar_device: dict[str, Any] | None,
    grid_device: dict[str, Any] | None = None,
    *,
    solar_divisor: float = 1.0,
    require_grid: bool = False,
) -> PowerSnapshot | None:
    """Calculate live apartment solar/grid power and building solar share."""
    if not apartment_device or not solar_device:
        return None

    raw_apt = apartment_device.get("activePower")
    p_solar = _solar_production_watts(solar_device)
    if raw_apt is None or p_solar is None:
        return None

    p_apt = max(0.0, to_watts(float(raw_apt), apartment_device.get("activePowerUnit")))

    if require_grid or grid_device is not None:
        if not grid_device or grid_device.get("activePower") is None:
            return None
        p_grid_raw = to_watts(
            float(grid_device["activePower"]), grid_device.get("activePowerUnit")
        )
        p_grid_in = max(0.0, p_grid_raw)
        p_grid_out = max(0.0, -p_grid_raw)
        p_solar_used = max(0.0, p_solar - p_grid_out)

        if p_grid_in == 0.0:
            solar_share = 1.0 if (p_solar > 0.0 or p_grid_out > 0.0) else 0.0
        else:
            total_supply = p_solar_used + p_grid_in
            solar_share = (
                min(1.0, max(0.0, p_solar_used / total_supply))
                if total_supply > 0.0
                else 0.0
            )

        p_apt_solar = p_apt * solar_share
        p_apt_grid = p_apt - p_apt_solar
        p_surplus = p_grid_out
    else:
        divisor = max(1.0, float(solar_divisor))
        p_solar_avail = p_solar / divisor
        p_apt_solar = min(p_apt, p_solar_avail)
        p_apt_grid = max(0.0, p_apt - p_apt_solar)
        if p_apt > 0.0:
            solar_share = p_apt_solar / p_apt
        else:
            solar_share = 1.0 if p_solar_avail > 0.0 else 0.0
        p_surplus = max(0.0, p_solar_avail - p_apt)

    return PowerSnapshot(
        apartment_solar_w=round(p_apt_solar, 1),
        apartment_grid_w=round(p_apt_grid, 1),
        building_solar_share_pct=round(solar_share * 100.0, 1),
        building_surplus_w=round(p_surplus, 1),
    )
