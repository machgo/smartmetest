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
    wallbox_kwh: float | None = None

    def to_dict(self) -> dict[str, float | None]:
        """Serialize to a JSON-friendly dict for RestoreSensor attributes."""
        return {
            "apartment_kwh": self.apartment_kwh,
            "solar_kwh": self.solar_kwh,
            "grid_import_kwh": self.grid_import_kwh,
            "grid_export_kwh": self.grid_export_kwh,
            "wallbox_kwh": self.wallbox_kwh,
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
        wallbox = data.get("wallbox_kwh")
        if grid_in is not None and not isinstance(grid_in, (int, float)):
            grid_in = None
        if grid_out is not None and not isinstance(grid_out, (int, float)):
            grid_out = None
        if wallbox is not None and not isinstance(wallbox, (int, float)):
            wallbox = None
        return cls(
            apartment_kwh=float(apt),
            solar_kwh=float(solar),
            grid_import_kwh=float(grid_in) if grid_in is not None else None,
            grid_export_kwh=float(grid_out) if grid_out is not None else None,
            wallbox_kwh=float(wallbox) if wallbox is not None else None,
        )


@dataclass(frozen=True)
class EnergyStep:
    """Result of splitting one interval's apartment & wallbox energy into solar and grid."""

    apartment_total_kwh: float
    apartment_solar_kwh: float
    apartment_grid_kwh: float
    solar_share: float  # 0.0 .. 1.0
    wallbox_total_kwh: float = 0.0
    wallbox_solar_kwh: float = 0.0
    wallbox_grid_kwh: float = 0.0


@dataclass(frozen=True)
class PowerSnapshot:
    """Instantaneous power split for apartment, wallbox, and building (all in W / %)."""

    apartment_solar_w: float
    apartment_grid_w: float
    building_solar_share_pct: float  # 0.0 .. 100.0
    building_surplus_w: float
    wallbox_solar_w: float = 0.0
    wallbox_grid_w: float = 0.0
    wallbox_available_solar_w: float = 0.0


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
    wallbox_device: dict[str, Any] | None = None,
    *,
    require_grid: bool = False,
    require_wallbox: bool = False,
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

    wb_kwh: float | None = None
    if require_wallbox or wallbox_device is not None:
        if not wallbox_device:
            return None
        wb_kwh = _extract_apartment_kwh(wallbox_device)
        if wb_kwh is None:
            return None

    return MeterCounters(
        apartment_kwh=apt_kwh,
        solar_kwh=solar_kwh,
        grid_import_kwh=grid_in,
        grid_export_kwh=grid_out,
        wallbox_kwh=wb_kwh,
    )


def calculate_energy_step(
    previous: MeterCounters,
    current: MeterCounters,
    solar_divisor: float = 1.0,
) -> EnergyStep:
    """Calculate apartment & optional wallbox solar/grid energy deltas.

    When main grid meter counters (grid_import_kwh / grid_export_kwh) are present
    on both snapshots, uses the exact ZEV building solar-share formula:
      - Building solar self-consumption = max(0, d_solar - d_grid_out)
      - If d_grid_in == 0 and solar was produced/exported: solar_share = 1.0
      - Otherwise: solar_share = d_solar_used / (d_solar_used + d_grid_in)
      - Each consumer (apartment, wallbox) receives its delta * solar_share.

    Without a main grid meter, falls back to the solar pool model with
    available solar = d_solar / max(1.0, solar_divisor) shared across apartment
    + wallbox.
    """
    d_apt = max(0.0, current.apartment_kwh - previous.apartment_kwh)
    d_solar = max(0.0, current.solar_kwh - previous.solar_kwh)

    has_wallbox = (
        previous.wallbox_kwh is not None and current.wallbox_kwh is not None
    )
    d_wb = (
        max(0.0, current.wallbox_kwh - previous.wallbox_kwh)  # type: ignore[operator]
        if has_wallbox
        else 0.0
    )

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
        wb_solar = d_wb * solar_share
        wb_grid = d_wb - wb_solar
    else:
        divisor = max(1.0, float(solar_divisor))
        d_solar_avail = d_solar / divisor
        d_total = d_apt + d_wb
        total_solar = min(d_total, d_solar_avail)
        if d_total > 0.0:
            solar_share = total_solar / d_total
        else:
            solar_share = 1.0 if d_solar_avail > 0.0 else 0.0
        apt_solar = d_apt * solar_share
        apt_grid = max(0.0, d_apt - apt_solar)
        wb_solar = d_wb * solar_share
        wb_grid = max(0.0, d_wb - wb_solar)

    return EnergyStep(
        apartment_total_kwh=d_apt,
        apartment_solar_kwh=apt_solar,
        apartment_grid_kwh=apt_grid,
        solar_share=solar_share,
        wallbox_total_kwh=d_wb,
        wallbox_solar_kwh=wb_solar,
        wallbox_grid_kwh=wb_grid,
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
    wallbox_device: dict[str, Any] | None = None,
    *,
    solar_divisor: float = 1.0,
    require_grid: bool = False,
    require_wallbox: bool = False,
) -> PowerSnapshot | None:
    """Calculate live apartment/wallbox solar & grid power and surplus charging target."""
    if not apartment_device or not solar_device:
        return None

    raw_apt = apartment_device.get("activePower")
    p_solar = _solar_production_watts(solar_device)
    if raw_apt is None or p_solar is None:
        return None

    p_apt = max(0.0, to_watts(float(raw_apt), apartment_device.get("activePowerUnit")))

    p_wb = 0.0
    if require_wallbox or wallbox_device is not None:
        if not wallbox_device or wallbox_device.get("activePower") is None:
            return None
        p_wb = max(
            0.0,
            to_watts(
                float(wallbox_device["activePower"]),
                wallbox_device.get("activePowerUnit"),
            ),
        )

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
        p_wb_solar = p_wb * solar_share
        p_wb_grid = p_wb - p_wb_solar
        p_surplus = p_grid_out
        # Oscillation-free EV surplus charging target: current excess exported
        # to the grid plus the solar power the wallbox is already consuming.
        p_wb_avail = p_surplus + p_wb_solar
    else:
        divisor = max(1.0, float(solar_divisor))
        p_solar_avail = p_solar / divisor
        p_total = p_apt + p_wb
        p_total_solar = min(p_total, p_solar_avail)
        if p_total > 0.0:
            solar_share = p_total_solar / p_total
        else:
            solar_share = 1.0 if p_solar_avail > 0.0 else 0.0
        p_apt_solar = p_apt * solar_share
        p_apt_grid = max(0.0, p_apt - p_apt_solar)
        p_wb_solar = p_wb * solar_share
        p_wb_grid = max(0.0, p_wb - p_wb_solar)
        p_surplus = max(0.0, p_solar_avail - p_total)
        p_wb_avail = max(0.0, p_solar_avail - p_apt)

    return PowerSnapshot(
        apartment_solar_w=round(p_apt_solar, 1),
        apartment_grid_w=round(p_apt_grid, 1),
        building_solar_share_pct=round(solar_share * 100.0, 1),
        building_surplus_w=round(p_surplus, 1),
        wallbox_solar_w=round(p_wb_solar, 1),
        wallbox_grid_w=round(p_wb_grid, 1),
        wallbox_available_solar_w=round(p_wb_avail, 1),
    )
