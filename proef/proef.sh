#!/bin/sh
# Proefversie van Mijn Slim Huis op één eigen Home Assistant zetten, buiten de Marketplace, beta's en releases om.
# Draai dit in de Terminal van die Home Assistant. Nooit bij een klant.
#
#   ... | sh -s aan      proefversie erop (de gewone versie wordt bewaard)
#   ... | sh -s uit      gewone versie terug
#   ... | sh -s stand    welke versie staat er nu?
set -eu

TAK="${PROEF_TAK:-proef/slimme-regels}"
BRON="${PROEF_BRON:-https://codeload.github.com/johanhjacobs/mijnslimhuis-ha/tar.gz/refs/heads/$TAK}"
CONFIG="${PROEF_CONFIG:-}"
if [ -z "$CONFIG" ]; then
  for m in /homeassistant /config; do [ -f "$m/configuration.yaml" ] && CONFIG="$m" && break; done
fi
[ -n "$CONFIG" ] || { echo "Geen Home Assistant-map gevonden. Draai dit in de Terminal van Home Assistant."; exit 1; }

DOEL="$CONFIG/custom_components/mijnslimhuis"
KAST="$CONFIG/.mijnslimhuis-proef"        # buiten custom_components, anders ziet Home Assistant twee versies
GEWOON="$KAST/gewoon"

versie() { sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$1/manifest.json" 2>/dev/null || true; }
is_proef() { case "$(versie "$1")" in *proef*) return 0 ;; *) return 1 ;; esac; }

wissel() {                                # $1 = nieuwe map, komt in één keer op de plek van de oude
  rm -rf "$KAST/weg"
  [ ! -d "$DOEL" ] || mv "$DOEL" "$KAST/weg"
  if ! mv "$1" "$DOEL"; then [ ! -d "$KAST/weg" ] || mv "$KAST/weg" "$DOEL"; echo "Wisselen lukte niet, alles staat zoals het stond."; exit 1; fi
}

case "${1:-stand}" in
  aan)
    [ -d "$DOEL" ] || { echo "Mijn Slim Huis staat hier niet. Installeer eerst de gewone versie."; exit 1; }
    mkdir -p "$KAST"; rm -rf "$KAST/uitpakken"; mkdir "$KAST/uitpakken"
    echo "Proefversie ophalen ($TAK)..."
    curl -fsSL "$BRON" -o "$KAST/proef.tar.gz"
    tar -xzf "$KAST/proef.tar.gz" -C "$KAST/uitpakken"
    NIEUW=$(find "$KAST/uitpakken" -type d -path '*/custom_components/mijnslimhuis' | head -n 1)
    [ -n "$NIEUW" ] && is_proef "$NIEUW" || { echo "Dit is geen proefversie. Er is niets veranderd."; rm -rf "$KAST/uitpakken" "$KAST/proef.tar.gz"; exit 1; }
    if ! is_proef "$DOEL"; then rm -rf "$GEWOON"; cp -a "$DOEL" "$GEWOON"; echo "Gewone versie $(versie "$GEWOON") bewaard."; fi
    wissel "$NIEUW"
    rm -rf "$KAST/uitpakken" "$KAST/proef.tar.gz" "$KAST/weg"
    echo "Klaar: $(versie "$DOEL") staat erop. Herstart nu Home Assistant."
    ;;
  uit)
    is_proef "$DOEL" || { echo "Er staat geen proefversie, maar $(versie "$DOEL"). Er is niets veranderd."; exit 0; }
    [ -f "$GEWOON/manifest.json" ] || { echo "Geen bewaarde gewone versie. Download Mijn Slim Huis opnieuw in de Marketplace en herstart."; exit 1; }
    rm -rf "$KAST/terug"; cp -a "$GEWOON" "$KAST/terug"
    wissel "$KAST/terug"
    rm -rf "$KAST/weg"
    echo "Klaar: gewone versie $(versie "$DOEL") staat terug. Herstart nu Home Assistant."
    ;;
  stand)
    echo "Nu: $(versie "$DOEL")"
    [ ! -f "$GEWOON/manifest.json" ] || echo "Bewaarde gewone versie: $(versie "$GEWOON")"
    ;;
  *) echo "Kies aan, uit of stand."; exit 1 ;;
esac
