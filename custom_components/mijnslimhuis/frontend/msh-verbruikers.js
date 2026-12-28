// Mijn Slim Huis: grootverbruikers (vaatwasser, oven, auto, ...) op Start en op de kiosk: wat doen ze nu en hoeveel
// Watt kost dat. Elk apparaat heeft één sensor van de integratie, met stand uit, bezig of klaar en als kenmerken
// vermogen (W), klaar_om, sinds, graden, doel en laadniveau; wat het apparaat niet kent, ontbreekt.
import { LitElement, html, nothing, css } from "./lit.js";
import { laadHistorie, historieVenster, historieStyles } from "./msh-historie.js";
import { baseStyles, num, ms, fx, watt, timeFmt } from "./msh-common.js";

const FULL = 5000;                // volle balk, gelijk aan de andere balkjes (MAX_W)
export const SOORTEN = { vaatwasser: ["mdi:dishwasher", "Wast af"], wasmachine: ["mdi:washing-machine", "Wast"], droger: ["mdi:tumble-dryer", "Droogt"],
  oven: ["mdi:stove", "Aan"], magnetron: ["mdi:microwave", "Aan"], kookplaat: ["mdi:pot-steam", "Kookt"], auto: ["mdi:car-electric", "Laadt"],
  boiler: ["mdi:water-boiler", "Verwarmt"], warmtepomp: ["mdi:heat-pump", "Aan"], verwarming: ["mdi:radiator", "Verwarmt"], anders: ["mdi:power-plug", "Aan"] };

// hoe apparaten hun status noemen, in gewone woorden en met een vaste kleur op de tijdlijn; de rest heet zoals Home Assistant hem noemt
const O = "#f57c00", RUST = "#9aa0a6";
const STATUS = { heating: ["Verwarmt", O], hot_water: ["Warm water", "#c2185b"], defrost: ["Ontdooit", "#488fc2"], cooling: ["Koelt", "#26a69a"],
  no_request: ["Rust", RUST, true], idle: ["Rust", RUST, true], off: ["Uit", RUST, true], uit: ["Uit", RUST, true], klaar: ["Klaar", "#15803d", true], bezig: ["Bezig", O] };
const status = (s, st, hass) => { const k = STATUS[s]; return k ? { naam: k[0], bg: k[1], dun: !!k[2] } : { naam: st && hass.formatEntityState ? hass.formatEntityState(st, s) : s, bg: "#7e57c2" }; };

/** Het detailscherm van een apparaat: vermogen als lijn, daaronder de status als tijdlijn. Een eigen element, zodat de
 *  opmaak niet botst met het historievenster van Start. los = zonder venster, op de kiosk. */
class MshVerbruikDetail extends LitElement {
  static properties = { hass: { attribute: false }, a: { attribute: false }, los: { type: Boolean }, _h: { state: true } };
  static styles = [baseStyles, historieStyles, css`
    :host { container-type: normal; }
    .hlos { font-size: 16px; } .hlos .hseg { display: inline-flex; margin-bottom: 26px; } .hlos .hseg button { font-size: 17px; padding: 11px 20px; }
    .hlos .hlijn { height: 40vh; } .hlos .hgraf { margin-left: 62px; } .hlos .hy, .hlos .hx, .hlos .htip, .hlos .lab { font-size: 15px; } .hlos .hx { bottom: -26px; }
    .hlos .hband { height: 40px; } .hlos .hband i.dun { top: 16px; bottom: 16px; } .hlos .hval { font-size: 26px; } .hlos .hsom { margin-top: 44px; grid-template-columns: repeat(auto-fill, minmax(185px, 1fr)); }`];
  get _bron() { const a = this.a; return { ...a, status: a.bron || a.status, metingen: (a.metingen || []).map((m) => ({ ...m, uitgang: true, kleur: O, som: true })) }; }
  willUpdate(was) { if (was.has("a") && this.a && this.a.id !== was.get("a")?.id) { this._h = null; this._laad(24); } }
  updated() { const d = this.renderRoot.querySelector("dialog"); if (d && !d.open) d.showModal(); }
  async _laad(uren) {
    const id = this.a.id; this._h = { uren, data: this._h?.data || null, hv: null };
    const data = await laadHistorie(this.hass, this._bron, uren);
    if (this.a?.id === id && this._h?.uren === uren) this._h = { ...this._h, data, hv: null };
  }
  render() {
    if (!this.a || !this._h) return nothing;
    const b = this._bron, st = this.hass.states[b.status];
    return historieVenster(this.hass, b, this._h, { los: this.los, kies: (u) => this._laad(u), wijs: (hv) => { this._h = { ...this._h, hv }; },
      soort: (s) => (["unknown", "unavailable", ""].includes(s) ? null : status(s, st, this.hass)), sluit: () => this.dispatchEvent(new CustomEvent("msh-sluit")) });
  }
}
if (!customElements.get("msh-verbruik-detail")) customElements.define("msh-verbruik-detail", MshVerbruikDetail);

/** Alle apparaten met wat er te tonen is; wat aan staat eerst, het grootste vermogen vooraan. */
export function verbruikers(hass, lijst) {
  const f = timeFmt(hass), tijd = (v) => (ms(v) === null ? null : f.hm(ms(v)));
  return (lijst || []).map((a, i) => {
    const st = hass.states[a.status], d = st?.attributes || {}, [icon, doet] = SOORTEN[a.soort] || SOORTEN.anders;
    const w = num(d.vermogen), aan = st?.state === "bezig", klaar = tijd(d.klaar_om);
    const x = { id: a.id, naam: a.naam, icon, w, aan, i, stand: "Uit", extra: "" };
    if (!st || ["unknown", "unavailable"].includes(st.state)) return { ...x, stand: "Niet bekend" };
    const g = num(d.graden), doel = num(d.doel), pct = num(d.laadniveau), graden = (v) => `${fx(v, v % 1 ? 1 : 0)} °C`;
    if (aan) x.stand = d.status ? status(d.status, hass.states[a.bron], hass).naam : doet;
    if (st.state === "klaar") { x.stand = "Klaar"; x.klaar = true; x.extra = tijd(d.sinds) ? `sinds ${tijd(d.sinds)}` : ""; }
    if (aan) x.extra = klaar ? `klaar ${klaar}` : "";
    if (pct !== null) x.extra = `${Math.round(pct)}%${aan && klaar ? ` · ${klaar}` : ""}`;
    else if (g !== null && d.status && aan) x.extra = `${x.stand} · ${graden(g)}`;
    else if (g !== null) x.extra = doel !== null && aan ? `${fx(g, 0)} van ${graden(doel)}` : graden(g);
    x.kort = d.status && aan ? x.stand : g !== null ? graden(g) : x.extra;      // aan de muur is er minder plek
    return x;
  }).sort((a, b) => b.aan - a.aan || (a.aan ? (b.w || 0) - (a.w || 0) : (b.klaar || 0) - (a.klaar || 0)) || a.i - b.i);
}

export function verbruikersVlak(hass, lijst, { kiosk = false, alleenAan = false, open = () => {} } = {}) {
  const alles = verbruikers(hass, lijst);
  if (!alles.length) return nothing;
  const toon = alleenAan ? alles.filter((x) => x.aan || x.klaar) : alles, rest = alles.filter((x) => !toon.includes(x));
  const vakjes = toon.map((x) => html`<div class="vb ${x.aan ? "aan" : x.klaar ? "gereed" : ""}" role="button" tabindex="0" aria-label=${`Geschiedenis van ${x.naam}`} style="--p:${x.aan ? Math.min(100, (x.w || 0) / FULL * 100) : 0}%"
    @click=${() => open(x.id)} @keydown=${(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(x.id); } }}>
    <span class="vi"><ha-icon icon=${x.icon}></ha-icon></span>
    <span class="vn">${x.naam}</span>
    <span class="vw">${x.aan && x.w !== null ? html`${watt(x.w)}<small> W</small>` : x.stand}</span>
    <span class="ve">${(kiosk && x.kort) || x.extra || (x.aan ? x.stand : "")}</span>
    ${kiosk ? nothing : html`<span class="vm"><i></i></span>`}</div>`);
  if (kiosk) return html`<section class="t vbk ${alleenAan ? "ruim" : ""}" style="--n:${Math.max(1, toon.length)}">${toon.length ? vakjes : html`<div class="vb"><span class="vn">Alle grote verbruikers zijn uit</span></div>`}</section>`;
  const som = alles.reduce((s, x) => s + (x.aan ? x.w || 0 : 0), 0);
  return html`<section class="box"><div class="head"><h2>Grootverbruikers</h2><span class="sub">samen ${watt(som)} W</span></div>
    <div class="vbs">${vakjes}</div>${rest.length ? html`<p class="sub vuit">Uit: ${rest.map((x) => x.naam).join(", ")}</p>` : nothing}</section>`;
}

export const verbruikersStyles = css`
  .vb { cursor: pointer; border-radius: 6px; } .vb:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); outline-offset: 3px; }
  .vb { --o: #f57c00; } .vb ha-icon { display: block; } .vn, .vw, .ve { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-variant-numeric: tabular-nums; }
  .vi { display: grid; place-items: center; border-radius: 50%; background: rgba(127, 127, 127, .16); color: var(--secondary-text-color); flex: none; }
  .vb.aan .vi { background: var(--o); color: #fff; } .vb.gereed .vi { background: #15803d; color: #fff; }
  .vbs { display: grid; grid-template-columns: repeat(auto-fill, minmax(236px, 1fr)); gap: 16px 24px; margin-top: 14px; }
  .vbs .vb { display: grid; grid-template-columns: 40px minmax(0, 1fr) auto; column-gap: 12px; align-items: center; }
  .vbs .vi { width: 40px; height: 40px; grid-row: 1 / 3; } .vbs .vi ha-icon { --mdc-icon-size: 23px; }
  .vbs .vn { font-size: 15px; font-weight: 500; line-height: 1.3; } .vbs .vw { font-size: 15px; font-weight: 500; text-align: right; color: var(--secondary-text-color); }
  .vbs .aan .vw { font-size: 19px; color: var(--o); } .vbs small { font-size: 13px; font-weight: 400; color: var(--secondary-text-color); }
  .vbs .ve { grid-column: 2 / 4; font-size: 13px; line-height: 1.3; min-height: 1.3em; color: var(--secondary-text-color); }
  .vbs .vm { grid-column: 1 / 4; height: 6px; margin-top: 8px; border-radius: 3px; background: var(--msh-field); overflow: hidden; } .vm i { display: block; width: var(--p); height: 100%; border-radius: 3px; background: var(--o); transition: width .6s ease; }
  .vuit { margin: 14px 0 0; }
  .vbk { display: grid; grid-template-columns: repeat(var(--n), minmax(0, 1fr)); gap: 1px; background: var(--msh-line); }
  .vbk .vb { background: var(--card); container-type: size; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 2cqh; padding: 0 3px; text-align: center; }
  .vbk .vb > * { max-width: 100%; } .vbk .vi { width: min(calc(38px * var(--z)), 38cqh, 60cqw); aspect-ratio: 1; margin-bottom: 2cqh; } .vbk .vi ha-icon { --mdc-icon-size: min(calc(23px * var(--z)), 23cqh, 36cqw); }
  /* rondje met een ring eromheen: vol is 5000 W, net als de balkjes */
  .vbk .aan .vi { background: radial-gradient(closest-side, var(--card) 80%, transparent 81%), conic-gradient(var(--o) var(--p), rgba(127, 127, 127, .3) 0); color: var(--o); }
  .vbk .vn, .vbk .ve { font-size: min(calc(13px * var(--z)), 13cqh, 15cqw); color: var(--secondary-text-color); }
  .vbk .vw { font-size: min(calc(17px * var(--z)), 17cqh, 21cqw); font-weight: 600; } .vbk .aan .vw { color: var(--o); } .vbk small { font-size: .75em; font-weight: 400; }
  .vbk .vb:not(.aan):not(.gereed) .vw { font-weight: 400; color: var(--secondary-text-color); }
  /* alleen wat aan staat: minder vakjes, dus groter, met het rondje ernaast */
  .vbk.ruim .vb { display: grid; grid-template: "i n" auto "i w" auto "i e" auto / max-content minmax(0, max-content); align-content: center; justify-content: center; justify-items: start; column-gap: 10px; row-gap: 1cqh; }
  .vbk.ruim .vi { grid-area: i; align-self: center; width: min(calc(54px * var(--z)), 66cqh, 31cqw); margin: 0; } .vbk.ruim .vi ha-icon { --mdc-icon-size: min(calc(30px * var(--z)), 35cqh, 17cqw); }
  .ruim .vn { grid-area: n; } .ruim .vw { grid-area: w; } .ruim .ve { grid-area: e; } .vbk.ruim .vn, .vbk.ruim .ve { font-size: min(calc(15px * var(--z)), 17cqh, 9cqw); } .vbk.ruim .vw { font-size: min(calc(26px * var(--z)), 28cqh, 14cqw); line-height: 1; }
  @container (max-width: 700px) { .vbs { grid-template-columns: 1fr; gap: 12px; } .vbs .vm { margin-top: 6px; } }
`;
