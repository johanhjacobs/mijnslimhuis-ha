<!-- Alles sinds de vorige officiële versie (0.23.37), voor de klant geschreven. Deze tekst wordt de release notes, van een
beta en van de officiële versie. Per wijziging meteen een regel erbij. Na een officiële versie: leegmaken en opnieuw beginnen. -->

## Nieuw in deze versie
- **Vinkjes blijven goed staan.** Zette je op Systeem of bij Slimme regels een vinkje aan, dan kon het heel even leeg lijken terwijl het dashboard opnieuw laadde. Nu blijft het vinkje staan.
- **Geen vals alarm meer over je zonnepanelen.** Werd Home Assistant in het donker opnieuw gestart, dan kon er een melding komen dat de sensor van je zonnepanelen niet meer bestaat, terwijl de omvormer gewoon uit stond. Die melding komt nu alleen nog als de sensor echt weg is.
- **Grootverbruikers: zie wat de rest van het huis verbruikt.** Op Start staat rechtsboven niet meer het totaal van de grote apparaten, maar wat je huis daarnaast nog verbruikt.
- **Hoofdletters overal gelijk.** Elke regel en elke waarde begint nu met een hoofdletter, zoals "Klaar om 11:00" bij de vaatwasser.
- **Voltage per fase.** Staat het grafiekje Fases aan, dan zie je achter L1, L2 en L3 ook het voltage van dat moment, zoals "L1 (224 Volt)". De spanningssensoren van de slimme meter moeten daarvoor aan staan; Systeem meldt het als dat nog niet zo is.
- **Duidelijkere licentie.** Je mag de code aanpassen voor je eigen huis. Verspreiden mag alleen met toestemming van Mijn Slim Huis de Kempen. Voor jou als bewoner verandert er niets.
- **De SlimmeLezer van Zuidwijk werkt nu ook.** Staat je SlimmeLezer in Home Assistant, dan herkent Mijn Slim Huis hem vanzelf als slimme meter: inkoop, verkoop, dal en normaal, en het vermogen en voltage per fase.
- **Vaatwasser, wasmachine en droger staan minder lang op "Klaar".** Dat is nu hooguit 1 uur in plaats van 4. Meldt het apparaat zelf dat de deur opengaat, zoals bij Home Connect, dan verdwijnt "Klaar" meteen.
- **Geschiedenis van de thuisbatterij.** Tik bij Slimme regels op de Thuisbatterij en je ziet van 6 uur, 24 uur of 7 dagen wanneer hij laadde en ontlaadde, het laadniveau en wat het plan toen was. Eronder staat hoeveel kWh erin en eruit ging.
- **Thuisbatterij: zie waarom hij niet uit het net laadt.** Levert goedkoop laden te weinig op, dan staat dat nu bij Slimme regels, met het bedrag erbij. De batterij laadt pas uit het net als dat minstens 10 ct scheelt.
- **Warmtepomp: zie of de boiler op temperatuur is.** Tik op de warmtepomp voor een grafiek met de werkelijke temperatuur van het warme water en de doeltemperatuur. De beheerder kiest de doeltemperatuur bij *Grootverbruiker wijzigen*.
- **Wat kost een wasbeurt?** Tik op de vaatwasser, wasmachine of droger en je ziet het gemiddelde verbruik per beurt, met de kosten tegen de inkoopprijs van dat moment. We gebruiken de kWh-teller van de slimme stekker als die er is, en anders het gemeten vermogen. "Klaar" stopt ook in de geschiedenis na een uur of als de deur opengaat.
- **Ingestelde en huidige temperatuur samen.** Bij de oven, boiler en verwarming staan ze nu in één grafiek. Een thermostaat geeft beide vanzelf door, anders kiest de beheerder de ingestelde temperatuur bij *Grootverbruiker wijzigen*.
- **Duidelijker bij de auto en de warmtepomp.** Bij de auto staat in de geschiedenis "Geladen" in plaats van "Verbruik". De warmtepomp toont op Start de temperatuur van het warme water niet meer terwijl hij het huis verwarmt.
- **Rustiger beeld rond nul op de meter.** Koop of verkoop je bijna niets, dan staan er in de energiestroom twee dunne pijlen: één voor inkoop en één voor verkoop, elk met het wattage. De pijl klapt dus niet meer steeds om. Vanaf 150 W zie je weer één gewone pijl.
- **Prijs en laadniveau in de wijzers.** Kies je op Start voor de wijzers, dan staan de stroomprijs en het laadniveau van de batterij nu in de wijzerplaat en niet meer ernaast. Koop of verkoop je minder dan 100 W, dan laten we de prijs weg.
