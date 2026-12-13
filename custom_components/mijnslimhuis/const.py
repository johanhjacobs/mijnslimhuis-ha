"""Constanten voor Mijn Slim Huis."""
from datetime import timedelta

DOMAIN = "mijnslimhuis"

CONF_ADMIN_USER = "admin_user"
CONF_TUNNEL_EXTERNAL_CHECK = "tunnel_external_check"
CONF_SHOW_HOUSE_POWER = "show_house_power"
DEFAULT_ADMIN_USER = "admin"

# Dynamische stroomprijs (Nord Pool, NL)
CONF_DYNAMIC_PRICE = "dynamic_price"
CONF_PRICE_MARKUP = "price_markup"   # EUR/kWh, exclusief btw
CONF_PRICE_VAT = "price_vat"         # procent
# Standaardopslag: energiebelasting 2026 (EUR 0,0916 excl. btw) plus een gangbare
# inkoopvergoeding van ongeveer 2 cent. De klant zet hier zijn eigen contract in.
DEFAULT_PRICE_MARKUP = 0.11
DEFAULT_PRICE_VAT = 21.0
PRICE_SCAN_INTERVAL = timedelta(minutes=30)

# Labels die in de oude golden machine werden gebruikt; blijven werken.
LABEL_SOLAR_ENERGY = "zon_opwek"
LABEL_SOLAR_POWER = "zon_vermogen"

SYSTEM_SCAN_INTERVAL = timedelta(minutes=2)
P1_ONLINE_WINDOW = timedelta(minutes=5)

# Beheer op afstand
STORAGE_VERSION = 1
ACCESS_ALLOWED = "allowed"      # vaste toegang
ACCESS_BLOCKED = "blocked"      # alleen lokaal
ACCESS_TEMPORARY = "temporary"  # tijdelijk, tot een vast tijdstip
TEMP_ACCESS_DURATION = timedelta(hours=24)

# Het notificatie-id van de backupknop
NOTIFY_BACKUP = "msh_backup"
NOTIFY_UPDATES = "msh_updates"
