// Mijn Slim Huis: het weer van de komende 24 uur, voor de kiosk (tik op het weer in de bovenbalk). Een vakje per uur,
// met erboven in gewone woorden of het droog blijft. Moet werken in Safari van iPadOS 16.
import { LitElement, html, nothing, css } from "./lit.js";
import { num, ms, fx, timeFmt } from "./msh-common.js";

const HOUR = 3600000, UREN = 24;
const ICOON = { "clear-night": "night", partlycloudy: "partly-cloudy", exceptional: "cloudy-alert" };
const NACHT = { sunny: "night", partlycloudy: "night-partly-cloudy" };

export const weerIcoon = (cond, nacht = false) => `mdi:weather-${(nacht && NACHT[cond]) || ICOON[cond] || cond}`;

/** De weerdienst met een verwachting per uur (supported_features bit 2), anders de eerste. */
const weerdienst = (states) => {
  const ids = Object.keys(states).filter((id) => id.startsWith("weather."));
  return ids.find((id) => (states[id].attributes.supported_features || 0) & 2) || ids[0] || null;
};

const mm = (u) => num(u.precipitation) || 0;
const nat = (u) => (num(u.precipitation) === null ? (num(u.precipitation_probability) || 0) >= 50 : mm(u) >= 0.1);
const neerslag = (u) => (/snow/.test(u.condition) ? "sneeuw" : /hail/.test(u.condition) ? "hagel" : "regen");

/** Een zin voor aan de keukentafel: wanneer moet de jas mee. `uur` maakt van een tijd "14:00" (of "morgen 09:00"). */
export function samenvatting(uren, uur) {
  const eerst = uren.findIndex(nat);
  if (eerst < 0) return `Het blijft de komende ${uren.length} uur droog.`;
  const wat = neerslag(uren[eerst]);
  if (eerst > 0) return `Droog tot ongeveer ${uur(ms(uren[eerst].datetime))}, daarna ${wat}.`;
  const droog = uren.find((u) => !nat(u));
  const Wat = wat[0].toUpperCase() + wat.slice(1);
  return droog ? `${Wat} tot ongeveer ${uur(ms(droog.datetime))}.` : `${Wat}, de komende ${uren.length} uur.`;
}

class MshWeerUren extends LitElement {
  static properties = { hass: { attribute: false }, _uren: { state: true } };

  disconnectedCallback() { super.disconnectedCallback(); this._stop(); }
  updated() { this._volg(); }

  _stop() { this._id = null; this._los?.(); this._los = null; }

  /** Verwachting per uur volgen zolang dit scherm open is. */
  async _volg() {
    const id = this.hass && this.isConnected ? weerdienst(this.hass.states) : null;
    if (!id || id === this._id) return;
    this._stop();
    this._id = id;
    try {
      const los = await this.hass.connection.subscribeMessage((m) => { if (this._id === id) this._uren = m?.forecast || []; },
        { type: "weather/subscribe_forecast", forecast_type: "hourly", entity_id: id });
      if (this._id === id && this.isConnected) this._los = los; else los();
    } catch (e) { this._uren = []; }                             // deze weerdienst kent geen uren
  }

  _nacht(t, f) {
    const a = this.hass.states["sun.sun"]?.attributes;
    if (!a?.next_rising || !a?.next_setting) return false;
    const x = f.hm(t);
    return x < f.hm(ms(a.next_rising)) || x >= f.hm(ms(a.next_setting));
  }

  render() {
    if (!this.hass) return nothing;
    if (!this._uren) return html`<p>Het weer wordt opgehaald.</p>`;
    const f = timeFmt(this.hass), now = Date.now();
    const uren = this._uren.filter((u) => ms(u.datetime) > now - HOUR).slice(0, UREN);
    if (!uren.length) return html`<p>De weerdienst geeft geen verwachting per uur.</p>`;
    const a = this.hass.states[this._id]?.attributes || {};
    const uur = (t) => `${f.day(t) === f.day(now) ? "" : "morgen "}${f.hm(t)}`;
    const graden = uren.map((u) => num(u.temperature)).filter((x) => x !== null), wind = uren.map((u) => num(u.wind_speed)).filter((x) => x !== null);
    const som = uren.reduce((s, u) => s + mm(u), 0), regen = uren.some((u) => num(u.precipitation) !== null);
    const cijfer = (naam, waarde, eenheid) => html`<div><small>${naam}</small><b>${waarde}</b> ${eenheid}</div>`;
    return html`<p class="zin">${samenvatting(uren, uur)}</p>
      <div class="cijfers">
        ${graden.length ? html`${cijfer("Hoogste", `${fx(Math.max(...graden), 0)}°`, "")}${cijfer("Laagste", `${fx(Math.min(...graden), 0)}°`, "")}` : nothing}
        ${regen ? cijfer("Neerslag", fx(som, 1), a.precipitation_unit || "mm") : nothing}
        ${wind.length ? cijfer("Wind tot", fx(Math.max(...wind), 0), (a.wind_speed_unit || "km/h").replace("km/h", "km/u")) : nothing}
      </div>
      <div class="uren">${uren.map((u, i) => {
        const t = ms(u.datetime), graad = num(u.temperature), kans = num(u.precipitation_probability);
        const nieuw = i > 0 && f.day(t) !== f.day(ms(uren[i - 1].datetime));
        return html`<div class=${nieuw ? "uur nieuw" : "uur"}><span>${nieuw ? "morgen" : f.hm(t)}</span>
          <ha-icon icon=${weerIcoon(u.condition, this._nacht(t, f))}></ha-icon>
          <b>${graad === null ? "–" : `${fx(graad, 0)}°`}</b>
          <i>${!nat(u) ? "" : num(u.precipitation) === null ? `${fx(kans, 0)}%` : `${fx(mm(u), 1)} mm`}</i></div>`;
      })}</div>`;
  }

  static styles = css`
    :host { display: block; color: var(--primary-text-color); }
    p { font-size: 20px; color: var(--secondary-text-color); } .zin { margin: 4px 0 16px; font-size: 26px; font-weight: 500; color: var(--primary-text-color); }
    .cijfers { display: flex; flex-wrap: wrap; gap: 10px 44px; margin-bottom: 20px; font-size: 18px; color: var(--secondary-text-color); }
    .cijfers small { display: block; font-size: 16px; } .cijfers b { font-size: 32px; font-weight: 500; color: var(--primary-text-color); }
    .uren { display: grid; grid-template-columns: repeat(12, 1fr); gap: 8px; }
    @media (orientation: portrait) { .uren { grid-template-columns: repeat(6, 1fr); } }
    .uur { display: flex; flex-direction: column; align-items: center; gap: 5px; padding: 12px 0 10px; border-radius: 14px; background: var(--card); }
    .uur span { font-size: 16px; color: var(--secondary-text-color); } .nieuw span { font-weight: 700; color: var(--primary-text-color); }
    .uur ha-icon { --mdc-icon-size: 38px; } .uur b { font-size: 25px; font-weight: 600; }
    .uur i { height: 20px; font: 600 15px/20px Roboto, system-ui, sans-serif; color: var(--nat, #0369a1); white-space: nowrap; }`;
}
customElements.get("msh-weer-uren") || customElements.define("msh-weer-uren", MshWeerUren);
