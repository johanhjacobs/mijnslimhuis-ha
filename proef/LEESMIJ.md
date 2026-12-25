# Proefversie: slimme regels

Losse testroute, buiten de Marketplace, beta's en releases om. Alleen voor een eigen test-Home Assistant.

In de Terminal van Home Assistant:

```sh
P=https://raw.githubusercontent.com/johanhjacobs/mijnslimhuis-ha/proef/slimme-regels/proef/proef.sh
curl -fsSL $P | sh -s aan && ha core check && ha core restart    # proefversie erop
curl -fsSL $P | sh -s uit && ha core check && ha core restart    # gewone versie terug
curl -fsSL $P | sh -s stand    # welke versie staat er?
```

Nieuwere proefversie? Gewoon nog eens `aan`. Een update via de Marketplace zet de gewone versie terug; draai dan
opnieuw `aan`. Op deze tak maken we nooit een tag of release, dus klanten zien er niets van.
