# AGENTS.md

Guidelines for working on the **Smart-me Home Assistant custom integration** (`custom_components/smart_me`).

## Project Overview

- Home Assistant custom component polling `https://api.smart-me.com/api/Devices` via `DataUpdateCoordinator` (configurable interval `10–3600s`, default `60s`).
- Exposes raw sensors per Smart-me device plus optional virtual **Smart-me Energy Dashboard** sensors for multi-apartment shared solar / ZEV setups (apartment meter, shared PV meter, optional bidirectional main building grid meter, optional separate wallbox meter).

## Key Files

- `custom_components/smart_me/energy.py`: Pure-Python ZEV / shared-solar math, unit normalization, and power/energy splitting (**must have zero `homeassistant` imports** so unit tests run locally without HA installed).
- `custom_components/smart_me/sensor.py`: Raw `SmartMeSensorEntity` plus virtual `SmartMeVirtualEnergySensor` (`RestoreSensor`, `TOTAL_INCREASING`) and `SmartMeVirtualPowerSensor` (`MEASUREMENT`).
- `custom_components/smart_me/config_flow.py`: Initial auth `ConfigFlow` and `SmartMeOptionsFlow` (dynamic meter dropdowns + polling interval).
- `custom_components/smart_me/coordinator.py`: API polling using HA's shared `async_get_clientsession`, normalizing API PascalCase keys to camelCase.
- `custom_components/smart_me/const.py`: Domain, API URL, option keys, scan interval bounds, and meter type mappings.
- `tests/test_energy.py`: Standard-library `unittest` suite loading `energy.py` directly via `importlib`.

## Domain & Smart-me Invariants

- **Smart-me API casing:** API returns PascalCase; `coordinator.py` normalizes keys to camelCase (`Id` → `id`, `ActivePower` → `activePower`).
- **Unit normalization:** Never combine readings across meters without normalizing via `to_kwh` (`Wh`/`kWh`/`MWh`) and `to_watts` (`W`/`kW`/`MW`).
- **PV meter polarity:** Smart-me PV meters wired in export direction report negative `counterReading` and negative `activePower` during production, and small *positive* `activePower` at night (inverter standby).
  - Never use naive `abs(activePower)` for PV production. Use `_solar_production_watts()` polarity detection.
  - Prefer `counterReadingExport` for PV energy when populated (immune to night standby dips), falling back to `abs(counterReading)`.
- **Main grid meter (ZEV):** The building's bidirectional grid meter physically nets out solar (`counterReadingImport`, `counterReadingExport`, `activePower` positive = import, negative = export).
  - Building solar used: `max(0, d_solar - d_grid_out)`.
  - If `d_grid_in == 0` and solar was produced/exported: `solar_share = 1.0`.
  - Otherwise: `solar_share = d_solar_used / (d_solar_used + d_grid_in)`.
- **Sum invariants:**
  - Always preserve `apartment_solar_kwh + apartment_grid_kwh == apartment_total_kwh` and `wallbox_solar_kwh + wallbox_grid_kwh == wallbox_total_kwh`.
  - Clamp negative counter deltas to `0.0` so `TOTAL_INCREASING` sensors never decrease on meter resets or glitches.
- **EV surplus charging target:** `wallbox_available_solar_w = building_surplus_w + wallbox_solar_w` (in ZEV mode). This must remain oscillation-free when the wallbox ramps up.

## Home Assistant Conventions

- **Never rename or change existing `unique_id`s** — doing so breaks HA entity registry, Recorder history, and Energy Dashboard bindings.
- **Persistence across restarts:** Virtual cumulative energy sensors inherit `RestoreSensor` and store both their accumulated kWh value and `last_readings` in `extra_state_attributes` so energy consumed during HA restarts is not lost.
- **Options reload:** Keep `entry.add_update_listener(_async_update_listener)` in `__init__.py` so option changes reload the entry automatically.
- **Translations:** Keep `strings.json`, `translations/en.json`, and `translations/de.json` in sync whenever adding or changing config/options fields or errors.

## Verification

Run these checks before finishing any change:

```bash
python3 -m unittest discover -s tests -v
python3 -m py_compile custom_components/smart_me/*.py tests/test_energy.py
python3 -m json.tool custom_components/smart_me/strings.json > /dev/null
python3 -m json.tool custom_components/smart_me/translations/en.json > /dev/null
python3 -m json.tool custom_components/smart_me/translations/de.json > /dev/null
```
