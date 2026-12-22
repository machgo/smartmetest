# Smart-me for Home Assistant

![Smart-me logo](https://web.smart-me.com/wp-content/uploads/2023/07/smart-me_186×86.png)

A custom integration that connects [Smart-me](https://smart-me.com) energy meters to Home Assistant. It automatically discovers all devices linked to your Smart-me account and exposes their real-time measurements as sensors, updated every 60 seconds.

## Features

- Auto-discovers all Smart-me devices on your account
- Creates sensors for every available measurement per device: energy (total, tariffs, import/export), active power, voltage, current, power factor, temperature, and flow rate
- Energy sensors use `state_class: total_increasing` and are compatible with the Home Assistant Energy Dashboard
- Configured via the UI — no YAML required

## Installation

1. Copy the `custom_components/smart_me/` folder into your Home Assistant config directory under `custom_components/`.
2. Restart Home Assistant.
3. Go to **Settings → Devices & Services → Add Integration** and search for **Smart-me**.
4. Enter your Smart-me account email and password.

## Energy Dashboard Setup (Shared Solar / ZEV)

In multi-apartment buildings (e.g. a ZEV) where a single shared solar meter covers all apartments while your apartment meter measures your total consumption (solar + grid combined), you can enable virtual Energy Dashboard sensors directly in the integration:

1. Go to **Settings → Devices & Services → Smart-me → Configure**.
2. Select:
   - **Apartment meter**: your apartment's consumption meter
   - **Solar meter**: the building's shared PV meter
   - **Main building grid meter** *(optional, recommended)*: the building's bidirectional grid meter. When selected, the integration calculates your exact ZEV solar share per interval (100% solar whenever the building does not import from the grid, and exact proportional solar share otherwise).
   - **Solar pool divisor** *(only used without a main grid meter)*: `1` uses the full solar meter as available pool; set to the number of apartments (e.g. `16`) for a proportional share.
3. Save — a new **Smart-me Energy Dashboard** device is created with persistent (`total_increasing`) energy sensors and live power/status sensors:
   - `Apartment Grid Energy` (`kWh`) — cumulative grid consumption of your apartment
   - `Apartment Solar Energy` (`kWh`) — cumulative solar consumption of your apartment
   - `Apartment Grid Power` (`W`) — live grid power drawn by your apartment
   - `Apartment Solar Power` (`W`) — live solar power used by your apartment
   - `Building Solar Share` (`%`) — live solar share of the building (0–100%), useful for automations (e.g. start appliances when at 100%)
   - `Building Solar Surplus Power` (`W`) — live excess solar power exported to the grid (shows how much free PV capacity is currently left)
4. In Home Assistant **Settings → Dashboards → Energy**:
   - **Electricity grid → Grid consumption**: select **Apartment Grid Energy** *(optional: set your grid electricity price here)*
   - **Electricity grid → Grid power** *(if available in your HA version)*: select **Apartment Grid Power**
   - **Solar panels → Solar production**: select **Apartment Solar Energy**
   - **Solar panels → Solar power** *(if available in your HA version)*: select **Apartment Solar Power**
   - **Return to grid**: leave **empty** (since `Apartment Solar Energy` already represents only your self-consumed solar share, ensuring `Grid consumption + Solar production = Apartment total consumption`)
   - Do **not** add the raw apartment, solar, or main grid meters to the Energy Dashboard at the same time to avoid double counting.

> **Note:** The new sensors appear in the Energy Dashboard dropdowns after their first update (about 1–2 minutes after saving the options). Live power sensors are optional in the Energy Dashboard and can also be used on regular Lovelace dashboards or in automations.

