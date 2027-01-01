<p align="center">
  <img src="docs/images/logo.png" alt="Mijn Slim Huis de Kempen" width="400">
</p>

<h1 align="center">Mijn Slim Huis voor Home Assistant</h1>

<p align="center">
  Eén integratie die van een kale Home Assistant een compleet, Nederlandstalig energiedashboard maakt:<br>
  wat je huis nu doet, wat de zon brengt, wat je stroom kost en hoe het met de computer gaat.
</p>

<p align="center">
  <a href="https://github.com/johanhjacobs/mijnslimhuis-ha/releases/latest"><img alt="Laatste versie" src="https://img.shields.io/github/v/release/johanhjacobs/mijnslimhuis-ha?label=versie&color=488fc2"></a>
  <a href="https://github.com/johanhjacobs/mijnslimhuis-ha/releases"><img alt="Laatste beta" src="https://img.shields.io/github/v/release/johanhjacobs/mijnslimhuis-ha?include_prereleases&label=beta&color=9a6fd0"></a>
  <a href="https://github.com/johanhjacobs/mijnslimhuis-ha/actions/workflows/validate.yml"><img alt="Validate" src="https://github.com/johanhjacobs/mijnslimhuis-ha/actions/workflows/validate.yml/badge.svg"></a>
  <a href="#installeren"><img alt="Marketplace: aangepaste repository" src="https://img.shields.io/badge/Marketplace-aangepast-41bdf5"></a>
  <a href="LICENSE"><img alt="Licentie: eigen licentie, thuisgebruik" src="https://img.shields.io/badge/licentie-thuisgebruik-488fc2"></a>
</p>

<p align="center">
  <a href="https://mijnslimhuis.nl/handleiding">Handleiding voor bewoners</a> ·
  <a href="https://mijnslimhuis.nl/stroomtarieven">Stroomtarieven</a> ·
  <a href="#vooraf-nodig">Vooraf nodig</a> ·
  <a href="#installeren">Installeren</a> ·
  <a href="#entiteiten">Entiteiten</a> ·
  <a href="#ontwikkelen">Ontwikkelen</a>
</p>

<p align="center">
  <img src="docs/images/energiestroom.webp" alt="Dashboard Start, weergave energiestroom: zon, huis, net en thuisbatterij met pijlen en vermogens" width="900">
</p>

---

## Waarom

Mijn Slim Huis de Kempen installeert Home Assistant bij mensen thuis. Deze integratie levert alles wat zo'n installatie nodig heeft in één onderdeel: sensoren, dashboards, beheer en updates. Een nieuwe versie komt bij iedereen vanzelf goed aan.

- **Niets in te stellen voor de bewoner.** P1-meter, zonnepanelen en batterij komen uit het Energiedashboard van Home Assistant.
- **Eigen dashboards.** Start, Stroomprijzen, Kosten en Systeem zijn eigen kaarten (Lit, zelfgetekende SVG). Geen ApexCharts, card-mod of andere losse kaarten nodig.
- **Voorspelbaar.** De integratie gebruikt precies wat in het Energiedashboard staat en gaat niet zelf gokken.
- **Veilig beheer op afstand.** Het beheer-account is met één schakelaar dicht te zetten, of 24 uur open voor onderhoud.
- **Alles in het Nederlands**, met prijzen in ct/kWh met komma en tijden als 04:00–05:00.

Mijn Slim Huis de Kempen wil dat het voor iedereen simpel en eenvoudig is. Het doel is dat iedereen in huis het begrijpt.

Gebruik je deze integratie met veel plezier, laat dan een kleine donatie achter. Dat helpt mij om lekker verder te bouwen.

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/johanhjacobs)

## Inhoud

- [Dashboards](#dashboards)
- [Vooraf nodig](#vooraf-nodig)
- [Installeren](#installeren)
- [Hoe de integratie aan zijn gegevens komt](#hoe-de-integratie-aan-zijn-gegevens-komt)
- [Zonverwachting](#zonverwachting)
- [Dynamische stroomprijzen](#dynamische-stroomprijzen)
- [Goedkoopste en duurste blokken in automations](#goedkoopste-en-duurste-blokken-in-automations)
- [Beheer op afstand en updates](#beheer-op-afstand-en-updates)
- [In ontwikkeling](#in-ontwikkeling): slimme regels, thuisbatterijen regelen en de kiosk
- [Entiteiten](#entiteiten)
- [Problemen oplossen](#problemen-oplossen)
- [Ontwikkelen](#ontwikkelen)

## Dashboards

De integratie zet haar dashboards in de zijbalk. Ze worden bij het openen samengesteld uit de entiteiten van die installatie, zijn alleen-lezen voor de bewoner en worden met elke nieuwe versie vanzelf bijgewerkt. Staat er na een update nog een pagina open, dan ververst die zichzelf; is de bewoner bezig, dan verschijnt er eerst een knop. Een onderdeel verschijnt alleen als de gegevens ervoor er zijn: zonder batterij geen batterijmeter, zonder dynamisch contract geen prijzen.

De uitleg voor bewoners staat in de [handleiding op mijnslimhuis.nl](https://mijnslimhuis.nl/handleiding).

### Start

Wat er nu gebeurt, de afgelopen 24 uur, de stroomprijs en de zon.

| Getallen | Wijzers | Energiestroom 's avonds |
|:---:|:---:|:---:|
| <img src="docs/images/start-getallen.webp" alt="Nu als getallen met balkjes" width="260"> | <img src="docs/images/start-wijzers.webp" alt="Nu als wijzers" width="260"> | <img src="docs/images/start-energiestroom-nacht.webp" alt="Energiestroom bij nacht met maan en sterren" width="260"> |

- **Nu** in drie weergaven (knopje rechtsboven, keuze per apparaat): getallen met een balkje, wijzers zoals in een auto (balkje en wijzer zijn vol bij 5000 W, bij net en batterij bij 2500 W per kant), of de energiestroom als landschap met zonneboog, weer, maanfase en een huisje naar keuze (modern, Hollands baksteen, schuurwoning, kap met aanbouw, bungalow, kasteel, tent, wit huis of bouwsteentjes). Wisselt een kleine stroom steeds van richting, dan toont de energiestroom inkoop en verkoop allebei met een dunne pijl; na een minuut dezelfde kant op of vanaf 150 W staat er weer één gewone pijl. Met *Feestelijk* aan staan er op bijzondere dagen Sinterklaas, een kerstboom, vuurwerk, de paashaas, de vlag op Koningsdag, een pompoen of een ligbedje bij het huis.
- **Geschiedenis**: tik op een vermogen (in de energiestroom ook op de mast, de batterij, de zon, de maan of de zonnepanelen; in het vak Zon op de getallen) voor een venster met 6 uur, 24 uur of 7 dagen.
- **Afgelopen 24 uur** per uur: opgewekt, ingekocht en verkocht, uit dezelfde statistieken als het Energiedashboard. Met *Batterij tonen in Afgelopen 24 uur* aan (Systeem, standaard uit) ook wat de batterij per uur laadde (onder de nullijn) en ontlaadde (erboven).
- **Gas afgelopen 24 uur** per uur, als er een gasmeter in het Energiedashboard staat.
- **Stroomprijs** van nu met prijsniveau en de goedkoopste 3 uur (alleen met dynamische prijzen).
- **Zon**: opgewekt vandaag, nog verwacht en morgen, met per uur gemeten tegenover verwacht.
- **Grootverbruikers**: welke grote apparaten nu aan staan, met hun vermogen en hoe laat ze klaar zijn. Bijvoorbeeld vaatwasser, wasmachine, droger, oven, kookplaat, auto, boiler of warmtepomp. Wat uit staat, zie je niet. Rechtsboven staat wat de rest van het huis verbruikt. Tik op een apparaat voor de geschiedenis: vermogen, temperatuur en een tijdlijn van wat het deed. Toevoegen doet de beheerder op de pagina van de integratie met *Grootverbruiker toevoegen*; alleen een sensor voor het vermogen of de status is nodig. Dit onderdeel schakelt niets.
- **Fases** (standaard uit, beheerveld op Systeem): inkoop en verkoop van nu per fase met het voltage erbij, zoals "L1 (224 Volt)", als de P1-meter dat doorgeeft. Tik erop voor het verloop van alle fases in één grafiek (1, 6 of 24 uur), met een lichte band tot de hoogste en laagste meting zodat korte pieken zichtbaar blijven; tik op L1, L2 of L3 in de legenda om een fase te verbergen. De balk is vol bij 5000 W (zekering 25 A) of 7000 W (35 A, te kiezen op Systeem) en wordt daarboven rood. Bij een DSMR-meter staan de fasesensoren standaard uit, en het voltage bij HomeWizard en DSMR allebei; zet ze eerst aan bij het apparaat.

| Geschiedenis | Afgelopen 24 uur, met thuisbatterij | Zon | Grootverbruikers |
|:---:|:---:|:---:|:---:|
| <img src="docs/images/start-historie.webp" alt="Historievenster" width="200"> | <img src="docs/images/start-24-uur-batterij.webp" alt="Afgelopen 24 uur: overdag laden uit de zon, 's avonds en 's nachts ontladen voor het huis" width="200"> | <img src="docs/images/start-zon.webp" alt="Zon vandaag, gemeten en verwacht per uur" width="200"> | <img src="docs/images/start-grootverbruikers.webp" alt="Grootverbruikers: vaatwasser, auto en warmtepomp staan aan, de wasmachine is klaar" width="200"> |

### Stroomprijzen

Voor wie een dynamisch contract heeft. Bovenaan de prijs van nu, dan de goedkoopste (groen) en duurste (rood) blokken van 1 tot 6 uur op één tijdlijn met het verloop van de inkoopprijs erboven en het rendement ernaast (hoeveel procent goedkoper groen is dan rood), grafieken voor vandaag en morgen met de zon erboven, de cijfers van de dag en de prijsopbouw als watervaltrap. Onder 600 px breed schakelt de kaart naar een eenvoudiger telefoonindeling.

Komt een prijs onder nul, dan staat dat op Start en Stroomprijzen bovenaan, ook al vooraf zodra de prijzen bekend zijn, en is het gemarkeerd onder de grafiek: magenta gestreept als verkopen geld kost, turquoise als stroom gebruiken geld oplevert. Zonder thuisbatterij gaat de melding bovenaan over verkopen alleen over de uren dat de zon op is. Met kleurenblind-vriendelijke kleuren is verkoop zwart-wit gestreept. De melding schakelt zelf niets.

<p align="center">
  <img src="docs/images/stroomprijzen.webp" alt="Dashboard Stroomprijzen op de computer" width="620">
  &nbsp;
  <img src="docs/images/stroomprijzen-telefoon.webp" alt="Dashboard Stroomprijzen op de telefoon" width="250">
</p>

### Kosten

Wat de stroom echt kost, per dag, per maand en per jaar, met elk soort contract.

| Per maand | Per kwartier | Instellen op Systeem |
|:---:|:---:|:---:|
| <img src="docs/images/kosten-maand.webp" alt="Kosten van een maand, met een balk per dag en een lijn voor het totaal" width="260"> | <img src="docs/images/kosten-dag.webp" alt="Kosten van een dag per kwartier" width="260"> | <img src="docs/images/kosten-contract.webp" alt="Blok Kosten op Systeem met energieleverancier, netbeheer en belasting" width="260"> |

Standaard uit; de bewoner of het beheer-account zet *Kosten tonen* aan op Systeem. Dan komt Kosten in de zijbalk en het blok *Kosten* op Systeem, ook als er nog geen slimme meter gekoppeld is. Leverancier en opslagen bij de stroomprijzen verdwijnen dan; de stroomprijs volgt het contract. De kwartieren worden altijd bewaard, dus wie het later aanzet ziet ook de tijd ervoor.

Tik op een dag voor de kwartieren. De kosten komen zodra er een slimme meter (HomeWizard, DSMR of SlimmeLezer) is; een dynamisch contract is niet nodig. De bewoner vult bij *Kosten* op Systeem, onder *Energieleverancier*, per ingangsdatum zijn contract in: vast of variabel (enkel, of normaal en dal, met terugleververgoeding en terugleverkosten) of dynamisch (zie [Dynamische stroomprijzen](#dynamische-stroomprijzen)), met de vaste leveringskosten per maand. Een nieuw tarief is een nieuwe regel, dus eerdere kosten veranderen niet mee.

Netbeheer en belasting gaan verder vanzelf. Onder *Netbeheer* kiest de bewoner alleen zijn netbeheerder (Coteq, Enexis, Liander, RENDO, Stedin of Westland Infra) en vanaf wanneer; een tweede regel is er voor een verhuizing. Standaard staat er Enexis, tot en met 3x25A; een andere aansluiting is te kiezen. Onder *Belasting* staan de belastingkorting en de energiebelasting per kWh, alleen om te zien. De bedragen staan met hun ingangsdatum in `netbeheer.py`; nieuwe komen vanzelf uit `stroomtarieven.json`. Netbeheerkosten die ooit zelf zijn ingevuld, worden bij het bijwerken de netbeheerder waar ze bij horen; een eigen belastingkorting vervalt. Prijzen per kWh van een vast of variabel contract zijn inclusief btw en zonder energiebelasting. Contracten van 0.23.34 en ouder worden bij de eerste start vanzelf omgezet.

Met *Tarieven automatisch bijwerken* (standaard aan) komt er vanzelf een nieuwe regel in een dynamisch contract als de opslagen of de vaste leveringskosten van de leverancier veranderen, zonder update. Netbeheerkosten en belasting gaan altijd vanzelf, ook met het vinkje uit. Zelf ingevulde bedragen en vaste contracten blijven staan. Zet een wijziging in `stroomtarieven.json` altijd neer als nieuwe regel met `geldig_vanaf` (leverancier) of een nieuwe datum (netbeheer, vermindering), en laat de oude staan.

- Normaal en dal komen van de tellers in de meter zelf. Geeft de meter ze niet apart door, dan geldt dal van 23:00 tot 07:00 en in het weekend, en dat staat erbij.
- Een dynamisch contract rekent met de bewaarde beursprijs van elk kwartier (of het uurgemiddelde) en de opslagen van het contract. Staan er geen opslagen in, dan geldt de prijs die bij het kwartier bewaard is.
- De balken zijn inkoop, verkoop, gas en vaste kosten; de lijn is wat een dag of maand samen kostte. Bij de vaste kosten is de vermindering energiebelasting (belastingkorting) er al af.
- Ontbreekt er een contract, een prijs of een meting, dan staat dat bovenaan. Over 2026 vraagt Kosten niet om een contract.
- **Gas** telt mee zodra de bewoner bij *Kosten* op Systeem, onder *Gas*, een gasprijs invult (vast of variabel; dynamisch gas kan nog niet). Dat blok staat er alleen als er een gasmeter in het Energiedashboard staat. Energiebelasting en netbeheerkosten voor gas komen er vanzelf bij; de netbeheerkosten hangen af van het gasverbruik per jaar (minder dan 500 m³, 500 tot 4000 m³ of meer) en gelden voor een meter tot en met G6. Het verbruik komt per uur uit de statistiek van Home Assistant. De leverancier rekent het gas nog om voor temperatuur en kwaliteit, dus zijn rekening kan iets afwijken.
- Niet meegerekend: salderen (tot 2027) en bonussen van de leverancier.

### Systeem

Hulp (logo en mailknop), de instellingen die de bewoner zelf regelt, en hoe het met de computer gaat: P1-meter, tunnel, back-up, temperatuur, schijfruimte en updates. Knoppen met gevolgen vragen eerst om bevestiging.

| Instellingen | Computer |
|:---:|:---:|
| <img src="docs/images/systeem-instellingen.webp" alt="Instellingen op Systeem" width="300"> | <img src="docs/images/systeem-computer.webp" alt="Computerstatus op Systeem" width="300"> |

Bewoners kunnen niet bij *Instellingen* van Home Assistant. Alles wat zij zelf moeten kunnen regelen staat daarom op Systeem, niet alleen in de opties van de integratie. Beheervelden (toegang op afstand, updates) ziet alleen het beheer-account, of iedereen als *Beheervelden ook voor familie tonen* aan staat. Vlakken die de familie niet ziet, hebben voor de beheerder een grijze achtergrond. Een HA-beheerder ziet daarnaast het blok **Zijbalk**, om de zijbalk van een andere gebruiker (bijvoorbeeld familie) te ordenen en onderdelen te verbergen.

Bij *Computer* staan **Backup maken**, **Backup downloaden**, **Herstarten** en **Uitzetten**. Die werken alleen voor een HA-beheerder: andere gebruikers zien ze grijs, met bij een tik "Log in als admin", en Home Assistant weigert het ook als zo'n gebruiker de knop op een andere manier indrukt. Automatiseringen mogen het wel. **Backup downloaden** haalt de laatste backup op als tar-bestand. Home Assistant haalt de versleuteling er tijdens het downloaden af, dus het bestand is zonder sleutel terug te zetten, maar ook door iedereen te lezen: bewaar het op een veilige plek.

## Vooraf nodig

| | Waarvoor | Nodig? |
|---|---|---|
| **Home Assistant OS** (of Supervised), 2026.2 of nieuwer | systeemsensoren, back-up, herstarten, updates, beheer op afstand | aanbevolen; op een Container-installatie werken energie en dashboards wel, de systeemsensoren blijven "niet beschikbaar" |
| De **Marketplace** van Home Assistant | de integratie installeren en bijwerken | ja (of handmatig kopiëren) |
| **P1-meter** via de integratie [HomeWizard](https://www.home-assistant.io/integrations/homewizard/) **of** [DSMR Slimme Meter](https://www.home-assistant.io/integrations/dsmr/) **of** [ESPHome](https://www.home-assistant.io/integrations/esphome/) (SlimmeLezer) | inkoop, verkoop en netvermogen | ja, een van de drie (zie hieronder) |
| **[Energiedashboard](https://www.home-assistant.io/docs/energy/)** met het net | bron van net, zon en batterij | ja; staat er nog niets, dan koppelt de integratie eenmalig de P1-meter |
| Zonnepanelen en thuisbatterij **in het Energiedashboard** | zon en batterij op Start | alleen als je die hebt; zet bij zonnepanelen ook het vermogen (W) erbij |
| **[Nord Pool](https://www.home-assistant.io/integrations/nordpool/)** (ingebouwd), gebied NL, valuta EUR | beursprijs voor de dynamische stroomprijzen | ja, altijd; de integratie zet Nord Pool er zelf bij, ook zonder dynamische prijzen |
| **[Solcast](https://github.com/BJReplay/ha-solcast-solar)** of **[Forecast.Solar](https://www.home-assistant.io/integrations/forecast_solar/)** | zonverwachting (Start, blokkenkaart, prijsgrafieken) | optioneel; zie [Zonverwachting](#zonverwachting) |
| Een weerdienst met uurverwachting | weer in de energiestroom | nee; ontbreekt die, dan zet de integratie zelf Met.no erbij |
| Een gebruiker `admin` (of de naam uit de opties) | beheer op afstand aan en uit | alleen voor beheer op afstand |

**De P1-meter** werkt met een van deze drie ingebouwde integraties; de integratie herkent zelf welke er is:

- [HomeWizard Energy](https://my.home-assistant.io/redirect/config_flow_start/?domain=homewizard) voor de HomeWizard P1-meter (HWE-P1) via wifi.
- [DSMR Slimme Meter](https://my.home-assistant.io/redirect/config_flow_start/?domain=dsmr) voor een P1-kabel (USB) direct aan de Home Assistant-computer. Bij twee tarieven telt de integratie tarief 1 en 2 vanzelf op.
- [ESPHome](https://my.home-assistant.io/redirect/config_flow_start/?domain=esphome) voor de [SlimmeLezer](https://www.zuidwijk.com) van Zuidwijk (alle modellen) via wifi. Home Assistant vindt de lezer meestal zelf. Een andere naam voor het apparaat of de sensoren in Home Assistant mag; laat de namen in de lezer zelf zoals ze zijn.

**Nord Pool** hoef je niet zelf toe te voegen. Staat hij er al, dan blijven je instellingen zoals ze zijn. Lukt het toevoegen niet (bijvoorbeeld zonder internet), dan volgt elke tien minuten een nieuwe poging en komt er een reparatiemelding. Zelf toevoegen kan ook: [Nord Pool](https://my.home-assistant.io/redirect/config_flow_start/?domain=nordpool), met gebied NL en valuta EUR.

De links openen het toevoegen van die integratie in je eigen Home Assistant.

## Installeren

### Via de Marketplace

[![Openen in de Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=johanhjacobs&repository=mijnslimhuis-ha&category=integration) [![Integratie toevoegen](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=mijnslimhuis)

Met de knoppen: eerst **Openen** (in de Marketplace installeren en Home Assistant herstarten), daarna **Integratie toevoegen**. Of met de hand:

1. Open *Instellingen > Marketplace*, drie puntjes, **Aangepaste repository**.
2. Vul `https://github.com/johanhjacobs/mijnslimhuis-ha` in, type **Integratie**, en installeer *Mijn Slim Huis*.
3. Herstart Home Assistant.
4. Voeg de integratie toe onder *Instellingen > Apparaten & services > Integratie toevoegen > Mijn Slim Huis*.

Handmatig kan ook: kopieer `custom_components/mijnslimhuis/` naar `/config/custom_components/` en herstart.

### Na het installeren

- Controleer onder *Apparaten > Mijn Slim Huis > Diagnostische gegevens downloaden* welke P1-bron, zonnepanelen en batterijen gevonden zijn.
- Stel zonnepanelen en batterijen in het Energiedashboard in, als dat nog niet is gebeurd. Een wijziging wordt binnen tien minuten opgepikt.

### Opties

De opties van de integratie zijn bedoeld voor beheer. Alles wat de bewoner nodig heeft staat ook op Systeem.

| Optie | Standaard | Betekenis |
|---|---|---|
| Huisverbruik tonen | aan | sensor *Huisverbruik* en de tegel op Start |
| Gebruikersnaam beheer-account | `admin` | het account dat met *Beheer op afstand* op slot gaat |
| Tunnel van buitenaf controleren | uit | controleert de Cloudflare-tunnel ook van buiten (kan door Cloudflare-regels geblokkeerd worden) |
| Dynamische stroomprijzen tonen | uit | aangevinkt volgt een tweede stap met de grafiek op Start; leverancier en opslagen vult de bewoner in op Systeem |

## Hoe de integratie aan zijn gegevens komt

Alles hangt onder één apparaat **Mijn Slim Huis**.

**Het Energiedashboard is leidend.** Zonnepanelen (opwek en vermogen) en batterijen komen precies uit wat daar staat. Meerdere omvormers of batterijen worden opgeteld. Staat er bij een zonnepaneel geen vermogen (W), dan is er geen zonvermogen: de integratie zoekt er niets bij. Alleen als er helemaal geen zonnepanelen in het Energiedashboard staan, gelden de labels `zon_opwek` / `zon_vermogen`.

| Onderdeel | Bron |
|---|---|
| Verbruik, Export, Netvermogen | P1-meter, vanzelf herkend: HomeWizard HWE-P1, DSMR (USB) of SlimmeLezer (ESPHome) |
| Zonne-opwek, Zonvermogen, Zonverbruik nu, Zonne-opwek vandaag | zonnepanelen in het Energiedashboard. *Zonne-opwek* is een doorlopende teller die in het donker niet oploopt. Een vermogenssensor die opwek negatief meldt (kWh-meter in de omvormergroep) wordt herkend en omgedraaid. |
| Batterij vermogen, Batterij laadniveau | batterijen in het Energiedashboard. Laadniveau is gewogen naar capaciteit als die bekend is; zonder laadniveau in Energie valt hij terug op de %-sensor van hetzelfde apparaat. |
| Huisverbruik | inkoop − verkoop + zon + batterij |
| Zon verwacht rest vandaag / morgen | Solcast als dat is ingesteld, anders alle Forecast.Solar-vlakken opgeteld, nooit allebei |
| Weer in de energiestroom | de eerste `weather`-entiteit met uurverwachting. Heeft het huis die niet (Buienradar geeft alleen dagen), dan zet de integratie eenmalig Met.no erbij. |

**Het Energiedashboard bewaken.** Elke tien minuten kijkt de integratie of de netbronnen in het Energiedashboard nog naar bestaande sensoren wijzen. Dode verwijzingen worden aan de eigen netsensoren gekoppeld. Een dode zonnesensor wordt niet vanzelf vervangen: dan komt er een reparatiemelding. Een sensor die alleen wacht op zijn apparaat (omvormer in het donker uit, meter even offline) geldt niet als dood. Advies: kies bij Zonnepanelen de totaalteller van de omvormer, niet de *Zonne-opwek* van deze integratie (die verwijst dan naar zichzelf).

## Zonverwachting

De integratie maakt zelf geen voorspelling. Ze leest die van **Solcast** of **Forecast.Solar**, wat er in Home Assistant is ingesteld, en zoekt de sensoren vanzelf op. Je hoeft niets te koppelen.

- **Eén bron, nooit twee.** Is Solcast ingesteld, dan geldt alleen Solcast. Anders worden alle Forecast.Solar-vlakken opgeteld (bijvoorbeeld een oost- en een westdak). Beide tegelijk zou de zon dubbel tellen.
- **Totalen**: *Zon verwacht rest vandaag* en *Zon verwacht morgen* (kWh) komen uit de dagsensoren van die bron (Solcast: `forecast_remaining_today` en `total_kwh_forecast_tomorrow`; Forecast.Solar: `energy_production_today_remaining` en `energy_production_tomorrow`, alle vlakken opgeteld).
- **Per uur**: de integratie zet de verwachting om naar opwek per heel uur (Wh). Solcast geeft vermogen per half uur (attribuut `detailedForecast`), Forecast.Solar Wh per periode; beide worden naar hele uren omgerekend. Dat staat in het attribuut `per_uur` van *Zon verwacht boven drempel*, voor vandaag en morgen.
- **Zon-drempel** (standaard 1000 W, in te stellen op Systeem): een uur telt als zonnig als de verwachte opwek in dat uur boven drempel × 1 uur ligt. Aaneengesloten zonnige uren staan in het attribuut `periodes`, en *Zon verwacht boven drempel* staat aan zolang het nu zo'n uur is. Handig om bijvoorbeeld de boiler of de auto op zonnestroom te laten draaien.

Waar je het ziet:

| Plek | Wat |
|---|---|
| Start, blok Zon | vandaag opgewekt, nog verwacht en morgen; per uur gemeten (gevuld) tegenover verwacht (gestippeld), met een stippellijn op wat er voor voorbije uren werd verwacht |
| Stroomprijzen, prijsgrafieken | zon per uur in een strook boven de prijzen: voorbije uren gemeten, daarna verwacht; grijs tot de zon-drempel, geel erboven |
| Stroomprijzen, blokkenkaart | rij *Zon* met een gele balk over de zonnige uren |

Gemeten opwek komt altijd uit de statistieken van de zonnepanelen in het Energiedashboard, de verwachting alleen uit Solcast of Forecast.Solar. Zonder een van die twee blijft de verwachting weg en tonen de kaarten alleen wat gemeten is.

## Dynamische stroomprijzen

Staan de dynamische prijzen aan, dan rekent de integratie per uur of kwartier de prijs uit die de bewoner echt betaalt en krijgt.

```
inkoop  = beursprijs × (1 + btw) + inkoopopslag + energiebelasting
verkoop = beursprijs [× (1 + btw) als de leverancier btw betaalt] + terugleveropslag
```

- De **beursprijs** komt van de Nord Pool-integratie (zonder btw). Vandaag wordt één keer opgehaald, morgen vanaf 12:00 elk half uur tot hij er is.
- **Opslagen, energiebelasting en btw** komen uit [`stroomtarieven.json`](https://mijnslimhuis.nl/stroomtarieven.json) op mijnslimhuis.nl, per leverancier, altijd inclusief btw. Het bestand wordt elk kwartaal opnieuw verzameld en is als tabel te lezen op [mijnslimhuis.nl/stroomtarieven](https://mijnslimhuis.nl/stroomtarieven).
- Geen salderen (stopt op 1 januari 2027) en geen vaste kosten.
- Prijzen worden overal in ct/kWh getoond; de sensoren zelf zijn in EUR/kWh, zoals het Energiedashboard van Home Assistant vraagt.

**Twee vinkjes op Systeem bepalen wat de bewoner invult:**

| Dynamische stroomprijzen tonen | Kosten tonen | Wat er te zien en in te vullen is |
|---|---|---|
| uit | uit | niets |
| aan | uit | de stroomprijs van nu en straks. Leverancier of *Eigen opslag*, inkoop- en verkoopopslag, btw, btw over verkoop en prijs per uur of kwartier, zonder datum |
| aan of uit | aan | alles staat in het blok *Kosten*, met ingangsdatum. De stroomprijs en de kosten rekenen daarmee |

De twee delen staan los van elkaar en bewaren elk hun eigen bedragen. Zolang er bij Kosten nog geen dynamisch contract is ingevuld, rekent de stroomprijs verder met wat er bij de stroomprijzen stond.

- **Alleen stroomprijzen:** een leverancier kiezen vult alles in met de waarden van de website. Zelf aangepaste waarden blijven staan en worden per leverancier onthouden; de andere volgen nieuwe tarieven vanzelf. De knop **Tarieven invullen** haalt de nieuwste tarieven op en zet alles terug naar de website.
- **Kosten:** de leverancier uit de lijst kiezen vult de opslagen, btw over verkoop, prijs per uur of kwartier en vaste leveringskosten in; aanpassen kan altijd. Bij een overstap wisselt de stroomprijs vanzelf op de ingangsdatum. Een nieuw tarief wordt een nieuwe regel in het contract.

Daarnaast kiest de bewoner wat de strook op Start toont, hoe de blokken gekozen worden, de zon-drempel en kleurenblind-vriendelijke kleuren.

<details>
<summary><b>Formaat van stroomtarieven.json</b></summary>

Het echte bestand staat in de site-repo (`public/stroomtarieven.json`). [`docs/stroomtarieven.json`](docs/stroomtarieven.json) is een kopie waarmee de tests het formaat controleren; [`docs/stroomtarieven-voorbeeld.json`](docs/stroomtarieven-voorbeeld.json) toont alle velden.

De integratie haalt het bestand één keer per dag op en bewaart de laatste versie in `.storage`, dus het werkt ook offline. Lukt het nooit, dan gelden de waarden uit `const.py`.

- Alle bedragen in EUR per kWh, **inclusief btw**.
- `peildatum`: de dag waarop de tarieven zijn verzameld. Staat in de naam van de beheerknop *Dynamische prijzen ophalen bij mijnslimhuis.nl*, die het bestand meteen opnieuw ophaalt.
- `energiebelasting`: per jaar; ontbreekt het jaar, dan geldt het laatst bekende.
- `standaard`: wat een klant krijgt die zelf invult en niets verandert (ook het btw-percentage).
- `leveranciers`: `id` (vast, kleine letters), `naam`, `inkoopopslag`, `terugleveropslag`, `btw_teruglevering`, `resolutie` (`uur` of `kwartier`, standaard `uur`), optioneel `geldig_vanaf` en `bron`. Een leverancier mag vaker voorkomen met een ander `geldig_vanaf`: de nieuwste die al is ingegaan geldt, zodat een wijziging per 1 januari vooraf klaar kan staan. Onvolledige regels worden overgeslagen.
- Extra velden (`opmerking`, `toelichting`, `werkwijze` met `referenties`) gebruikt alleen de leesbare pagina.
- Verdwijnt een leverancier uit het bestand, dan valt een klant die hem gekozen had terug op zijn eigen ingevulde waarden.

</details>

## Goedkoopste en duurste blokken in automations

<img src="docs/images/prijzen-blokken.webp" alt="Blokkenkaart met goedkoopste en duurste blokken" width="340" align="right">

Voor 1, 2, 3, 4 en 6 uur kiest de integratie het **goedkoopste** (groen) en **duurste** (rood) aaneengesloten blok. Daar kun je de vaatwasser, de boiler of de thuisbatterij aan hangen.

Elke dag om 13:00, als de prijzen van morgen er zijn, wordt gekozen. **Een gekozen blok verandert nooit meer**, ook niet na een herstart of update. Heeft Home Assistant een dag stilgestaan, dan wordt de keuze ingehaald met de prijzen van toen.

De bewoner kiest op Systeem hoe dat gaat (*Blokken kiezen*):

| Keuze | Wat het doet |
|---|---|
| **De golf volgen** (standaard) | groen in een dal van de prijs, rood op een piek |
| **Elke 24 uur, met 6 uur speling** | het volgende blok begint 18 tot 30 uur na het vorige, op het beste moment daarbinnen |
| **Vast, per kalenderdag** | elke dag een groen en een rood blok |

**Er begint altijd binnen 30 uur een nieuw groen en een nieuw rood blok.** Zou er bij *De golf volgen* of *Vast, per kalenderdag* een langer gat vallen, dan komt er een blok bij op het beste moment daarbinnen. Bij blokken van 6 uur past dat een enkele keer niet; dan wordt het hooguit ruim 34 uur.

Elke keuze houdt zijn eigen vaste blokken bij. Wisselen toont dus de blokken die daar al vastlagen, en terugwisselen weer precies dezelfde als eerst.

Bij *De golf volgen* geldt verder:

- Een dal of piek telt als de prijs daarna minstens 2 ct draait. Een hikje korter dan 3 uur telt niet.
- Per dag wordt het beste dal groen en de beste piek rood. Een tweede piek op dezelfde dag telt ook mee als die minstens 10 ct boven het gemiddelde van die dag ligt; voor een tweede dal geldt hetzelfde, maar dan eronder.
- Ligt het beste blok tegen het einde van de bekende prijzen, dan ligt het nog niet vast: na middernacht kan het nog beter worden. De kaart toont het als **verwacht** (stippelrand).

De regels staan in [`blokken.py`](custom_components/mijnslimhuis/blokken.py) en geven dezelfde blokken als de [simulatie op mijnslimhuis.nl](https://mijnslimhuis.nl/blokken-simulatie). De tests rekenen dat na op 15 maanden echte prijzen.

Per duur `N` bestaan:

| Entiteit | Inhoud |
|---|---|
| `sensor.mijn_slim_huis_goedkoopste_N_uur` | begin van het lopende of eerstvolgende blok (timestamp), attributen `eind`, `uren`, `gemiddelde_prijs`; `blokken` heeft alle komende blokken, ook wat verwacht wordt |
| `sensor.mijn_slim_huis_duurste_N_uur` | idem voor het duurste blok |
| `binary_sensor.mijn_slim_huis_nu_in_goedkoopste_N_uur` | aan zolang een goedkoopste blok loopt |
| `binary_sensor.mijn_slim_huis_nu_in_duurste_N_uur` | aan zolang een duurste blok loopt |

<br clear="right">

```yaml
automation:
  - alias: Vaatwasser in de goedkoopste 3 uur
    triggers:
      - trigger: state
        entity_id: binary_sensor.mijn_slim_huis_nu_in_goedkoopste_3_uur
        to: "on"
    actions:
      - action: switch.turn_on
        target:
          entity_id: switch.vaatwasser
```

De entiteit-id's hierboven zijn die van een Nederlandstalige installatie; zoek ze bij twijfel op onder het apparaat Mijn Slim Huis.

## Beheer op afstand en updates

### Beheer op afstand

- De schakelaar **Beheer op afstand toestaan** zet het beheer-account op "alleen lokaal inloggen", zonder token. De knoppen **24 uur toegang geven** en **Tijdelijke toegang nu stoppen** openen het tijdelijk; die 24 uur lopen ook door over een herstart heen.
- Standaard, en na een verloren stand, staat de toegang **aan**, zodat beheer zichzelf nooit per ongeluk buitensluit.
- Wordt het account niet gevonden, dan is de schakelaar niet beschikbaar en komt er een reparatiemelding. Verwijder je de integratie, dan wordt het account weer ontgrendeld.

### Updates

- **Nu bijwerken** installeert alle updates die veilig kunnen: eerst add-ons en integraties een voor een, dan Core (altijd met back-up vooraf), anders het besturingssysteem. Na integratie-updates herstart Home Assistant vanzelf.
- **'s Nachts automatisch bijwerken** (standaard uit) doet dezelfde ronde om 03:30, en om 04:30 een herstart van de computer als de Supervisor daarom vraagt.
- Niet automatisch: ESPHome-firmware, de Supervisor (gaat vanzelf) en een verse Core x.y.0 (wacht op x.y.1).
- Na een herstart gaat een lopende ronde na 3 minuten verder. Na 5 rondes achter elkaar stopt hij met een melding, als vangnet tegen een herstartlus. Herstarten en uitzetten worden geweigerd zolang er bijgewerkt wordt.

De integratie praat met de Supervisor via `aiohasupervisor`, de client die Home Assistant zelf levert.

### Zijbalk

Voor een gebruiker die nog geen zijbalk heeft ingesteld, zet de integratie eenmalig **Start, Energie, Stroomprijzen, Kosten, Systeem** bovenaan en verbergt ze Mediabrowser en Takenlijst (voor niet-beheerders ook Logboek en Geschiedenis). Wat een gebruiker zelf instelt blijft ongemoeid. Komen Stroomprijzen of Kosten er later bij, dan komen ze boven Systeem, tenzij de gebruiker ze zelf al een plek gaf. Een beheerder past de zijbalk van een ander aan in het blok Zijbalk op Systeem.

## In ontwikkeling

Deze onderdelen zitten in de integratie maar staan **standaard uit**. Aanzetten kan op Systeem, maar doe dat alleen in overleg met Mijn Slim Huis. Ze kunnen nog veranderen.

### Slimme regels

Laat apparaten vanzelf draaien als stroom goedkoop is. Geen AI, maar vaste regels die je kunt navertellen: aan in een groen blok, uit in een rood blok, en aan als er genoeg eigen zon over is.

| Apparaat | Wat de regel doet |
|---|---|
| Boiler | uit in een rood blok |
| Auto | laden in een groen blok, naar keuze klaar op een vaste tijd |
| Vaatwasser (Home Connect) | start in een groen blok, nadat iemand hem heeft klaargezet |
| Verwarming of warm water (elektrisch) | iets warmer in een groen blok, iets zuiniger in een rood blok |
| Zonnepanelen | niet verkopen als dat geld kost |
| Thuisbatterij | laden uit het net als inkoop onder nul is |
| Seintje op de telefoon | bericht dat het een goed moment is voor de was |
| Ander apparaat | aan of uit volgens de blokken |

- Koppelen doet de beheerder op de pagina van de integratie met *Slim apparaat toevoegen*. Er zijn dynamische stroomprijzen voor nodig.
- Een nieuw apparaat begint op **Meekijken**: het dashboard Slimme regels laat zien wat er zou gebeuren, maar er wordt nog niets geschakeld.
- Maakt één warmtepomp het warme water en de verwarming (herkend bij Luxtronik), dan gaat het warme water voor. Wat de verwarming daardoor in een groen blok mist, haalt hij daarna in, zolang stroom ongeveer even goedkoop blijft en het huis nog warmte vraagt.
- Bij uitzetten of verwijderen gaat alles terug naar hoe het stond.
- Koppel nooit een koelkast, vriezer, medisch apparaat, cv-pomp of netwerkapparatuur.

### Thuisbatterijen regelen

De batterij levert aan het huis en niet aan het net: er wordt **niet gehandeld** in stroom. Laden uit het net gebeurt alleen als die stroom later een duurder uur vervangt, en het verschil groter is dan het verlies en de slijtage.

- **Advies**: hoeveel kWh laden uit het net, wanneer bewaren en wanneer het huis voorzien. Laden uit het net laat ruimte voor zon die boven de *Zon-drempel* van Systeem uitkomt. Zon die over is, gaat altijd in de batterij tot hij vol is. Het advies kijkt alleen mee en stuurt niets aan. Nodig: slimme regels, dynamische prijzen en een batterij in het Energiedashboard.
- **Zelf regelen** (na *Thuisbatterij toevoegen*, apart aan te zetten): nul op de meter, het laadplan volgen, en twee batterijen samen laten werken. Korte pieken slaat hij over. Is stroom duurder dan gemiddeld, dan volgt hij wat langer duurt; daarbij kan er even een beetje naar het net gaan, met een grens eraan. Bij een korte onderbreking, zoals een wolk, blijft hij op een laag pitje klaarstaan. Levert een batterij minder dan gevraagd, dan springt de andere bij.
- **Grens op de inkoop**: bij laden uit het net blijft de inkoop onder een grens die je zelf instelt (standaard 5000 W). Meldt de meter elke fase en is na *Snelheid meten* bekend op welke fase elke batterij zit, dan geldt de grens per fase (5000 W bij 25 A, 7000 W bij 35 A).
- **Overnemen en teruggeven**: *Regelen overnemen* op Slimme regels zet automatiseringen uit die dezelfde batterijen aansturen; *Teruggeven* zet ze weer aan.

| Batterij | Hoe | Stand |
|---|---|---|
| Zendure SolarFlow | lokale API | in gebruik bij de eerste test |
| Marstek Venus E versie 1 of 2 | kastje van Mijn Slim Huis op de RS485-poort; regelt weer zelf als Home Assistant of de wifi wegvalt | gebouwd, nog niet op een echte batterij getest |

### Kiosk (tablet aan de muur)

<p align="center">
  <img src="docs/images/kiosk.webp" alt="Kioskdashboard: stroom is nu duur, met wanneer het goedkoper wordt, het verbruik van nu, de slimme regels en het prijsverloop" width="700">
</p>

De kiosk is in ontwikkeling en staat standaard uit: een beheerder zet hem aan op **Systeem**, alleen in overleg met Mijn Slim Huis. Daarna komt de pagina **Kiosk** in de zijbalk.

Een tablet aan de muur krijgt een eigen gebruiker `kiosk` met een simpel wachtwoord. Die gebruiker kan alleen vanaf het thuisnetwerk inloggen en kan niets bedienen, behalve ingrijpen bij een slimme regel. Een beheerder maakt hem aan op de pagina **Kiosk** in de zijbalk (alleen voor beheerders) en stelt daar alles in, met een voorbeeld ernaast. Log op de tablet in op het lokale adres dat op die pagina staat, niet op het adres voor buitenshuis.

Het kioskdashboard vult precies het scherm. Wat erop staat kies je zelf:

| Vlak | Wat het laat zien |
|---|---|
| Stroomprijs in één kleur | goedkoop (groen), duur (rood) of gewoon (grijs), tot wanneer, en wat er daarna komt; volgt de groene en rode blokken, of de prijs zelf met vijf kleuren van goedkoop tot duur |
| Nu | huis, inkoop of verkoop, zon en batterij, als getallen, wijzers of energiestroom |
| Slimme regels | per apparaat wat het doet en wanneer het aangaat, bijvoorbeeld de vaatwasser; wat nu bezig is staat bovenaan, daarna op tijd. Bij meer dan 6 apparaten staan de eerste 5 er, en de rest na een tik |
| Prijsverloop | de prijs per kwartier, vanaf het begin van dit uur; een driehoekje wijst aan waar het nu is, met een genummerd rondje op elk moment dat er iets begint; hetzelfde nummer staat bij het apparaat |
| Grootverbruikers | wat nu aan of klaar is, met vermogen; past niet alles naast elkaar, dan de grootste |
| Zon, eigen sensoren | opwek en verwachting, en hooguit 6 sensoren naar keuze |

| Andere keuze | Wat het doet |
|---|---|
| Cijfers | schuif van 60 tot 300%; cijfers groeien tot ze hun vlak vullen |
| Getallen verversen | meteen, of elke 5 (standaard), 10 of 30 seconden; alle getallen veranderen dan tegelijk en tonen het gemiddelde van die seconden |
| Schermen | kioskdashboard, Start en Stroomprijzen, bij meer dan één om de beurt |
| Scherm echt uit | de tablet gaat zelf in slaap (automatisch slot met Begeleide toegang) en gaat aan met een melding; nodig: de Home Assistant-app op de tablet, met Niet storen, Slaap en Deel tussen apparaten uit (Instellingen, Focus) |
| Tik op een getal, de zon of de prijs | geschiedenis van dat vermogen, zon van vandaag of morgen per uur, of alle stroomprijzen; met een grote knop Terug, en na een minuut vanzelf terug |
| Tik op het weer | de komende 24 uur per uur, met erboven of het droog blijft |
| Tik op een apparaat | wat het gaat doen, en zelf ingrijpen: vaatwasser klaarzetten (*Zet klaar*, zie hieronder), nu starten, later of deze keer niet; warm water en verwarming nu extra of zuinig; andere apparaten nu aan of uit. Alles loopt vanzelf af. De beheerder kan dit uitzetten |
| Berichten | berichten van slimme regels, zoals "Vaatwasser is begonnen", in een strook onderaan (op de plek van het prijsverloop) en met geluid (dat speelt de pagina, of anders een melding); ze wekken het scherm, ook 's nachts, en blijven zo lang staan als je kiest. Laat een iPad pas geluid toe na een tik, dan vraagt de kiosk daarom; op de pagina Kiosk staat hoe het altijd mag |
| Bericht als iets aangaat | in dezelfde strook, als een slimme regel een apparaat aanzet |
| Scherm aan of uit | de sensor `Kiosk scherm` bewaart wanneer het scherm van de tablet aan was; op de pagina Kiosk een tijdlijn van 24 uur, met waardoor het aanging |
| Kleuren, klok, weer, eigen tekst | licht, donker of vanzelf, en wat er bovenaan staat |

Warm water met een Luxtronik-warmtepomp (Alpha Innotec en andere) wordt in één keer afgemaakt. Begint de warmtepomp zelf, omdat het water onder de gewone temperatuur kwam, dan gaat hij door naar de temperatuur van groen als het volgende groene blok binnen 12 uur begint, stroom nu hooguit 3 ct duurder is dan in dat blok, en stroom het komende uur niet hoog, duur of rood is. Dat scheelt een start. Wordt het toch hoog, duur of rood, dan stopt het.

Een vaatwasser via Home Connect zet je op één van twee manieren klaar, te kiezen bij het koppelen of met *Opnieuw instellen*:

| Klaarzetten | Hoe het werkt |
|---|---|
| Op de vaatwasser (standaard) | elke keer op Remote Start drukken; in de Home Connect-app staat Remote Start op handmatig |
| Met de knop *Zet klaar* | Remote Start staat altijd aan. Tik op *Zet klaar* op de kiosk of op Slimme regels, of zet de schakelaar `Klaargezet` aan met een eigen knop of automatisering. Eén druk is één keer starten; *Toch niet* draait het terug |

Wijzigingen werken meteen op het scherm. Na 2 minuten niet aanraken gaat de tablet terug naar het eerste scherm, en elke nacht om 4 uur laadt hij de pagina opnieuw. Tik linksboven 5 keer snel, of houd 3 seconden vast, om de kioskmodus even uit te zetten.

Wanneer het scherm aan moet zijn, verschilt per huis. Dat regel je met een eigen automatisering:

| Voor automatiseringen | Wat het doet |
|---|---|
| actie `mijnslimhuis.kiosk_wekken` | zet het scherm aan; herhaal hem elke halve minuut, en de kiosk houdt het scherm zelf aan; stop je ermee, dan gaat het vanzelf uit na het automatisch slot |
| actie `mijnslimhuis.kiosk_bericht` | zet een `titel` en `tekst` in de strook onderaan het scherm, naar keuze met `geluid` en `wekken` |
| gebeurtenis `mijnslimhuis_bericht` | een slimme regel heeft iets te melden, met `soort`, `apparaat`, `titel` en `tekst` |

## Entiteiten

<details>
<summary><b>Alle entiteiten van het apparaat Mijn Slim Huis</b></summary>

**Energie**

| Entiteit | Soort | Opmerking |
|---|---|---|
| Verbruik, Export | sensor, kWh | van de P1-meter |
| Netvermogen | sensor, W | positief = inkoop |
| Zonne-opwek, Zonne-opwek vandaag | sensor, kWh | uit het Energiedashboard |
| Zonvermogen, Zonverbruik nu | sensor, W | |
| Huisverbruik | sensor, W | uit te zetten in de opties of op Systeem |
| Batterij vermogen, Batterij laadniveau | sensor, W en % | alleen met een batterij in Energie; positief = ontladen |
| Zon verwacht rest vandaag, Zon verwacht morgen | sensor, kWh | Solcast of Forecast.Solar |

**Stroomprijzen** (alleen als ze aan staan)

| Entiteit | Soort | Opmerking |
|---|---|---|
| Stroomprijs inkoop, Stroomprijs verkoop | sensor, EUR/kWh | attributen `beursprijs`, `opslag`, `energiebelasting`, `btw`, `leverancier`, laagste/hoogste/gemiddelde en goedkoopste/duurste uur van vandaag en morgen, `vandaag`, `morgen` en `all_in_prices`; de lijsten komen niet in de database |
| Goedkoopste / Duurste N uur, Nu in goedkoopste / duurste N uur | sensor, binary_sensor | zie [blokken](#goedkoopste-en-duurste-blokken-in-automations) |
| Prijzen morgen bekend | binary_sensor | |
| Zon verwacht boven drempel | binary_sensor | attributen `periodes` en `per_uur`; bestaat ook zonder dynamische prijzen |
| Grafiek op Start, Groene en rode blokken kiezen | select | |
| Leverancier stroomprijs, Prijs per uur of kwartier | select | alleen als Kosten uit staat |
| Inkoopopslag, Terugleveropslag, Btw stroomprijs | number | in ct/kWh incl. btw; alleen als Kosten uit staat |
| Zon-drempel | number | standaard 1000 W |
| Btw over teruglevering | switch | alleen als Kosten uit staat |
| Kleurenblind-vriendelijke kleuren | switch | |
| Tarieven van Mijn Slim Huis invullen | button | alleen als Kosten uit staat |
| Blokschema opnieuw plannen, Dynamische prijzen ophalen bij mijnslimhuis.nl | button | de laatste alleen op de apparaatpagina |

**Kwartieren** (bij iedereen met een slimme meter)

| Wat | Opmerking |
|---|---|
| sensor `Kwartieren bewaard tot` | attributen `vanaf`, `kwartieren`, `geschat` en `zonder_prijs` |
| actie `mijnslimhuis.kwartieren` | geeft de bewaarde kwartieren en de totalen van een periode (`van`, `tot`), hooguit 32 dagen tegelijk; ook via de REST API met `?return_response` |

Home Assistant bewaart details ongeveer tien dagen en daarna alleen uurtotalen. Daarom bewaart de integratie per kwartier blijvend de kWh inkoop, verkoop, zon en batterij, met de beursprijs. Staan de dynamische stroomprijzen aan, dan ook je eigen inkoop- en verkoopprijs van dat moment. De eerste keer wordt aangevuld wat Home Assistant nog heeft. Stond Home Assistant of de slimme meter uit, dan wordt het verbruik gelijk verdeeld over de gemiste kwartieren, met `geschat` erbij. De eigen prijs is per kWh: vaste kosten en de vermindering energiebelasting zitten er niet in. De gegevens blijven in Home Assistant, in `.storage/mijnslimhuis.kwartieren.db`, gaan mee in de backup en blijven staan als je de integratie verwijdert.

**Systeem en beheer**

| Entiteit | Soort |
|---|---|
| CPU-temperatuur, Schijfruimte vrij, Draait sinds, Laatste backup | sensor |
| Updates beschikbaar (attributen `lijst`, `advies`, `te_installeren`) | sensor |
| P1-meter online, Herstart nodig, Cloudflare-tunnel | binary_sensor |
| Backup maken, Herstarten, Uitzetten, Nu bijwerken | button |
| Beheer op afstand toestaan, Beheervelden ook voor familie tonen, 's Nachts automatisch bijwerken | switch |
| Slimme regels gebruiken (in ontwikkeling, standaard uit, alleen in overleg met Mijn Slim Huis) | switch |
| Kosten tonen (standaard uit) | switch |
| Kiosk gebruiken (in ontwikkeling, standaard uit, alleen in overleg met Mijn Slim Huis) | switch |
| Advies voor de thuisbatterij (met slimme regels, dynamische prijzen en een batterij in Energie; kijkt alleen mee) | sensor, number |
| Thuisbatterijen regelen (in ontwikkeling, standaard uit; zie [Thuisbatterijen regelen](#thuisbatterijen-regelen)) | sensor |
| 24 uur toegang geven, Tijdelijke toegang nu stoppen; Tijdelijke toegang tot | button; sensor |
| Dynamische stroomprijzen tonen, Huisverbruik tonen, Feestelijk, Batterij tonen in Afgelopen 24 uur, Fases op Start tonen | switch |
| Huis in energiestroom, Zekering per fase | select |

</details>

## Problemen oplossen

| Wat je ziet | Oorzaak en oplossing |
|---|---|
| Prijssensoren niet beschikbaar, melding "Nord Pool-integratie ontbreekt" | Het vanzelf toevoegen lukte nog niet; controleer het internet, elke tien minuten volgt een nieuwe poging. Staat Nord Pool uitgeschakeld, zet hem dan aan. Anders zelf toevoegen met gebied NL en valuta EUR. |
| Melding "Zonnepanelen in Energie wijzen naar een sensor die niet meer bestaat" | Kies in het Energiedashboard bij Zonnepanelen de opwek-sensor van de omvormer. |
| Zon telt dubbel of te weinig | Kijk wat er in het Energiedashboard bij Zonnepanelen staat: de integratie gebruikt precies dat. |
| Melding "Beheer-account niet gevonden" | Controleer de gebruikersnaam in de opties. |
| Twee keer "Start" en "Systeem" in de zijbalk | Er staan nog eigen dashboards met dezelfde naam; verwijder die. |
| De Marketplace ziet een nieuwe versie niet | Meestal is de GitHub-API-limiet van de Marketplace op (*Systeeminformatie > GitHub API Calls Remaining*). Even wachten. |
| Dashboards ontbreken na een HA-update | De registratie gebruikt interne onderdelen van Lovelace. De rest blijft werken; in het log staat een waarschuwing. |

Bij twijfel: *Apparaten > Mijn Slim Huis > Diagnostische gegevens downloaden*.

## Ontwikkelen

```
custom_components/mijnslimhuis/
├── __init__.py, hub.py          opstarten, het apparaat, bronnen zoeken
├── p1.py, battery.py, calc.py   P1, batterij, rekenwerk (zon, huisverbruik)
├── energy_link.py               Energiedashboard lezen en herstellen
├── kwartieren.py, kosten.py     kWh en prijs per kwartier bewaren, kosten berekenen
├── contracten.py, netbeheer.py  stroomcontract, netbeheerkosten en belasting per datum
├── verbruikers.py, verbruiker_flow.py   grootverbruikers
├── prices.py, tarieven.py, blokken.py   Nord Pool, stroomtarieven.json, groene en rode blokken
├── regels.py, regelaar.py, koppelen.py, vaatwasser.py, ingrijpen.py   slimme regels
├── laadplan.py, laadadvies.py   advies voor de thuisbatterij
├── nulregeling.py, accusturing.py, zendure.py, marstek.py   thuisbatterijen regelen
├── kiosk.py, kiosk_wekken.py    kiosk
├── access.py, updates.py, updater.py, system.py   beheer, updates, Supervisor
├── dashboards.py, sidebar.py, weer.py             dashboards, zijbalk, Met.no
├── sensor.py, binary_sensor.py, switch.py, select.py, number.py, button.py
└── frontend/                    eigen kaarten (Lit): Start, Stroomprijzen, Kosten, Systeem, Slimme regels, Kiosk
```

De kaarten worden door de integratie zelf geserveerd op `/mijnslimhuis_static/` en als module in de frontend geladen. Lit staat gebundeld in `frontend/lit.js`; hoe je die opnieuw maakt staat bovenin het bestand.

### Tests

```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r requirements_test.txt
.venv/bin/python -m pytest
```

De tests laden de integratie in een echte Home Assistant, met een echt gebruikersaccount, het echte entiteitenregister en tijdsprongen. Ze raken geen echte Supervisor, Cloudflare of P1-meter. De testomgeving draait in het Engels: zoek entiteiten op via het register, niet op hun Nederlandse id. In GitHub Actions draaien hassfest, de Marketplace-controle en de tests bij elke push.

### Releases

- **Beta**: zet `version` in `manifest.json` op bijvoorbeeld `0.23.32-beta.1` en push naar `main`. Kwam dezelfde code op zijn tak al groen door Validate, dan maakt de release-workflow meteen een pre-release; anders start hij eerst een echte Home Assistant als proef. De Marketplace toont die alleen met *Pre-release* aan, dus bewoners zien hem niet. Gebruik niet de korte vorm `0.23.32b1`: Home Assistant ziet `b2` niet als nieuwer dan `b1`, en de officiële versie niet als nieuwer dan de beta, dus dan verschijnt er geen update. Van de beta's na de laatste officiële versie blijven alleen de nieuwste 5 releases staan; de workflow ruimt de rest op (tags blijven), want de Marketplace leest maar 30 releases.
- **Officiële release**: een versie zonder `-beta`, via een pull request. Zodra Validate op `main` groen is, zet de workflow de tag `v<versie>` en maakt hij de release. Bij elke installatie verschijnt dan een update; na het bijwerken is een herstart nodig.

## License and Trademarks
This code is available for viewing and personal, non-commercial home use, and you may modify it for your own home. Selling it, distributing it or a modified version (even free of charge or under another name), and use of the website **Mijn Slim Huis** (`mijnslimhuis.nl`), the business name **Mijn Slim Huis de Kempen**, or the associated logo are not permitted without written permission. See [`LICENSE`](LICENSE) and [`TRADEMARKS.md`](TRADEMARKS.md) for the full terms.

## Licentie en Merkrecht
Deze code is beschikbaar voor inzage en persoonlijk, niet-commercieel thuisgebruik, en je mag hem aanpassen voor je eigen huis. Verkopen, de code of een aangepaste versie verspreiden (ook gratis of onder een andere naam) en gebruik van de website **Mijn Slim Huis** (`mijnslimhuis.nl`), de bedrijfsnaam **Mijn Slim Huis de Kempen** of het bijbehorende logo zijn niet toegestaan zonder schriftelijke toestemming. Zie [`LICENSE`](LICENSE) en [`TRADEMARKS.md`](TRADEMARKS.md) voor de volledige voorwaarden.

<p align="center"><sub>Gemaakt door <a href="https://mijnslimhuis.nl">Mijn Slim Huis de Kempen</a>, regio Veldhoven/Eindhoven.</sub></p>
