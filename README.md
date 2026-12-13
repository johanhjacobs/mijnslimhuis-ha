# Mijn Slim Huis (Home Assistant-integratie)

Vervangt de golden machine: één integratie in plaats van `packages/mijnslimhuis.yaml`,
`msh_systeem.py`, `beheer_toegang.py`, helpers, timer, counter en automations.

**Versie 0.12.0.** Getest in een echte Home Assistant (zie "Tests"), nog niet bij een klant.

## Wat zit erin

Alles hangt onder één apparaat "Mijn Slim Huis".

| Entiteit | Bron |
|---|---|
| Verbruik, Export (kWh), Netvermogen (W) | P1-meter, automatisch herkend (HomeWizard HWE-P1 of DSMR) |
| Zonne-opwek (kWh), Zonvermogen (W), Zonverbruik nu (W), Zonne-opwek vandaag | zonnepanelen in het Energiedashboard (opwek en vermogen), of via de labels `zon_opwek` / `zon_vermogen` |
| Zon verwacht rest vandaag / morgen | alle Forecast.Solar-vlakken opgeteld |
| CPU-temperatuur, Schijfruimte vrij, Draait sinds, Laatste backup | systeem / Supervisor |
| P1-meter online, Herstart nodig, Cloudflare-tunnel | idem |
| Updates beschikbaar (aantal, `lijst`, `advies`, `te_installeren`) | alle `update`-entiteiten; ESPHome, Supervisor en een verse Core x.0 tellen niet als "kan nu" |
| Knoppen: Backup maken, Herstarten, Uitzetten | Supervisor; herstarten en uitzetten geweigerd zolang er een update bezig is |
| Schakelaar Beheer op afstand toestaan; knoppen 24 uur toegang geven / stoppen; sensor Tijdelijke toegang tot | zet het beheer-account op "alleen lokaal inloggen", **zonder token** |

Zonder Supervisor (Container-installatie) blijven de systeemsensoren "niet beschikbaar"; de energiesensoren werken gewoon.

### Beheer op afstand
- Standaard, en na een nieuwe of verloren stand, staat de toegang **aan**. Zo sluit Mijn Slim Huis zichzelf nooit per ongeluk buiten.
- Het beheer-account is de gebruiker met naam of inlognaam `admin` (instelbaar in de opties).
- Tijdelijke toegang (24 uur) wordt bewaard en loopt ook af als Home Assistant ondertussen herstart.
- Verwijder je de integratie, dan wordt het account weer ontgrendeld.
- Vind je de gebruiker niet, dan wordt de schakelaar "niet beschikbaar" en komt er een reparatiemelding.

## Installeren

Instellingen > Marketplace > drie puntjes > Aangepaste repository > `https://github.com/johanhjacobs/mijnslimhuis-ha`, type Integratie.
Installeer, herstart Home Assistant als dat gevraagd wordt, en voeg daarna de integratie toe onder Apparaten & services.

Handmatig: kopieer `custom_components/mijnslimhuis/` naar `/config/custom_components/` en herstart.

Controleer na het installeren: Apparaten > Mijn Slim Huis > **Diagnostische gegevens downloaden**. Daar staat welke P1-bron en welke zonne-sensoren gevonden zijn.

## Updates uitvoeren

- **Nu bijwerken** (knop): installeert alle updates die veilig kunnen. Eerst add-ons en integraties een voor een, dan Core (altijd met back-up vooraf), anders het besturingssysteem. Marketplace-integraties vragen daarna een herstart van Home Assistant; die gebeurt vanzelf.
- **'s Nachts automatisch bijwerken** (schakelaar, standaard uit): om 03:30 dezelfde ronde, en om 04:30 een herstart van de computer als de Supervisor daarom vraagt.
- Na een herstart gaat een lopende ronde na 3 minuten verder. Meer dan 5 rondes achter elkaar doet hij niet: dan stopt hij en komt er een melding "Bijwerken gestopt" (vangnet tegen een herstartlus).
- Uitgesloten: ESPHome-firmware (per apparaat), de Supervisor (gaat vanzelf) en een verse Core x.y.0 (wacht op x.y.1).
- Herstarten en uitzetten worden geweigerd zolang er bijgewerkt wordt.

## Energiedashboard

Zonnepanelen en batterijen stel je in het Energiedashboard van Home Assistant in; de integratie leest ze daar en heeft er geen eigen instelling voor. Meerdere omvormers kan: ze worden opgeteld. Een zonnepaneel of batterij erbij of eraf wordt binnen tien minuten opgepikt. Staat er in het Energiedashboard nog helemaal niets, dan koppelt de integratie eenmalig alleen het net (afname, teruglevering en netvermogen van de P1). Wat al is ingesteld of later wordt aangepast, blijft ongemoeid. De ingebouwde zonne-opwekgrafiek op Start gebruikt de zonnepanelen uit het Energiedashboard.

Installaties van vóór versie 0.9 die hun omvormers in de opties hadden gekozen, blijven werken zolang er in het Energiedashboard geen zonnepanelen staan.

## Batterij

Er is niets in te stellen: de integratie leest alle batterijen uit het Energiedashboard en telt ze op. Op Start komen twee meters: **Batterij** (vermogen met wijzer, laden roze en ontladen blauwgroen, zoals in het Energiedashboard) en **Laadniveau** (van alle batterijen samen, gewogen naar capaciteit). Daarvoor bestaan de sensoren *Batterij vermogen* (som, positief = ontladen, zoals in Home Assistant) en *Batterij laadniveau*.

Het vermogen komt uit het vermogensveld van de batterij in het Energiedashboard. Het laadniveau en de capaciteit zoekt de integratie in dezelfde batterijbron, op soort en niet op veldnaam: een sensor met eenheid % is het laadniveau, een getal is de handmatig ingevulde capaciteit in kWh en een niet-cumulatieve sensor in Wh, kWh of MWh is de capaciteitssensor. Met de capaciteit van alle batterijen telt een grote batterij zwaarder mee; ontbreekt de capaciteit bij een van de batterijen, dan is het het gewone gemiddelde. Stel je in het Energiedashboard geen vermogen of laadniveau in, dan ontbreekt die sensor en die meter. Een batterij erbij of eraf wordt binnen tien minuten opgepikt.

## Stroomprijzen

Staat de eigen **dynamische stroomprijs** aan (zie hieronder), dan gebruikt de grafiek die; ook dan is apexcharts-card nodig. Anders: is de integratie **EnerPrice** (`nl_day_ahead_prices`) ingesteld én staat de HACS-kaart **apexcharts-card** als bron geregistreerd, dan komt op Start een grafiek **Stroomprijs** (all-in, in ct/kWh, 30 uur) met de huidige prijs in de kop en een lijn bij "Nu". De staven zijn gekleurd naar prijsniveau, relatief aan de prijzen die de grafiek toont (van 2 uur geleden tot 28 uur vooruit): de goedkoopste 20% groen, tot de mediaan lichtgroen, tot 80% oranje en de duurste 20% rood. De grenzen worden berekend zodra het dashboard wordt geopend, dus elke dag is bruikbaar, ook als alle prijzen hoog of laag liggen. Kleuren en percentages staan als `PRICE_COLOURS` en `PRICE_PERCENTILES` bovenin `dashboards.py`. Met te weinig prijzen vallen de kleuren terug op vaste grenzen (`PRICE_LEVELS`).

De sensoren worden herkend aan hun attributen, niet aan hun naam: `all_in_prices` voor de all-in prijs en een entiteit die eindigt op `current_all_in_price` voor de huidige prijs. Is er geen all-in sensor, dan toont de grafiek de marktprijs (attribuut `prices`, EUR/kWh). Ontbreekt EnerPrice of de kaart, dan blijft de grafiek weg.

### Dynamische stroomprijs (Nord Pool)

In de opties staat **Dynamische stroomprijs tonen** (standaard uit). Aangezet haalt de integratie zelf de day-ahead-prijzen voor Nederland op bij Nord Pool (openbaar dataportaal, zonder account; dezelfde bron als de Nord Pool-integratie van Home Assistant) en maakt de sensor **Stroomprijs** (EUR/kWh, per kwartier):

- eindprijs = (marktprijs + **opslag**) × (1 + **btw**/100);
- de opslag is exclusief btw en bevat alles wat per kWh bovenop de marktprijs komt: inkoopvergoeding van de leverancier plus energiebelasting (2026: € 0,0916 excl. btw). Standaard € 0,11; de btw staat standaard op 21%. Beide stelt de klant in bij de opties;
- attributen: `marktprijs`, `opslag`, `btw`, `laagste_vandaag`, `hoogste_vandaag`, `gemiddelde_vandaag`, `morgen_bekend`, `vandaag` en `morgen` (lijsten met `start`, `eind`, `prijs`) en `all_in_prices` (`time`, `price`, zelfde vorm als EnerPrice). De lijsten komen niet in de database;
- de prijzen van vandaag worden één keer per dag opgehaald, die van morgen vanaf 12:00 tot ze er zijn (meestal rond 13:00). Is Nord Pool onbereikbaar, dan is alleen de sensor even niet beschikbaar; de rest van de integratie werkt door.

Staat de dynamische prijs aan, dan gebruikt de grafiek **Stroomprijs** op Start deze sensor in plaats van EnerPrice. Uitgezet verdwijnt de sensor weer. Voor de energiekosten in het Energiedashboard kan de sensor als "entiteit met de huidige prijs" worden gekozen.

## Huisverbruik

De sensor **Huisverbruik** (W) is in de opties aan of uit te zetten (standaard aan). Uitgezet verdwijnen de sensor en de meter. Hij toont wat het huis nu in totaal gebruikt: afname van het net min teruglevering, plus wat de zonnepanelen op dat moment opwekken. Zonder zonnepanelen is het de afname. Op Start staat hij als meter naast het netvermogen.

## Supervisor

De integratie praat met de Supervisor via de client die Home Assistant zelf levert (`aiohasupervisor`, via de socket). Er wordt nergens meer `SUPERVISOR_TOKEN` gebruikt: dat netwerkgebruik stopt in Home Assistant 2027.6.0 en geeft nu al de melding "Verouderd gebruik van het Supervisor API-token". De sensor Cloudflare-tunnel toont of de Cloudflared-add-on draait; de verbinding zelf controleren kan optioneel van buitenaf (zie opties), maar kan door Cloudflare-regels geblokkeerd worden.

## Zijbalk

Voor een gebruiker die nog geen zijbalk heeft ingesteld, zet de integratie eenmalig de volgorde **Start, Energie, Systeem**. Beheerders verbergen Mediabrowser en Takenlijst; andere gebruikers ook Logboek en Geschiedenis (zoals in de golden machine). Een volgorde die een gebruiker zelf heeft ingesteld of later aanpast, blijft ongemoeid. Nieuwe gebruikers krijgen hem ook.

## Dashboards

De integratie voegt twee dashboards toe in de zijbalk: **Start** (`/slimhuis-start`: huisverbruik, netvermogen, zon, 24-uurs grafiek, verwachting) en **Systeem** (`/slimhuis-systeem`: toegang op afstand, updates, computerstatus, knoppen voor backup, herstarten en uitzetten).
Ze worden bij het openen samengesteld uit de entiteiten van die installatie (via het entiteitenregister) en zijn alleen-lezen voor de klant. Een nieuwe versie van de integratie werkt ze dus bij elke klant vanzelf bij.
De velden voor beheer op afstand en updates zijn alleen zichtbaar voor het beheer-account (instelling `admin_user`), of voor iedereen als de schakelaar "Beheervelden ook voor familie tonen" aan staat.
Is de HACS-kaart `energy-custom-graph` als dashboardbron geregistreerd, dan gebruikt Start die voor de 24-uurs grafiek (zoals in de golden machine); anders de ingebouwde statistiekenkaart.
Een kaart verschijnt alleen als de bijbehorende entiteit bestaat (zonder zonnepanelen geen zonnemeter). In een klant die uit de golden machine is gekloond staan nog de oude dashboards "Start" en "Systeem"; verwijder die dan, anders staan er twee met dezelfde naam in de zijbalk.
Dit gebruikt interne onderdelen van Home Assistant (Lovelace). Mislukt de registratie na een HA-update, dan werkt de rest van de integratie gewoon door en staat er een waarschuwing in het log.

## Nog niet in de integratie (uit de golden machine v11)

- [ ] **Repairs-meldingen** die `controle.sh` vervangen: taal, tijdzone, valuta, locatie nog van de golden machine, geen MFA, backupwachtwoord.
- Blijft in de golden machine: taal/tijdzone/valuta, de HTTP-instelling voor Cloudflare, de add-ons met hun placeholders, de gebruikers admin en familie, het backupschema.

## Tests

```bash
uv venv --python 3.13 .venv && uv pip install --python .venv/bin/python -r requirements_test.txt
.venv/bin/python -m pytest
```

De tests laden de integratie in een echte Home Assistant, met een echt gebruikersaccount, het echte entiteitenregister en tijdsprongen. Ze draaien lokaal op Home Assistant 2026.2.3, en in GitHub Actions op de nieuwste versie die bij Python 3.13 past. Ze raken geen echte Supervisor, Cloudflare of P1-meter.

## Uitrollen bij klanten

1. Pas de code aan, zet `version` in `manifest.json` omhoog, commit en push naar `main`.
2. Zet een tag `vX.Y.Z` die gelijk is aan die versie. De release-workflow maakt dan de GitHub-release (een tag alleen is niet genoeg voor de Marketplace).
3. Bij elke klant verschijnt een update-entiteit voor deze integratie (alleen stabiele releases). Na het bijwerken is een herstart nodig.

## Licentie

MIT, zie `LICENSE`.
