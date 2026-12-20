# Mijn Slim Huis (Home Assistant-integratie)

Vervangt de golden machine: één integratie in plaats van losse helpers, timer, counter en automations.

**Versie 0.12.0.** Getest in een echte Home Assistant (zie "Tests"), nog niet bij een klant.

## Wat zit erin

Alles hangt onder één apparaat "Mijn Slim Huis".

| Entiteit | Bron |
|---|---|
| Verbruik, Export (kWh), Netvermogen (W) | P1-meter, automatisch herkend (HomeWizard HWE-P1 of DSMR) |
| Zonne-opwek (kWh), Zonvermogen (W), Zonverbruik nu (W), Zonne-opwek vandaag | zonnepanelen in het Energiedashboard (opwek en vermogen, precies wat daar staat), alleen zonder zonnepanelen daar via de labels `zon_opwek` / `zon_vermogen` ; een vermogenssensor die opwek als negatief meldt (kWh-meter in de omvormergroep) wordt vanzelf herkend en omgedraaid |
| Zon verwacht rest vandaag / morgen | Solcast (totaalsensoren) als die is ingesteld, anders alle Forecast.Solar-vlakken opgeteld; nooit allebei |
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

Zonnepanelen en batterijen stel je in het Energiedashboard van Home Assistant in; de integratie leest ze daar en heeft er geen eigen instelling voor. Meerdere omvormers kan: ze worden opgeteld. De integratie gebruikt precies wat daar staat en zoekt er niets bij: staat er bij Zonnepanelen geen vermogen (W), dan is er geen zonvermogen. De labels en oude opties gelden alleen als er in het Energiedashboard geen zonnepanelen staan. Een zonnepaneel of batterij erbij of eraf wordt binnen tien minuten opgepikt. Staat er in het Energiedashboard nog helemaal niets, dan koppelt de integratie eenmalig alleen het net (afname, teruglevering en netvermogen van de P1). Wat al is ingesteld of later wordt aangepast, blijft ongemoeid. De ingebouwde zonne-opwekgrafiek op Start gebruikt de zonnepanelen uit het Energiedashboard.

Installaties van vóór versie 0.9 die hun omvormers in de opties hadden gekozen, blijven werken zolang er in het Energiedashboard geen zonnepanelen staan.

## Batterij

Er is niets in te stellen: de integratie leest alle batterijen uit het Energiedashboard en telt ze op. Op Start toont de tegel **Batterij** het vermogen in W (laden roze en naar rechts, ontladen blauwgroen en naar links) met het laadniveau klein achter de naam (van alle batterijen samen, gewogen naar capaciteit). Daarvoor bestaan de sensoren *Batterij vermogen* (som, positief = ontladen, zoals in Home Assistant) en *Batterij laadniveau*.

Het vermogen komt uit het vermogensveld van de batterij in het Energiedashboard. Het laadniveau en de capaciteit zoekt de integratie in dezelfde batterijbron, op soort en niet op veldnaam: een sensor met eenheid % is het laadniveau, een getal is de handmatig ingevulde capaciteit in kWh en een niet-cumulatieve sensor in Wh, kWh of MWh is de capaciteitssensor. Met de capaciteit van alle batterijen telt een grote batterij zwaarder mee; ontbreekt de capaciteit bij een van de batterijen, dan is het het gewone gemiddelde. Stel je in het Energiedashboard geen vermogen of laadniveau in, dan ontbreekt die sensor en die meter. Een batterij erbij of eraf wordt binnen tien minuten opgepikt.

## Stroomprijzen

Staan de eigen **dynamische stroomprijzen** aan (zie hieronder), dan toont Start een blok **Stroomprijs**: inkoop en verkoop nu, het prijsniveau, een strook met de prijs per uur van vandaag (zelfde kleuren als Stroomprijzen; met Grafiek op Start = verkoop de verkoopprijs), het goedkoopste blok van 3 uur en een link naar Stroomprijzen. Is de prijs negatief, dan staat er bovenaan een melding tot wanneer. EnerPrice wordt niet meer gebruikt.

De sensoren worden herkend aan hun attributen, niet aan hun naam: `all_in_prices` voor de all-in prijs en een entiteit die eindigt op `current_all_in_price` voor de huidige prijs. Is er geen all-in sensor, dan toont de grafiek de marktprijs (attribuut `prices`, EUR/kWh). Ontbreekt EnerPrice of de kaart, dan blijft de grafiek weg.

### Dynamische stroomprijzen (Nord Pool)

Op het dashboard **Systeem** zet de klant zelf **Huisverbruik tonen** (`msh_switch_show_house_power`) en de dynamische prijzen aan of uit. Op Start staat huisverbruik op een eigen regel, daaronder naar/van net naast zonopwek, en daaronder de twee batterijwijzers als er een batterij is ingesteld. De klant zet de dynamische prijzen zelf aan of uit op het dashboard **Systeem** (blok Stroomprijzen, schakelaar `msh_switch_dynamic_price`; de integratie herlaadt dan). Staan ze aan, dan kiest hij daar ook de leverancier (`select` `msh_select_price_supplier`, of "Eigen opslag") en de grafiek op Start (`msh_select_price_start_chart`). Ook kiest hij daar **Prijs per uur of kwartier** (`msh_select_price_resolution`): per uur (gemiddelde van de vier kwartierprijzen) of per kwartier. Een nieuwe leverancier kiezen of de tarieven invullen zet dit zoals de leverancier afrekent (veld `resolutie` in stroomtarieven.json, standaard `uur`); de oude keuze "zoals de leverancier afrekent" wordt bij de start omgezet naar uur of kwartier. Sensoren, grafieken en tabellen volgen die keuze. De opslagen en btw zijn daar altijd invulbaar (`number` `msh_number_price_markup`, `msh_number_price_markup_sell` in ct/kWh incl. btw, `msh_number_price_vat`, `switch` `msh_switch_price_vat_sell`). Een leverancier kiezen vult ze met de waarden uit stroomtarieven.json; daarna kan de klant ze aanpassen. Verandert het bestand (kwartaalupdate of nieuw `geldig_vanaf`), dan volgen de waarden die de klant niet zelf heeft aangepast vanzelf (optie `price_auto` onthoudt wat van de website kwam). De knop **Dynamische prijzen ophalen bij mijnslimhuis.nl** staat alleen op de apparaatpagina (categorie configuratie, voor beheer) en zet alle opslagen terug naar de website-waarden. Voor de klant staat op Systeem de knop **Tarieven van Mijn Slim Huis invullen** (`msh_button_tariffs_fill`, met bevestiging): die zet alles opnieuw volgens de al opgehaalde website-waarden van de gekozen leverancier (inkoop- en terugleveropslag, btw over teruglevering, btw-percentage uit `standaard`, en uur/kwartier zoals de leverancier afrekent), ook als de klant ze had aangepast. De beheerknop doet na het ophalen hetzelfde; daarna kan hij ze weer wijzigen. Op Systeem staan Updates en Computer als laatste sectie. Ingevulde waarden gaan altijd voor en worden per leverancier bewaard (optie `price_saved`): terugschakelen naar een eerder gekozen leverancier zet diens ingevulde opslagen terug; een nieuwe leverancier krijgt de waarden van de website; ontbreekt er een, dan geldt die van de leverancier of de standaard. De klant kan niet bij Instellingen; alles uit de opties staat dus ook op Systeem. Wijzigingen werken direct, zonder herladen.

In de opties staat ook **Dynamische stroomprijzen tonen** (standaard uit). Aangevinkt volgt een tweede stap:

| Veld | Betekenis |
|---|---|
| Grafiek op Start | inkoop, verkoop of beide (standaard beide: inkoop als gekleurde staven, verkoop als paarse lijn) |
| Leverancier | uit de lijst van mijnslimhuis.nl, of **Zelf invullen** |
| Inkoopopslag | wat de leverancier per kWh op de beursprijs zet, incl. btw en zonder energiebelasting (alleen bij Zelf invullen) |
| Terugleveropslag | wat je per teruggeleverde kWh bovenop de beursprijs krijgt, incl. btw; negatief bij kosten (alleen bij Zelf invullen) |
| Btw over de beursprijs bij teruglevering | of de leverancier btw over de teruggeleverde beursprijs betaalt (alleen bij Zelf invullen) |
| Btw | over de beursprijs, standaard 21% |

- **Beursprijs**: van de ingebouwde integratie **Nord Pool** (gebied NL, valuta EUR), via de actie `nordpool.get_prices_for_date`. Die integratie moet zijn ingesteld; anders komt er een reparatiemelding en zijn de prijssensoren niet beschikbaar. Vandaag wordt één keer gevraagd, morgen vanaf 12:00 elk half uur tot hij er is.
- **Inkoop** = beursprijs × (1 + btw) + inkoopopslag + energiebelasting. **Verkoop** = beursprijs (× (1 + btw) als de leverancier btw betaalt) + terugleveropslag. De beursprijs is zonder btw; opslagen en energiebelasting zijn **inclusief btw**, zoals leveranciers ze noemen. Zonder salderen (dat stopt op 1 januari 2027) en zonder vaste kosten.
- Sensoren **Stroomprijs inkoop** en **Stroomprijs verkoop** (EUR/kWh, per kwartier) met attributen `beursprijs`, `opslag`, `energiebelasting` (inkoop), `btw`, `leverancier`, `laagste/hoogste/gemiddelde_vandaag`, `goedkoopste_uur_vandaag/morgen`, `duurste_uur_vandaag/morgen`, `morgen_bekend`, `vandaag` en `morgen` (`start`, `eind`, `prijs`) en `all_in_prices` (`time`, `price`, zelfde vorm als EnerPrice). De lijsten komen niet in de database.
- **Dashboard Stroomprijzen** (`/slimhuis-stroomprijzen`, alleen als de optie aan staat): één eigen kaart `custom:msh-stroomprijzen-card` (Lit, in `custom_components/mijnslimhuis/frontend/`, door de integratie zelf geserveerd op `/mijnslimhuis_static/` en als module in de frontend geladen; geen HACS-kaart, geen ApexCharts of card-mod nodig). De kaart tekent alles zelf in SVG: bovenaan **Nu** (inkoop, verkoop, prijsniveau, gemiddelde vandaag en morgen, goedkoopste 3 uur), dan de **blokken** op één doorlopende tijdlijn (van het vroegste lopende blok tot de laatst bekende prijs; een blok kan over middernacht lopen, bijv. "vr 23:00 – za 05:00"; aantikken kiest alleen dat blok (een ander gekozen blok gaat uit) en kleurt het groen of rood en de rest grijs, ook in de grafieken; goedkoopste en duurste van dezelfde duur samen: op de pc tik op de duur, op de telefoon dubbeltik op de duur; nog eens tikken of op de lege balk tikken zet het uit), grafieken **Vandaag** en **Morgen** (balken per tijdblok in vijf niveaus (goedkoop, laag, gemiddeld, hoog, duur) ten opzichte van het gemiddelde van alle bekende prijzen (vandaag en morgen samen, ook op Start), inkoop als blauwe en verkoop als paarse lijn met een witte rand, zon als staande balken in een strook erboven; tik of wijs een balk aan voor inkoop en verkoop, na loslaten verdwijnt de popup na 2 seconden), de **cijfers** (laagste, gemiddeld, hoogste, goedkoopste en duurste uur) en de **prijsopbouw** als watervaltrap (Inkoop en Verkoop bovenaan, uitklappen met het pijltje; negatieve delen gearceerd, met een nullijn). Smaller dan 600 px schakelt de kaart naar een eenvoudiger telefoonindeling (één grafiek met Vandaag/Morgen, blokken per duur, prijsopbouw ingeklapt). Lit staat gebundeld in `frontend/lit.js` (hoe je die opnieuw maakt staat bovenin het bestand). Een link naar https://mijnslimhuis.nl/stroomtarieven staat onderaan.
- **Kleurenblind-vriendelijke kleuren** (schakelaar `msh_switch_colourblind`, beheer, op Systeem onder Stroomprijzen, standaard uit): prijsbalken en blokken in Okabe-Ito-achtige kleuren (donkerblauw #0072B2, lichtblauw #56B4E9, geel-oranje #E69F00, rood-oranje #D55E00) in plaats van groen tot rood, en de Nu-lijn roze-paars (#CC79A7) in plaats van blauw. Inkoop blauw en verkoop paars blijven. Werkt bij het openen van het dashboard.
- **Zon op de blokkenkaart**: onderste rij "Zon" (onder 6 uur), een gele balk zolang de verwachte zonnestroom (Solcast als die is ingesteld, attribuut `detailedForecast`; anders Forecast.Solar, alle vlakken opgeteld; nooit allebei) boven de **Zon-drempel** ligt (`number` `msh_number_solar_threshold`, standaard 1000 W, op Systeem onder Stroomprijzen). Binaire sensor `msh_solar_above` (aan als het nu zo is; attribuut `periodes`). Alleen als Solcast of Forecast.Solar is ingesteld. De tijdas van de blokkenkaart loopt tot de laatst bekende prijs.
- **Zon in de prijsgrafieken** Vandaag en Morgen: de verwachte opwek per uur als staande balken in een dunne strook boven de prijzen (het zonnigste uur van vandaag en morgen vult de strook), grijs tot de Zon-drempel en geel erboven; erboven de regel "Zon ≈ x kWh · boven drempel W ≈ y kWh" (vandaag: opwek tot nu plus resterend). Attribuut `per_uur` van `msh_solar_above`: [uur, Wh] van vandaag en morgen; `periodes` (hele uren boven de drempel) geven de gele balk op de rij Zon van de blokken. Prijzen morgen bekend gaat om middernacht uit.
- **Goedkoopste en duurste uren** (kaart op Stroomprijzen, sensoren voor automatiseringen): per blokduur van 1, 2, 3, 4 en 6 uur één goedkoopste (groen) en één duurste (rood) aaneengesloten blok op de inkoopprijs. Sensoren `msh_block_goedkoop_{N}h` / `msh_block_duur_{N}h` (timestamp = begin, attributen `eind`, `uren`, `gemiddelde_prijs`) en binaire sensoren `msh_block_..._{N}h_active` ("Nu in goedkoopste N uur"). Plannen gebeurt als er nieuwe prijzen zijn (rond 13:00 de prijzen van morgen): een blok dat nog niet begonnen is wordt opnieuw gekozen, een lopend blok blijft staan. Gekozen wordt uit alle bekende prijzen (ook na 13:00 morgen), maar een blok dat tegen het einde van de bekende prijzen aan loopt wordt niet gepland: dan kan het echte blok nog doorlopen in prijzen die nog niet bekend zijn. Dan nog geen blok, tot de nieuwe prijzen er zijn. Tussen twee planningen ligt alles vast; is een blok klaar, dan wordt een nieuw blok gekozen. Eerst groen, rood buiten groen (bij gelijke prijs kiest groen buiten rood). Nieuwe blokken alleen als er minstens 12 uur aan prijzen vooruit bekend is (`BLOCK_MIN_AHEAD`). Gekozen blokken worden bewaard (`.storage/mijnslimhuis_blocks`) en blijven staan na een herstart of update, ook uit een ouder opslagformaat. Knop `msh_button_blocks_reset` (beheer, op Systeem en als reload-icoontje bij de blokken op Stroomprijzen, met "Zeker? Ja / Nee") vergeet alles en plant opnieuw. Achter elk blok staat de tijd en het verschil van de gemiddelde inkoopprijs van het blok met het gemiddelde over de hele tijdlijn ("−17%", "+11%"), en "nu" als het blok loopt.
- Na middernacht blijven de prijzen van gisteren bewaard (de laatste 6 uur staan in `all_in_prices`), zodat de grafieken ook dan terugkijken. Zolang morgen er niet is, staat op Stroomprijzen een melding in plaats van de grafiek Morgen (binaire sensor `msh_prices_tomorrow_known`). De x-as toont de dag van de week ("Ma 03:00").
- Start, Systeem en Stroomprijzen zijn eigen kaarten (frontend/, met Lit); apexcharts-card, energy-custom-graph en card-mod zijn niet meer nodig.
- Uitgezet verdwijnen de sensoren en het dashboard weer.

#### stroomtarieven.json op mijnslimhuis.nl

De opslagen, de energiebelasting en de standaard-btw komen uit `https://mijnslimhuis.nl/stroomtarieven.json` (in de site: `public/stroomtarieven.json`). De integratie haalt dat één keer per dag op en bewaart de laatste versie in `.storage`, dus het werkt ook offline. Lukt het nooit, dan gelden de waarden in `const.py`. Alleen opslag- en btw-getallen komen hiervandaan; de beursprijs altijd van Nord Pool. Voorbeeld met alle velden: [`docs/stroomtarieven-voorbeeld.json`](docs/stroomtarieven-voorbeeld.json).

- Alle bedragen in EUR per kWh, **inclusief btw** (alleen de beursprijs van Nord Pool is zonder btw; het btw-percentage vult de klant in).
- `peildatum`: de dag waarop de tarieven zijn verzameld. Die staat in de naam van de knop **Dynamische prijzen ophalen bij mijnslimhuis.nl, peildatum dd-mm-jjjj** (apparaatpagina, voor beheer). De knop haalt het bestand meteen opnieuw op, zonder te wachten op de dagelijkse ronde.
- `energiebelasting`: per jaar; ontbreekt het jaar, dan geldt het laatst bekende.
- `standaard`: wat een klant krijgt die zelf invult en niets verandert.
- `leveranciers`: `id` (vast, kleine letters), `naam`, `inkoopopslag`, `terugleveropslag`, `btw_teruglevering`, optioneel `geldig_vanaf` en `bron`. Een leverancier mag vaker voorkomen met een ander `geldig_vanaf`: dan geldt de nieuwste die al is ingegaan, zodat een wijziging per 1 januari vooraf klaar kan staan. Onvolledige regels worden overgeslagen. Extra velden zoals `opmerking`, `toelichting` en `werkwijze` worden door de integratie genegeerd en staan alleen op de leesbare pagina. `werkwijze` legt vast hoe de tarieven zijn verzameld (met AI, uit openbare bronnen), met een tekst in het Nederlands en Engels en de `referenties` (naam, url). De peildatum is de dag van verzamelen; elk kwartaal verzamelt Claude ze opnieuw.
- Het echte bestand staat in de site-repo (`public/stroomtarieven.json`) en is leesbaar als tabel op https://mijnslimhuis.nl/stroomtarieven. Het wordt elk kwartaal opnieuw verzameld; de peildatum is de dag van verzamelen. [`docs/stroomtarieven.json`](docs/stroomtarieven.json) is een kopie waarmee de tests controleren dat het formaat klopt.
- Haal je een leverancier weg, dan valt een klant die hem gekozen had terug op zijn eigen ingevulde waarden.

## Huisverbruik

De sensor **Huisverbruik** (W) is in de opties aan of uit te zetten (standaard aan). Uitgezet verdwijnen de sensor en de tegel. Hij toont wat het huis nu in totaal gebruikt: inkoop min verkoop, plus wat de zonnepanelen op dat moment opwekken. Zonder zonnepanelen is het de inkoop.

## Supervisor

De integratie praat met de Supervisor via de client die Home Assistant zelf levert (`aiohasupervisor`, via de socket). Er wordt nergens meer `SUPERVISOR_TOKEN` gebruikt: dat netwerkgebruik stopt in Home Assistant 2027.6.0 en geeft nu al de melding "Verouderd gebruik van het Supervisor API-token". De sensor Cloudflare-tunnel toont of de Cloudflared-add-on draait; de verbinding zelf controleren kan optioneel van buitenaf (zie opties), maar kan door Cloudflare-regels geblokkeerd worden.

## Zijbalk

Voor een gebruiker die nog geen zijbalk heeft ingesteld, zet de integratie eenmalig de volgorde **Start, Energie, Systeem**. Beheerders verbergen Mediabrowser en Takenlijst; andere gebruikers ook Logboek en Geschiedenis (zoals in de golden machine). Een volgorde die een gebruiker zelf heeft ingesteld of later aanpast, blijft ongemoeid. Nieuwe gebruikers krijgen hem ook.

## Dashboards

De integratie voegt twee dashboards toe in de zijbalk, elk één eigen kaart: **Start** (`/slimhuis-start`, `custom:msh-start-card`: Nu-strook met huis, inkoop of verkoop nu, zon en batterij; de afgelopen 24 uur per uur uit de statistieken (zon, inkoop, verkoop); stroomprijs; zon vandaag, nog verwacht en morgen) en **Systeem** (`/slimhuis-systeem`, `custom:msh-systeem-card`: logo en hulp, toegang op afstand, instellingen, computerstatus en updates). Rechtsboven in de Nu-strook van Start zit een klein knopje dat rondgaat langs drie weergaven: getallen met een balkje (vierkantje), wijzers (rondje) en energiestroom (streepjes). De wijzers draaien met hoogstens 3500 W/s en een versnelling van 4000 W/s² naar de nieuwe waarde; het balkje staat er meteen. De energiestroom is een landschap: lucht en gras (overdag blauw, 's nachts donker met sterren en de maan in de fase van vandaag, volgens `sun.sun`), de zonneboog met op- en ondergang en de zon op nu, het net links, het huis met zonnepanelen in het midden en de batterij rechts, met dichte lijnen die dikker worden met het vermogen en een pijl naar waar de stroom heen gaat. Woorden staan er alleen bij de lijnen: inkoop, verkoop, laden, ontladen; met dynamische prijzen staat onder inkoop of verkoop de prijs van nu in ct. Linksboven het weer nu en de komende uren, rechtsboven de temperatuur met hoogste en laagste van vandaag (`weather:` in de kaartconfig, anders de eerste `weather.`-entiteit met uurverwachting, anders de eerste; zonder uurverwachting de komende dagen). Heeft het huis geen weerdienst met uurverwachting (Buienradar geeft alleen dagen), dan zet de integratie na het opstarten eenmalig Met.no erbij voor de thuislocatie; wordt die verwijderd, dan komt hij niet terug (optie `weather_added`). Zonder batterij valt die weg. Lijnen en pijlen hebben een dunne witte rand; elke pijlpunt stopt net buiten het huisje, afhankelijk van hoe breed of hoog het is. Het huisje kiest de klant op Systeem (`select` `msh_select_house_style`: modern plat dak, Hollands baksteen, schuurwoning, kap met aanbouw, bungalow, kasteel of tent; standaard schuurwoning). De integratie zet ook HA's eigen zonkleur (`--energy-solar-color`) op het Mijn Slim Huis-geel #e3b341, zodat het energiedashboard dezelfde kleuren gebruikt. De keuze geldt per apparaat (iedereen logt in als familie). Aan/uit is daar een vierkantje met vinkje, getallen hebben − en + (ook te typen), en knoppen met gevolgen vragen eerst in de kaart om bevestiging. Beheervelden ziet alleen het beheer-account, of iedereen als *Beheervelden ook voor familie tonen* aan staat. Teksten zeggen overal inkoop en verkoop.
Ze worden bij het openen samengesteld uit de entiteiten van die installatie (via het entiteitenregister) en zijn alleen-lezen voor de klant. Een nieuwe versie van de integratie werkt ze dus bij elke klant vanzelf bij.
De velden voor beheer op afstand en updates zijn alleen zichtbaar voor het beheer-account (instelling `admin_user`), of voor iedereen als de schakelaar "Beheervelden ook voor familie tonen" aan staat.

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
