from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfVolumeFlowRate,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_APARTMENT_METER,
    CONF_GRID_METER,
    CONF_SOLAR_DIVISOR,
    CONF_SOLAR_METER,
    CONF_WALLBOX_METER,
    DEFAULT_SOLAR_DIVISOR,
    DOMAIN,
    METER_ENERGY_TYPE_NAMES,
)
from .coordinator import SmartMeDataUpdateCoordinator
from .energy import (
    MeterCounters,
    calculate_energy_step,
    calculate_power_snapshot,
    extract_meter_counters,
)

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class SmartMeSensorEntityDescription(SensorEntityDescription):
    # Name of the API field that contains the unit for this measurement
    unit_key: str | None = None
    # Optional transform applied to the raw API value
    value_fn: Callable[[float], float] | None = None
    # Override the unique_id suffix when two descriptions share the same key
    unique_id_suffix: str | None = None


SENSOR_DESCRIPTIONS: tuple[SmartMeSensorEntityDescription, ...] = (
    # --- Energy / counter readings ---
    # TOTAL (not TOTAL_INCREASING) because PV meters report negative net values.
    SmartMeSensorEntityDescription(
        key="counterReading",
        name="Energy",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        unit_key="counterReadingUnit",
    ),
    SmartMeSensorEntityDescription(
        key="counterReadingT1",
        name="Energy Tariff 1",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        unit_key="counterReadingUnit",
    ),
    SmartMeSensorEntityDescription(
        key="counterReadingT2",
        name="Energy Tariff 2",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        unit_key="counterReadingUnit",
    ),
    SmartMeSensorEntityDescription(
        key="counterReadingT3",
        name="Energy Tariff 3",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        unit_key="counterReadingUnit",
    ),
    SmartMeSensorEntityDescription(
        key="counterReadingT4",
        name="Energy Tariff 4",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        unit_key="counterReadingUnit",
    ),
    # Import and export are always positive — safe to use TOTAL_INCREASING.
    # Use these sensors in the HA Energy Dashboard for grid consumption/return.
    SmartMeSensorEntityDescription(
        key="counterReadingImport",
        name="Energy Import",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        unit_key="counterReadingUnit",
    ),
    SmartMeSensorEntityDescription(
        key="counterReadingExport",
        name="Energy Export",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        unit_key="counterReadingUnit",
    ),
    # Absolute value of counterReading — always positive even for PV meters
    # that report a negative net counter. Use this sensor in the HA Energy
    # Dashboard (e.g. as the solar production source).
    SmartMeSensorEntityDescription(
        key="counterReading",
        name="Energy (Absolute)",
        unique_id_suffix="solarProduction",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        unit_key="counterReadingUnit",
        value_fn=abs,
    ),
    # --- Power ---
    SmartMeSensorEntityDescription(
        key="activePower",
        name="Power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        unit_key="activePowerUnit",
    ),
    SmartMeSensorEntityDescription(
        key="activePowerL1",
        name="Power L1",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        unit_key="activePowerUnit",
    ),
    SmartMeSensorEntityDescription(
        key="activePowerL2",
        name="Power L2",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        unit_key="activePowerUnit",
    ),
    SmartMeSensorEntityDescription(
        key="activePowerL3",
        name="Power L3",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        unit_key="activePowerUnit",
    ),
    # --- Voltage ---
    SmartMeSensorEntityDescription(
        key="voltage",
        name="Voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
    ),
    SmartMeSensorEntityDescription(
        key="voltageL1",
        name="Voltage L1",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
    ),
    SmartMeSensorEntityDescription(
        key="voltageL2",
        name="Voltage L2",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
    ),
    SmartMeSensorEntityDescription(
        key="voltageL3",
        name="Voltage L3",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
    ),
    # --- Current ---
    SmartMeSensorEntityDescription(
        key="current",
        name="Current",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
    ),
    SmartMeSensorEntityDescription(
        key="currentL1",
        name="Current L1",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
    ),
    SmartMeSensorEntityDescription(
        key="currentL2",
        name="Current L2",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
    ),
    SmartMeSensorEntityDescription(
        key="currentL3",
        name="Current L3",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
    ),
    # --- Power factor — API returns 0–1, HA expects % ---
    SmartMeSensorEntityDescription(
        key="powerFactor",
        name="Power Factor",
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda v: round(v * 100, 1),
    ),
    SmartMeSensorEntityDescription(
        key="powerFactorL1",
        name="Power Factor L1",
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda v: round(v * 100, 1),
    ),
    SmartMeSensorEntityDescription(
        key="powerFactorL2",
        name="Power Factor L2",
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda v: round(v * 100, 1),
    ),
    SmartMeSensorEntityDescription(
        key="powerFactorL3",
        name="Power Factor L3",
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda v: round(v * 100, 1),
    ),
    # --- Temperature ---
    SmartMeSensorEntityDescription(
        key="temperature",
        name="Temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
    ),
    # --- Flow rate (water / gas meters) ---
    SmartMeSensorEntityDescription(
        key="flowRate",
        name="Flow Rate",
        device_class=SensorDeviceClass.VOLUME_FLOW_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfVolumeFlowRate.CUBIC_METERS_PER_HOUR,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: SmartMeDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]

    _LOGGER.debug("Setting up sensors. Coordinator has %d device(s).", len(coordinator.data))

    entities: list[SensorEntity] = []
    for device in coordinator.data:
        device_id = device.get("id")
        device_name = device.get("name") or device_id
        available_keys = [k for k in device if device[k] is not None]
        _LOGGER.debug(
            "Device %r (id=%s): non-null keys = %s", device_name, device_id, available_keys
        )
        matched = []
        for description in SENSOR_DESCRIPTIONS:
            if device.get(description.key) is not None:
                matched.append(description.key)
                entities.append(SmartMeSensorEntity(coordinator, device_id, description))
        _LOGGER.debug(
            "Device %r: creating %d sensor(s): %s", device_name, len(matched), matched
        )

    apt_meter = entry.options.get(CONF_APARTMENT_METER)
    solar_meter = entry.options.get(CONF_SOLAR_METER)
    grid_meter = entry.options.get(CONF_GRID_METER)
    wallbox_meter = entry.options.get(CONF_WALLBOX_METER)
    solar_divisor = float(entry.options.get(CONF_SOLAR_DIVISOR, DEFAULT_SOLAR_DIVISOR))

    if apt_meter and solar_meter:
        _LOGGER.debug(
            "Setting up Energy Dashboard virtual sensors (apartment=%s, solar=%s, grid=%s, wallbox=%s, divisor=%s)",
            apt_meter,
            solar_meter,
            grid_meter,
            wallbox_meter,
            solar_divisor,
        )
        entities.extend(
            [
                SmartMeVirtualEnergySensor(
                    coordinator=coordinator,
                    entry_id=entry.entry_id,
                    apartment_meter_id=apt_meter,
                    solar_meter_id=solar_meter,
                    grid_meter_id=grid_meter,
                    wallbox_meter_id=wallbox_meter,
                    solar_divisor=solar_divisor,
                    kind="grid",
                    name="Apartment Grid Energy",
                    unique_id_suffix="apartment_grid_energy",
                ),
                SmartMeVirtualEnergySensor(
                    coordinator=coordinator,
                    entry_id=entry.entry_id,
                    apartment_meter_id=apt_meter,
                    solar_meter_id=solar_meter,
                    grid_meter_id=grid_meter,
                    wallbox_meter_id=wallbox_meter,
                    solar_divisor=solar_divisor,
                    kind="solar",
                    name="Apartment Solar Energy",
                    unique_id_suffix="apartment_solar_energy",
                ),
                SmartMeVirtualPowerSensor(
                    coordinator=coordinator,
                    entry_id=entry.entry_id,
                    apartment_meter_id=apt_meter,
                    solar_meter_id=solar_meter,
                    grid_meter_id=grid_meter,
                    wallbox_meter_id=wallbox_meter,
                    solar_divisor=solar_divisor,
                    kind="grid",
                    name="Apartment Grid Power",
                    unique_id_suffix="apartment_grid_power",
                    device_class=SensorDeviceClass.POWER,
                    unit=UnitOfPower.WATT,
                ),
                SmartMeVirtualPowerSensor(
                    coordinator=coordinator,
                    entry_id=entry.entry_id,
                    apartment_meter_id=apt_meter,
                    solar_meter_id=solar_meter,
                    grid_meter_id=grid_meter,
                    wallbox_meter_id=wallbox_meter,
                    solar_divisor=solar_divisor,
                    kind="solar",
                    name="Apartment Solar Power",
                    unique_id_suffix="apartment_solar_power",
                    device_class=SensorDeviceClass.POWER,
                    unit=UnitOfPower.WATT,
                ),
                SmartMeVirtualPowerSensor(
                    coordinator=coordinator,
                    entry_id=entry.entry_id,
                    apartment_meter_id=apt_meter,
                    solar_meter_id=solar_meter,
                    grid_meter_id=grid_meter,
                    wallbox_meter_id=wallbox_meter,
                    solar_divisor=solar_divisor,
                    kind="share",
                    name="Building Solar Share",
                    unique_id_suffix="building_solar_share",
                    device_class=None,
                    unit=PERCENTAGE,
                    icon="mdi:solar-power",
                ),
                SmartMeVirtualPowerSensor(
                    coordinator=coordinator,
                    entry_id=entry.entry_id,
                    apartment_meter_id=apt_meter,
                    solar_meter_id=solar_meter,
                    grid_meter_id=grid_meter,
                    wallbox_meter_id=wallbox_meter,
                    solar_divisor=solar_divisor,
                    kind="surplus",
                    name="Building Solar Surplus Power",
                    unique_id_suffix="building_solar_surplus_power",
                    device_class=SensorDeviceClass.POWER,
                    unit=UnitOfPower.WATT,
                    icon="mdi:solar-power-variant",
                ),
            ]
        )

        if wallbox_meter:
            entities.extend(
                [
                    SmartMeVirtualEnergySensor(
                        coordinator=coordinator,
                        entry_id=entry.entry_id,
                        apartment_meter_id=apt_meter,
                        solar_meter_id=solar_meter,
                        grid_meter_id=grid_meter,
                        wallbox_meter_id=wallbox_meter,
                        solar_divisor=solar_divisor,
                        kind="wallbox_grid",
                        name="Wallbox Grid Energy",
                        unique_id_suffix="wallbox_grid_energy",
                    ),
                    SmartMeVirtualEnergySensor(
                        coordinator=coordinator,
                        entry_id=entry.entry_id,
                        apartment_meter_id=apt_meter,
                        solar_meter_id=solar_meter,
                        grid_meter_id=grid_meter,
                        wallbox_meter_id=wallbox_meter,
                        solar_divisor=solar_divisor,
                        kind="wallbox_solar",
                        name="Wallbox Solar Energy",
                        unique_id_suffix="wallbox_solar_energy",
                    ),
                    SmartMeVirtualPowerSensor(
                        coordinator=coordinator,
                        entry_id=entry.entry_id,
                        apartment_meter_id=apt_meter,
                        solar_meter_id=solar_meter,
                        grid_meter_id=grid_meter,
                        wallbox_meter_id=wallbox_meter,
                        solar_divisor=solar_divisor,
                        kind="wallbox_grid",
                        name="Wallbox Grid Power",
                        unique_id_suffix="wallbox_grid_power",
                        device_class=SensorDeviceClass.POWER,
                        unit=UnitOfPower.WATT,
                    ),
                    SmartMeVirtualPowerSensor(
                        coordinator=coordinator,
                        entry_id=entry.entry_id,
                        apartment_meter_id=apt_meter,
                        solar_meter_id=solar_meter,
                        grid_meter_id=grid_meter,
                        wallbox_meter_id=wallbox_meter,
                        solar_divisor=solar_divisor,
                        kind="wallbox_solar",
                        name="Wallbox Solar Power",
                        unique_id_suffix="wallbox_solar_power",
                        device_class=SensorDeviceClass.POWER,
                        unit=UnitOfPower.WATT,
                    ),
                    SmartMeVirtualPowerSensor(
                        coordinator=coordinator,
                        entry_id=entry.entry_id,
                        apartment_meter_id=apt_meter,
                        solar_meter_id=solar_meter,
                        grid_meter_id=grid_meter,
                        wallbox_meter_id=wallbox_meter,
                        solar_divisor=solar_divisor,
                        kind="wallbox_available_solar",
                        name="Wallbox Available Solar Power",
                        unique_id_suffix="wallbox_available_solar_power",
                        device_class=SensorDeviceClass.POWER,
                        unit=UnitOfPower.WATT,
                        icon="mdi:ev-station",
                    ),
                ]
            )

    _LOGGER.debug("Total sensor entities to register: %d", len(entities))
    async_add_entities(entities)


class SmartMeSensorEntity(
    CoordinatorEntity[SmartMeDataUpdateCoordinator], SensorEntity
):
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SmartMeDataUpdateCoordinator,
        device_id: str,
        description: SmartMeSensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description: SmartMeSensorEntityDescription = description
        self._device_id = device_id
        self._attr_unique_id = f"{device_id}_{description.unique_id_suffix or description.key}"

    @property
    def _device_data(self) -> dict[str, Any]:
        for device in self.coordinator.data:
            if device["id"] == self._device_id:
                return device
        return {}

    @property
    def device_info(self) -> DeviceInfo:
        data = self._device_data
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_id)},
            name=data.get("name") or f"Smart-me {self._device_id}",
            manufacturer="Smart-me",
            model=METER_ENERGY_TYPE_NAMES.get(
                data.get("deviceEnergyType", 0), "Unknown"
            ),
            serial_number=str(data["serial"]) if data.get("serial") else None,
        )

    @property
    def native_value(self) -> float | None:
        value = self._device_data.get(self.entity_description.key)
        if value is None:
            return None
        if self.entity_description.value_fn is not None:
            return self.entity_description.value_fn(value)
        return value

    @property
    def native_unit_of_measurement(self) -> str | None:
        if self.entity_description.unit_key:
            return self._device_data.get(self.entity_description.unit_key)
        return self.entity_description.native_unit_of_measurement


def _find_device(
    devices: list[dict[str, Any]], device_id: str | None
) -> dict[str, Any] | None:
    if not device_id:
        return None
    for device in devices:
        if device.get("id") == device_id:
            return device
    return None


def _virtual_device_info(entry_id: str, has_grid_meter: bool) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry_id}_energy_dashboard")},
        name="Smart-me Energy Dashboard",
        manufacturer="Smart-me",
        model="ZEV / Shared Solar" if has_grid_meter else "Shared Solar Pool",
    )


class SmartMeVirtualEnergySensor(
    CoordinatorEntity[SmartMeDataUpdateCoordinator], RestoreSensor
):
    """Persistent cumulative kWh sensor splitting apartment consumption into solar & grid."""

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 3

    def __init__(
        self,
        coordinator: SmartMeDataUpdateCoordinator,
        entry_id: str,
        apartment_meter_id: str,
        solar_meter_id: str,
        grid_meter_id: str | None,
        wallbox_meter_id: str | None,
        solar_divisor: float,
        kind: str,
        name: str,
        unique_id_suffix: str,
    ) -> None:
        super().__init__(coordinator)
        self._entry_id = entry_id
        self._apartment_meter_id = apartment_meter_id
        self._solar_meter_id = solar_meter_id
        self._grid_meter_id = grid_meter_id
        self._wallbox_meter_id = wallbox_meter_id
        self._solar_divisor = solar_divisor
        self._kind = kind
        self._attr_name = name
        self._attr_unique_id = f"{entry_id}_{unique_id_suffix}"
        self._attr_native_value: float | None = None
        self._last_readings: MeterCounters | None = None
        self._last_solar_share_pct: float | None = None

    @property
    def device_info(self) -> DeviceInfo:
        return _virtual_device_info(self._entry_id, bool(self._grid_meter_id))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs: dict[str, Any] = {
            "calculation_mode": "zev" if self._grid_meter_id else "solar_pool",
        }
        if not self._grid_meter_id:
            attrs["solar_divisor"] = self._solar_divisor
        if self._last_solar_share_pct is not None:
            attrs["last_solar_share_pct"] = self._last_solar_share_pct
        if self._last_readings is not None:
            attrs["last_readings"] = self._last_readings.to_dict()
        return attrs

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_sensor_data = await self.async_get_last_sensor_data()
        last_state = await self.async_get_last_state()

        if last_sensor_data and isinstance(last_sensor_data.native_value, (int, float)):
            self._attr_native_value = float(last_sensor_data.native_value)
        else:
            self._attr_native_value = 0.0

        if last_state and last_state.attributes:
            self._last_readings = MeterCounters.from_dict(
                last_state.attributes.get("last_readings")
            )

        self._process_coordinator_data()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._process_coordinator_data()
        self.async_write_ha_state()

    def _process_coordinator_data(self) -> None:
        devices = self.coordinator.data or []
        apt_dev = _find_device(devices, self._apartment_meter_id)
        solar_dev = _find_device(devices, self._solar_meter_id)
        grid_dev = _find_device(devices, self._grid_meter_id)
        wallbox_dev = _find_device(devices, self._wallbox_meter_id)

        require_wallbox = self._kind in ("wallbox_grid", "wallbox_solar")
        current = extract_meter_counters(
            apt_dev,
            solar_dev,
            grid_dev,
            wallbox_dev,
            require_grid=bool(self._grid_meter_id),
            require_wallbox=require_wallbox,
        )
        if current is None:
            return

        if self._last_readings is not None:
            step = calculate_energy_step(
                self._last_readings,
                current,
                solar_divisor=self._solar_divisor,
            )
            if self._kind == "solar":
                delta = step.apartment_solar_kwh
            elif self._kind == "grid":
                delta = step.apartment_grid_kwh
            elif self._kind == "wallbox_solar":
                delta = step.wallbox_solar_kwh
            else:
                delta = step.wallbox_grid_kwh
            base = self._attr_native_value if self._attr_native_value is not None else 0.0
            self._attr_native_value = round(base + delta, 6)
            self._last_solar_share_pct = round(step.solar_share * 100.0, 1)

        self._last_readings = current


class SmartMeVirtualPowerSensor(
    CoordinatorEntity[SmartMeDataUpdateCoordinator], SensorEntity
):
    """Live power / solar-share virtual sensor for shared solar / ZEV setups."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: SmartMeDataUpdateCoordinator,
        entry_id: str,
        apartment_meter_id: str,
        solar_meter_id: str,
        grid_meter_id: str | None,
        wallbox_meter_id: str | None,
        solar_divisor: float,
        kind: str,
        name: str,
        unique_id_suffix: str,
        device_class: SensorDeviceClass | None,
        unit: str,
        icon: str | None = None,
    ) -> None:
        super().__init__(coordinator)
        self._entry_id = entry_id
        self._apartment_meter_id = apartment_meter_id
        self._solar_meter_id = solar_meter_id
        self._grid_meter_id = grid_meter_id
        self._wallbox_meter_id = wallbox_meter_id
        self._solar_divisor = solar_divisor
        self._kind = kind
        self._attr_name = name
        self._attr_unique_id = f"{entry_id}_{unique_id_suffix}"
        self._attr_device_class = device_class
        self._attr_native_unit_of_measurement = unit
        if icon is not None:
            self._attr_icon = icon

    @property
    def device_info(self) -> DeviceInfo:
        return _virtual_device_info(self._entry_id, bool(self._grid_meter_id))

    @property
    def native_value(self) -> float | None:
        devices = self.coordinator.data or []
        require_wallbox = self._kind in (
            "wallbox_grid",
            "wallbox_solar",
            "wallbox_available_solar",
        )
        snapshot = calculate_power_snapshot(
            _find_device(devices, self._apartment_meter_id),
            _find_device(devices, self._solar_meter_id),
            _find_device(devices, self._grid_meter_id),
            _find_device(devices, self._wallbox_meter_id),
            solar_divisor=self._solar_divisor,
            require_grid=bool(self._grid_meter_id),
            require_wallbox=require_wallbox,
        )
        if snapshot is None:
            return None
        if self._kind == "solar":
            return snapshot.apartment_solar_w
        if self._kind == "grid":
            return snapshot.apartment_grid_w
        if self._kind == "share":
            return snapshot.building_solar_share_pct
        if self._kind == "surplus":
            return snapshot.building_surplus_w
        if self._kind == "wallbox_solar":
            return snapshot.wallbox_solar_w
        if self._kind == "wallbox_grid":
            return snapshot.wallbox_grid_w
        if self._kind == "wallbox_available_solar":
            return snapshot.wallbox_available_solar_w
        return None
