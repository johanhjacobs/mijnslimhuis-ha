// Mijn Slim Huis: rustige getallen op de kiosk (Johan 27-12). Een getal toont het gemiddelde van de afgelopen seconden,
// en alle getallen verspringen tegelijk: op hele veelvouden van de periode op de klok, dus ook gelijk tussen kaarten.
import { num } from "./msh-common.js";

const telt = (s) => /^total/.test(s.attributes.state_class || "");     // een teller (kWh): de laatste stand, geen gemiddelde

export class Rustig {
  constructor(kaart) { this.kaart = kaart; this.s = new Map(); this.sec = 0; }

  /** Bij elke nieuwe hass, vóór het tekenen. sec = 0: niets doen, getallen meteen tonen. */
  voed(hass, sec) {
    this.hass = hass;
    if (sec !== this.sec) { this.stop(); this.sec = sec; }
    if (!sec) return;
    const nu = Date.now();
    for (const [id, x] of this.s) this._neem(x, hass?.states[id], nu);
    if (!this.klok) this._plan();
  }

  /** Het getal om te tonen. Vraagt een kaart er voor het eerst om, dan volgen we het vanaf nu. */
  num(id) {
    const st = id ? this.hass?.states[id] : undefined, v = st ? num(st.state) : null;
    if (!this.sec || v === null) return v;                   // niet beschikbaar: meteen laten zien
    let x = this.s.get(id);
    if (!x) this.s.set(id, x = { v, toon: v, som: 0, duur: 0, sinds: Date.now(), teller: telt(st) });
    return x.toon ?? v;
  }

  stop() { clearTimeout(this.klok); this.klok = null; this.s.clear(); }

  /** Tijd die de vorige waarde stond meetellen, dan de nieuwe onthouden. */
  _neem(x, st, nu) {
    if (x.v !== null) { x.som += x.v * (nu - x.sinds); x.duur += nu - x.sinds; }
    x.sinds = nu;
    x.v = st ? num(st.state) : null;
    if (x.v === null) Object.assign(x, { toon: null, som: 0, duur: 0 });
  }

  _plan() {
    const p = this.sec * 1000, wacht = p - Date.now() % p + 5, sinds = Date.now();
    this.klok = setTimeout(() => {
      const nu = Date.now(), geslapen = nu - sinds > 2 * p;    // de tablet sliep: het gemiddelde zegt dan niets
      for (const [id, x] of this.s) {
        this._neem(x, this.hass?.states[id], nu);
        x.toon = x.v === null || x.teller || geslapen || !x.duur ? x.v : x.som / x.duur;
        x.som = 0; x.duur = 0;
      }
      this._plan();
      this.kaart.requestUpdate();
    }, wacht);
  }
}
