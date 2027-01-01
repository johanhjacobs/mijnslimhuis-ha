"""Constanten voor Mijn Slim Huis."""
from datetime import timedelta

DOMAIN = "mijnslimhuis"

CONF_ADMIN_USER = "admin_user"
CONF_TUNNEL_EXTERNAL_CHECK = "tunnel_external_check"
CONF_SHOW_HOUSE_POWER = "show_house_power"
CONF_HOUSE_STYLE = "house_style"            # huisje in de energiestroom op Start
HOUSE_STYLES = ["modern", "hollands", "schuur", "aanbouw", "bungalow", "kasteel", "tent", "wit", "blokjes"]
DEFAULT_HOUSE_STYLE = "schuur"
CONF_PHASE_FUSE = "phase_fuse"              # zekering per fase (A), voor het grafiekje Fases op Start
PHASE_FUSES = ["25", "35"]
DEFAULT_PHASE_FUSE = "25"
DEFAULT_ADMIN_USER = "admin"
CONF_SMART_RULES = "smart_rules"            # slimme regels: in ontwikkeling, standaard uit
CONF_COSTS = "costs"                        # dashboard Kosten en blok Kosten: standaard uit
CONF_AUTO_TARIFFS = "auto_tariffs"          # nieuwe tarieven van mijnslimhuis.nl vanzelf laten ingaan: standaard aan
CONF_KIOSK = "kiosk"                        # tablet aan de muur: in ontwikkeling, standaard uit

# Dynamische stroomprijs (Nord Pool, NL). Leverancier, opslagen, btw en uur/kwartier staan hier los van het stroomcontract:
# ze gelden zolang Kosten uit staat. Staat Kosten aan, dan geldt het contract (contracten.py).
CONF_DYNAMIC_PRICE = "dynamic_price"
CONF_PRICE_SUPPLIER = "price_supplier"        # id uit stroomtarieven.json, of SUPPLIER_OWN
CONF_PRICE_MARKUP = "price_markup"            # inkoopopslag leverancier, EUR/kWh incl. btw
CONF_PRICE_MARKUP_SELL = "price_markup_sell"  # terugleveropslag, EUR/kWh incl. btw (negatief = kosten)
CONF_PRICE_VAT = "price_vat"                  # procent
SIGNAL_SOLAR_THRESHOLD = "mijnslimhuis_solar_threshold"   # zon-drempel gewijzigd: zon-sensor meteen bijwerken
CONF_SOLAR_THRESHOLD = "solar_threshold"      # W: zonverwachting boven dit vermogen telt als "zon"
DEFAULT_SOLAR_THRESHOLD = 1000
CONF_PRICE_VAT_SELL = "price_vat_sell"        # btw ook over teruglevering?
CONF_PRICE_START_CHART = "price_start_chart"  # inkoop, verkoop of beide
CONF_PRICE_RESOLUTION = "price_resolution"    # uur of kwartier ("leverancier" = oude waarde, wordt omgezet)
CONF_BLOCK_RULE = "block_rule"                # hoe groene en rode blokken gekozen worden (REGELS in blokken.py)
SUPPLIER_OWN = "eigen"
CONF_PRICE_SAVED = "price_saved"              # per leverancier de laatst ingevulde opslagen (terugschakelen)
CONF_PRICE_AUTO = "price_auto"                # per leverancier de laatst van mijnslimhuis.nl overgenomen waarden
CONF_PRICE_FILLED = "price_filled"            # opslagen al eens overgenomen van de gekozen leverancier
CHART_BUY, CHART_SELL, CHART_BOTH = "inkoop", "verkoop", "beide"
RES_SUPPLIER, RES_HOUR, RES_QUARTER = "leverancier", "uur", "kwartier"
DEFAULT_PRICE_RESOLUTION = RES_HOUR     # de meeste leveranciers rekenen (nog) het uurgemiddelde
# Standaardwaarden zolang mijnslimhuis.nl niets anders zegt (zie STROOMTARIEVEN_URL).
DEFAULT_PRICE_MARKUP = 0.02
DEFAULT_PRICE_MARKUP_SELL = 0.0
DEFAULT_PRICE_VAT = 21.0
DEFAULT_PRICE_VAT_SELL = False          # na salderen (2027) betalen leveranciers de kale prijs
DEFAULT_ENERGY_TAX = {2026: 0.11085, 2027: 0.10648}   # energiebelasting per kWh incl. btw, per jaar
DEFAULT_GAS_TAX = {2026: 0.72680, 2027: 0.74569}      # energiebelasting per m³ gas incl. btw, per jaar
STROOMTARIEVEN_URL = "https://mijnslimhuis.nl/stroomtarieven.json"
STROOMTARIEVEN_PAGE = "https://mijnslimhuis.nl/stroomtarieven"   # dezelfde gegevens, leesbaar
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

# Gebeurtenis als een slimme regel iets te melden heeft: soort, apparaat, titel en tekst. Voor eigen automatiseringen.
EVENT_BERICHT = f"{DOMAIN}_bericht"
