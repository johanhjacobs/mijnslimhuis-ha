# Mijn Slim Huis (Home Assistant-integratie)

Vervangt de golden machine: één integratie in plaats van `packages/mijnslimhuis.yaml`,
`msh_systeem.py`, `beheer_toegang.py`, helpers en automations.

**Versie 0.1.0 (stap 1 van 4)**: config flow, energiesensoren, systeemstatus.

## Wat zit erin

| Entiteit | Bron |
|---|---|
| Verbruik, Export (kWh), Netvermogen (W) | P1-meter, automatisch herkend (HomeWizard of DSMR) |
| Zonne-opwek (kWh), Zonvermogen (W), Zonverbruik nu (W) | omvormers: gekozen in de config flow, of labels `zon_opwek` / `zon_vermogen` |
| CPU-temperatuur, Schijfruimte vrij, Draait sinds, Laatste backup | Supervisor / systeem |
| P1-meter online, Herstart nodig, Cloudflare-tunnel | idem |

Alles hangt onder één apparaat "Mijn Slim Huis". Zonder Supervisor (Container-installatie) blijven de
systeemsensoren "niet beschikbaar"; de energiesensoren werken gewoon.

## Installeren op de golden machine (test)

1. Kopieer `custom_components/mijnslimhuis/` naar `/config/custom_components/` (Terminal & SSH).
2. Herstart Home Assistant.
3. Instellingen > Apparaten & services > Integratie toevoegen > **Mijn Slim Huis**.
4. Kies eventueel de omvormer-sensoren (leeg = labels).
5. Controleer: Instellingen > Apparaten > Mijn Slim Huis > **Diagnostische gegevens downloaden**.
   Daar staat welke P1-bronnen en zon-sensoren gevonden zijn.

## Eerst verifiëren (ik kon dit niet tegen een echte HA draaien)

- [ ] De `translation_key`s in `p1.py` (HomeWizard: `total_energy_import_kwh`, `total_energy_export_kwh`,
      `active_power_w`; DSMR: `electricity_used_tariff_1/2`, `electricity_delivered_tariff_1/2`,
      `current_electricity_usage`, `current_electricity_delivery`). Klopt het niet, dan valt de
      integratie terug op de oude Nederlandse entiteitnamen uit de golden machine. De diagnostics-download laat zien wat er is gekozen.
- [ ] `OptionsFlowWithReload` en `async_schedule_reload` bestaan in de gebruikte HA-versie.
- [ ] Waarden naast de oude template-sensoren leggen (Verbruik, Export, Zonne-opwek) voordat je het pakket weghaalt.

## Plan

1. **0.1** Skelet, energiesensoren, systeemstatus (dit).
2. **0.2** Knoppen (backup, herstarten, uitzetten) en beheertoegang als schakelaar met tijdelijke toegang, zonder token.
3. **0.3** Updates (sensor + automatisch 's nachts) en Zon verwacht.
4. **0.4** Energiedashboard automatisch instellen, Repairs-meldingen (taal, tijdzone, EUR, locatie, MFA), dashboards, versie in huisweb.

## Git

```bash
cd mijnslimhuis-ha
git init -b main && git add . && git commit -m "Mijn Slim Huis integratie 0.1.0"
git remote add origin git@github.com:johanhjacobs/mijnslimhuis-ha.git   # privé repo eerst aanmaken
git push -u origin main
```

## Uitrollen bij klanten (Marketplace)

1. Wijzig de code, zet `version` in `manifest.json` omhoog, commit en push.
2. `git tag v0.1.1 && git push --tags` maakt via GitHub Actions een volledige release.
3. Bij elke klant verschijnt een update-entiteit voor deze integratie (alleen stabiele releases).
   Na het bijwerken is een herstart van Home Assistant nodig.

Eenmalig per installatie (of in de golden machine): Instellingen > Marketplace > Aangepaste repository toevoegen >
`https://github.com/johanhjacobs/mijnslimhuis-ha`, type Integratie.
LET OP: voor een eigen repository is een GitHub-koppeling nodig. Gebruik daarvoor NIET je persoonlijke account,
maar een apart account zonder eigen repositories (zie het gesprek).

## Licentie

MIT, zie `LICENSE`.
