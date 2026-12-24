DOMAIN = "smart_me"
API_BASE_URL = "https://api.smart-me.com/api"
DEFAULT_SCAN_INTERVAL = 60  # seconds
MIN_SCAN_INTERVAL = 10  # seconds
MAX_SCAN_INTERVAL = 3600  # seconds

# Options Flow keys for Energy Dashboard / ZEV virtual sensors
CONF_SCAN_INTERVAL = "scan_interval"
CONF_APARTMENT_METER = "apartment_meter"
CONF_SOLAR_METER = "solar_meter"
CONF_GRID_METER = "grid_meter"
CONF_WALLBOX_METER = "wallbox_meter"
CONF_SOLAR_DIVISOR = "solar_divisor"
DEFAULT_SOLAR_DIVISOR = 1.0

METER_ENERGY_TYPE_NAMES: dict[int, str] = {
    0: "Unknown",
    1: "Electricity",
    2: "Water",
    3: "Gas",
    4: "Heat",
    5: "HCA",
    6: "All Meters",
    7: "Temperature",
    8: "M-BUS Gateway",
    9: "RS-485 Gateway",
    10: "Custom Device",
    11: "Compressed Air",
    12: "Solar Log",
    13: "Virtual Meter",
    14: "Wireless M-BUS Gateway",
}
