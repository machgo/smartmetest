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
3. Save — a new **Smart-me Energy Dashboard** device is created with persistent (`total_increasing`) and live sensors:
   - `Apartment Grid Energy` (`kWh`)
   - `Apartment Solar Energy` (`kWh`)
   - `Apartment Grid Power` (`W`)
   - `Apartment Solar Power` (`W`)
   - `Building Solar Share` (`%`)
   - `Building Solar Surplus Power` (`W`)
4. In Home Assistant **Settings → Dashboards → Energy**:
   - **Electricity grid → Grid consumption**: select **Apartment Grid Energy**
   - **Solar panels → Solar production**: select **Apartment Solar Energy**
   - Leave **Return to grid** empty (the split ensures `Grid consumption + Solar production = Apartment total consumption`).
