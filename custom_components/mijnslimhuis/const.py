"""Constanten voor Mijn Slim Huis."""
from datetime import timedelta

DOMAIN = "mijnslimhuis"

CONF_SOLAR_ENERGY = "solar_energy"
CONF_SOLAR_POWER = "solar_power"

# Labels die in de oude golden machine werden gebruikt; blijven werken.
LABEL_SOLAR_ENERGY = "zon_opwek"
LABEL_SOLAR_POWER = "zon_vermogen"

SYSTEM_SCAN_INTERVAL = timedelta(minutes=2)
SUPERVISOR_URL = "http://supervisor"
P1_ONLINE_WINDOW = timedelta(minutes=5)
