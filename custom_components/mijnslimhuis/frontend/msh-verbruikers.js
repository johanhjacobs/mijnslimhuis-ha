// Mijn Slim Huis: grootverbruikers (vaatwasser, oven, auto, ...) op Start en op de kiosk: wat doen ze nu en hoeveel
// Watt kost dat. Elk apparaat heeft één sensor van de integratie (verbruikers.py) met de stand uit, bezig of klaar, sinds
// wanneer en tot hoe laat. Watt, graden, laadniveau en status komen rechtstreeks uit de sensoren die de beheerder koos.
import { LitElement, html, nothing, css } from "./lit.js";
import { laadHistorie, geschiedenis, tellerStand, kwh, historieVenster, historieStyles } from "./msh-historie.js";
import { Top } from "./msh-top.js";
import { baseStyles, num, ms, fx, euro, watt, timeFmt } from "./msh-common.js";

const FULL = 5000;                // volle balk, gelijk aan de andere balkjes (MAX_W)
export const SOORTEN = { vaatwasser: ["mdi:dishwasher", "Wast af"], wasmachine: ["mdi:washing-machine", "Wast"], droger: ["mdi:tumble-dryer", "Droogt"],
  oven: ["mdi:stove", "Aan"], magnetron: ["mdi:microwave", "Aan"], kookplaat: ["mdi:pot-steam", "Kookt"], auto: ["mdi:car-electric", "Laadt"],
  boiler: ["mdi:water-boiler", "Verwarmt"], warmtepomp: ["mdi:heat-pump", "Aan"], verwarming: ["mdi:radiator", "Verwarmt"], anders: ["mdi:power-plug", "Aan"] };

// hoe apparaten hun status noemen, in gewone woorden en met een vaste kleur op de tijdlijn; de rest heet zoals Home Assistant hem noemt
const O = "#f57c00", RUST = "#9aa0a6";
const STATUS = { heating: ["Verwarmt", O], hot_water: ["Warm water", "#c2185b"], defrost: ["Ontdooit", "#488fc2"], on: ["Aan", O], running: ["Bezig", O], run: ["Bezig", O], charging: ["Laadt", O], cooling: ["Koelt", "#26a69a"],
  standby: ["Stand-by", RUST, true],
  inactive: ["Uit", RUST, true],
  ready: ["Uit", RUST, true],
  finished: ["Klaar", "#15803d", true],
  no_request: ["Rust", RUST, true], idle: ["Rust", RUST, true], off: ["Uit", RUST, true], uit: ["Uit", RUST, true], klaar: ["Klaar", "#15803d", true], bezig: ["Bezig", O] };
const WEG = ["unknown", "unavailable", ""];
const standVan = (st) => (st.entity_id.startsWith("climate.") ? st.attributes.hvac_action || st.state : st.state);
const status = (s, st, hass) => { const k = STATUS[s]; return k ? { naam: k[0], bg: k[1], dun: !!k[2] } : { naam: st && hass.formatEntityState ? hass.formatEntityState(st, s) : s, bg: "#7e57c2" }; };

// ---- vaatwasser, wasmachine en droger: wat kost een beurt (Johan 1-1) ----
const PER_BEURT = ["vaatwasser", "wasmachine", "droger"], VIJF = 300000;
const AF = ["finished", "complete", "completed", "done", "end", "ended", "program_ended"];      // gelijk aan AF in verbruikers.py

/** Hele beurten uit onze eigen sensor: van bezig tot klaar. Wat vóór de periode begon of nog loopt, telt niet mee. */
export function beurten(rijen, van) {
  const uit = []; let begin = null, vorig = null;
  for (const r of rijen) {
    if (WEG.includes(r.s)) continue;                              // herstart tijdens een beurt
    if (r.s === "bezig") { if (vorig !== "bezig") begin = r.t > van && vorig !== null ? r.t : null; }
    else { if (r.s === "klaar" && begin !== null) uit.push({ v: begin, t: r.t }); begin = null; }
    vorig = r.s;
  }
  return uit;
}

/** Vermogen [{t, v (W)}] als stukjes verbruik [{t, d, v (kWh)}], net als van een teller. */
export const uitVermogen = (p, tot) => p.map((q, i) => ({ t: q.t, d: (p[i + 1]?.t ?? tot) - q.t })).map((q, i) => ({ ...q, v: (p[i].v || 0) * q.d / 3.6e9 }));

/** Gemiddeld {kwh, eur} per beurt; eur is null als we van een stuk de prijs niet kennen. stukjes = [{t, d, v (kWh)}], prijzen = [[s, euro]]. */
export function perBeurt(lijst, stukjes, prijzen) {
  let som = 0, eur = 0, j = 0;
  for (const b of lijst) for (const s of stukjes) {
    const a = Math.max(s.t, b.v - VIJF), e = Math.min(s.t + s.d, b.t + VIJF);
    if (e < a || (s.d && e === a) || !s.v) continue;
    const deel = s.d ? s.v * (e - a) / s.d : s.v;
    while (j && prijzen[j][0] * 1000 > a) j--;
    while (prijzen[j + 1] && prijzen[j + 1][0] * 1000 <= a) j++;
    const d = prijzen[j] ? a - prijzen[j][0] * 1000 : -1;         // het laatste kwartier komt wat later binnen
    som += deel; eur = eur === null || d < 0 || d > 2 * 36e5 ? null : eur + deel * prijzen[j][1];
  }
  return som ? { kwh: som / lijst.length, eur: eur === null ? null : eur / lijst.length } : null;
}

/** Een apparaat zegt soms uren "klaar". De tijdlijn volgt dan onze sensor: weg na een uur, of als de deur opengaat. */
export function klaarVolgtOns(stand, ons, tot) {
  return stand.flatMap((r, i) => {
    if (!AF.includes(r.s)) return [r];
    const eind = stand[i + 1]?.t ?? tot, toen = ons.filter((o) => o.t <= r.t).pop();
    return [{ ...r, s: toen && ["bezig", "klaar"].includes(toen.s) ? "klaar" : "uit" },
      ...ons.filter((o) => o.t > r.t && o.t < eind && !WEG.includes(o.s)).map((o) => ({ ...r, t: o.t, s: o.s === "bezig" ? "klaar" : o.s }))];
  });
}

/** Het detailscherm van een apparaat: vermogen als lijn, daaronder de status als tijdlijn. Een eigen element, zodat de
 *  opmaak niet botst met het historievenster van Start. los = zonder venster, op de kiosk. */
class MshVerbruikDetail extends LitElement {
  static properties = { hass: { attribute: false }, a: { attribute: false }, los: { type: Boolean }, _h: { state: true } };
  static styles = [baseStyles, historieStyles, css`
    :host { container-type: normal; }
    .hlos { font-size: 16px; } .hlos .hseg { display: inline-flex; margin-bottom: 26px; } .hlos .hseg button { font-size: 17px; padding: 11px 20px; }
    .hlos .hlijn { height: 40vh; } .hlos .hlijn.klein { height: 17vh; } .hlos .hgraf { margin-left: 62px; } .hlos .hy, .hlos .hx, .hlos .htip, .hlos .lab { font-size: 15px; } .hlos .hx { bottom: -26px; }
    .hlos .hband { height: 40px; } .hlos .hband i.dun { top: 16px; bottom: 16px; } .hlos .hval { font-size: 23px; white-space: nowrap; } .hlos .hsom { margin-top: 44px; grid-template-columns: repeat(auto-fill, minmax(165px, 1fr)); } .hlos .legend + .hsom { margin-top: 18px; } .hlos .legend { margin-top: 42px; }`];
  /** De tijdlijn volgt wat het apparaat zelf zegt. Een thermostaat zegt dat in een kenmerk, dan nemen we onze eigen sensor. */
  get _bron() {
    const a = this.a, W = a.vermogen;
    return { ...a, status: a.bron && !a.bron.startsWith("climate.") ? a.bron : a.status, metingen: (a.metingen || []).map((m) => ({ ...m, uitgang: !m.doel, ...(m.doel ? {} : m.id === W ? { kleur: O, som: a.soort === "auto" ? "Geladen" : true, fijn: PER_BEURT.includes(a.soort) } : m.id === a.watertemperatuur ? { kleur: "#c2185b" } : {}) })) };
  }
  get _beurt() {
    const b = this._h.data?.beurt;
    return !b ? [] : [{ naam: "Gemiddeld per beurt", waarde: `${kwh(b.kwh)} kWh` }, ...(b.eur === null ? [] : [{ naam: "Kosten per beurt", waarde: euro(b.eur), sub: "Tegen inkoopprijs" }])];
  }
  willUpdate(was) { if (was.has("a") && this.a && this.a.id !== was.get("a")?.id) { this._h = null; this._laad(24); } }
  updated() { const d = this.renderRoot.querySelector("dialog"); if (d && !d.open) d.showModal(); }
  async _laad(uren) {
    const id = this.a.id; this._h = { uren, data: this._h?.data || null, hv: null };
    const a = this.a, data = await laadHistorie(this.hass, this._bron, uren);
    if (PER_BEURT.includes(a.soort)) {
      const ons = await geschiedenis(this.hass, a.status, data.van, data.tot).catch(() => []);
      if (ons.length && this._bron.status !== a.status) data.stand = klaarVolgtOns(data.stand, ons, data.tot);
      const lijst = beurten(ons, data.van), w = data.metingen.find((m) => m.id === a.vermogen);
      // de kWh-teller van het apparaat is nauwkeuriger dan het opgetelde vermogen (Johan 1-1)
      let st = a.teller ? await tellerStand(this.hass, a.teller, data.van, data.tot).catch(() => []) : [];
      if (!st.some((s) => s.v > 0)) st = w ? uitVermogen(w.p, data.tot) : [];
      else if (w) w.totaal = st.reduce((n, s) => n + s.v, 0);
      if (lijst.length) data.beurt = perBeurt(lijst, st, await this.hass.callWS({ type: "mijnslimhuis/kosten/inkoopprijzen", uren }).catch(() => []));
    }
    if (this.a?.id === id && this._h?.uren === uren) this._h = { ...this._h, data, hv: null };
  }
  render() {
    if (!this.a || !this._h) return nothing;
    const b = this._bron, st = this.hass.states[b.status];
    return historieVenster(this.hass, b, this._h, { los: this.los, bandnaam: "Status", extra: this._beurt, kies: (u) => this._laad(u), wijs: (hv) => { this._h = { ...this._h, hv }; },
      soort: (s) => (WEG.includes(s) ? null : status(s, st, this.hass)), sluit: () => this.dispatchEvent(new CustomEvent("msh-sluit")) });
  }
}
if (!customElements.get("msh-verbruik-detail")) customElements.define("msh-verbruik-detail", MshVerbruikDetail);

/** Alle apparaten met wat er te tonen is; wat aan staat eerst, het grootste vermogen vooraan. lees = getal van een sensor
 *  (de kiosk toont het gemiddelde van een paar seconden). */
export function verbruikers(hass, lijst, lees = (id) => num(hass.states[id]?.state)) {
  const f = timeFmt(hass), tijd = (v) => (ms(v) === null ? null : f.hm(ms(v)));
  const graden = (id, attr) => { const st = hass.states[id]; return !st ? null : /^(climate|water_heater)\./.test(id) ? num(st.attributes[attr]) : num(st.state); };
  return (lijst || []).map((a, i) => {
    const st = hass.states[a.status], d = st?.attributes || {}, [icon, doet] = SOORTEN[a.soort] || SOORTEN.anders;
    const kaal = a.vermogen ? lees(a.vermogen) : null, w = kaal === null ? null : kaal * (hass.states[a.vermogen].attributes.unit_of_measurement === "kW" ? 1000 : 1);
    const x = { id: a.id, naam: a.naam, icon: a.icoon || icon, w, aan: st?.state === "bezig", i, stand: "Uit", extra: "", kort: "" };
    if (!st || ["unknown", "unavailable"].includes(st.state)) return { ...x, stand: "Niet bekend" };
    if (st.state === "klaar") return { ...x, stand: "Klaar", klaar: true, extra: tijd(d.sinds) ? `Sinds ${tijd(d.sinds)}` : "" };
    const bron = hass.states[a.bron], zegt = bron && a.soort === "warmtepomp" && !WEG.includes(bron.state) ? status(standVan(bron), bron, hass).naam : "";
    if (x.aan) x.stand = zegt || doet;
    // een warmtepomp maakt vaak ook het warme water: dan de temperatuur van het water, anders die van de verwarming
    const water = graden(a.watertemperatuur, "current_temperature"), opWater = water !== null && (!x.aan || !zegt || standVan(bron) === "hot_water");
    const g = opWater ? water : graden(a.temperatuur, "current_temperature"), doel = graden(a.doel || a.temperatuur, "temperature");
    const pct = a.laadniveau ? num(hass.states[a.laadniveau]?.state) : null, om = x.aan ? tijd(d.klaar_om) : null, gr = (v) => `${fx(v, v % 1 ? 1 : 0)} °C`;
    // x.extra op Start, x.kort aan de muur: daar is minder plek
    if (pct !== null) { x.extra = [`${Math.round(pct)}%`, om && `klaar om ${om}`].filter(Boolean).join(" · "); x.kort = om && x.aan ? `${Math.round(pct)}% · ${om}` : `${Math.round(pct)}%`; }
    else if (om) { x.extra = `Klaar om ${om}`; x.kort = `Klaar ${om}`; }
    else if (g !== null) {
      x.extra = x.aan && a.doel && doel !== null ? `${fx(g, 0)} van ${gr(doel)}` : x.aan && zegt ? `${zegt} · ${gr(g)}` : `${opWater ? "Warm water " : ""}${gr(g)}`;
      x.kort = x.aan && zegt ? zegt : gr(g);
    }
    return x;
  }).sort((a, b) => b.aan - a.aan || !!b.klaar - !!a.klaar || a.i - b.i);
}

const vakje = (x, open, kiosk) => html`<div data-id=${x.id} class="vb ${x.aan ? "aan" : x.klaar ? "gereed" : ""}" role="button" tabindex="0" aria-label=${`Geschiedenis van ${x.naam}`} style="--p:${x.aan ? Math.min(100, (x.w || 0) / FULL * 100) : 0}%"
  @click=${() => open(x.id)} @keydown=${(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(x.id); } }}>
  <span class="vi"><ha-icon icon=${x.icon}></ha-icon></span>
  <span class="vn">${x.naam}</span>
  <span class="vw">${x.aan && x.w !== null ? html`${watt(x.w)}<small> W</small>` : x.stand}</span>
  <span class="ve">${(kiosk && x.kort) || x.extra || (x.aan ? x.stand : "")}</span>
  ${kiosk ? nothing : html`<span class="vm"><i></i></span>`}</div>`;

/** De strook op de kiosk. Wisselt er een apparaat, dan schuift de oude naar boven weg en komt de nieuwe van onderen; wie
 *  blijft, schuift naar zijn nieuwe plek (Johan 28-12). top onthoudt de keuze, ook als er even een ander scherm open is. */
class MshVerbruikRij extends LitElement {
  static properties = { lijst: { attribute: false }, plek: { attribute: false }, top: { attribute: false }, open: { attribute: false } };
  static get styles() { return [baseStyles, verbruikersStyles, css`:host { display: block; height: 100%; container-type: normal; }`]; }
  get _vakjes() { return [...this.renderRoot.querySelectorAll(".band > .vb")]; }
  willUpdate() {
    const was = this._rij;
    this._rij = (this.top ||= new Top()).kies(this.lijst, this.plek);
    const anders = was && was.map((x) => x.id).join() !== this._rij.map((x) => x.id).join();
    // vóór het tekenen onthouden waar alles stond, met een kopie van wie weggaat
    this._oud = anders && !matchMedia("(prefers-reduced-motion: reduce)").matches
      ? new Map(this._vakjes.map((el) => [el.dataset.id, { x: el.offsetLeft, b: el.offsetWidth, kopie: el.cloneNode(true) }])) : null;
  }
  updated() {
    const oud = this._oud; this._oud = null;
    if (!oud) return;
    const doe = (el, van, naar) => { el.getAnimations().forEach((a) => a.cancel()); return el.animate([van, naar], { duration: 700, easing: "cubic-bezier(.3, 0, .2, 1)", fill: "backwards" }); };
    const weg = this.renderRoot.querySelector(".weg"), rust = { transform: "none", opacity: 1 };
    for (const el of this._vakjes) {
      const o = oud.get(el.dataset.id), dx = o ? o.x + o.b / 2 - el.offsetLeft - el.offsetWidth / 2 : 0;
      if (!o) doe(el, { transform: "translateY(100%)", opacity: 0 }, rust);
      else if (Math.abs(dx) > 1) doe(el, { transform: `translateX(${dx}px)`, opacity: 1 }, rust);
      else el.getAnimations().forEach((a) => a.cancel());
      oud.delete(el.dataset.id);
    }
    for (const { x, b, kopie } of oud.values()) {
      Object.assign(kopie.style, { position: "absolute", left: `${x}px`, width: `${b}px` });
      weg.append(kopie);
      doe(kopie, rust, { transform: "translateY(-100%)", opacity: 0 }).finished.catch(() => {}).then(() => kopie.remove());
    }
  }
  render() {
    return html`<div class="vbk"><div class="band">${this._rij.map((x) => vakje(x, this.open, true))}</div><div class="weg" aria-hidden="true"></div>${
      this._rij.length ? nothing : html`<p class="leeg">Alle grote verbruikers zijn uit</p>`}</div>`;
  }
}

export function verbruikersVlak(hass, lijst, { kiosk = false, alleenAan = false, open = () => {}, lees, naast = 5, top, huis = null } = {}) {
  const alles = verbruikers(hass, lijst, lees);
  if (!alles.length) return nothing;
  const toon = !kiosk || alleenAan ? alles.filter((x) => x.aan || x.klaar) : alles;    // op Start altijd alleen wat aan of klaar is (Johan 28-12)
  if (kiosk) return html`<section class="t"><msh-verbruik-rij .lijst=${toon} .plek=${naast} .top=${top} .open=${open}></msh-verbruik-rij></section>`;
  // geen totaal, wel wat het huis daarnaast verbruikt (Johan 1-1). Meters lopen niet precies gelijk, dus nooit onder nul
  const rest = huis === null || !toon.some((x) => x.aan && x.w !== null) ? null : Math.max(0, huis - alles.reduce((s, x) => s + Math.max(0, x.w || 0), 0));
  return html`<section class="box"><div class="head"><h2>Grootverbruikers</h2>${rest !== null ? html`<span class="sub rest">Rest van het huis <b>${watt(rest)}</b> W</span>` : nothing}</div>
    ${toon.length ? html`<div class="vbs">${toon.map((x) => vakje(x, open))}</div>` : html`<p class="sub vuit">Alle grote verbruikers zijn uit</p>`}</section>`;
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
  .vuit { margin: 14px 0 0; } .rest { font-variant-numeric: tabular-nums; } .rest b { font-size: 16px; font-weight: 500; color: #f57c00; }
  .vbk { position: relative; height: 100%; overflow: hidden; } .weg { position: absolute; inset: 0; pointer-events: none; }
  .leeg { position: absolute; inset: 0; margin: 0; display: grid; place-items: center; color: var(--secondary-text-color); font-size: calc(15px * var(--z)); }
  .band { display: flex; height: 100%; }
  /* de tekst heeft een vaste breedte: anders verspringen icoon en tekst zodra het wattage een cijfer meer krijgt (Johan 28-12) */
  .vbk .vb { flex: 1 1 0; min-width: 0; height: 100%; border-right: 1px solid var(--msh-line); border-radius: 0; container-type: size; padding: 0 3px;
    display: grid; grid-template: "i n" auto "i w" auto "i e" auto / max-content minmax(0, min(calc(128px * var(--z)), 145cqh)); align-content: center; justify-content: center; column-gap: 10px; row-gap: 2px; }
  .band > .vb:last-child { border-right: 0; }
  .vbk .vi { grid-area: i; align-self: center; width: min(calc(54px * var(--z)), 66cqh, 31cqw); aspect-ratio: 1; } .vbk .vi ha-icon { --mdc-icon-size: min(calc(30px * var(--z)), 35cqh, 17cqw); }
  .vbk .vn { grid-area: n; } .vbk .vw { grid-area: w; font-size: min(calc(26px * var(--z)), 28cqh, 14cqw); font-weight: 600; line-height: 1; } .vbk .ve { grid-area: e; }
  .vbk .vn, .vbk .ve { font-size: min(calc(15px * var(--z)), 17cqh, 9cqw); color: var(--secondary-text-color); }
  .vbk .aan .vw { color: var(--o); } .vbk small { font-size: .75em; font-weight: 400; } .vbk .vb:not(.aan):not(.gereed) .vw { font-weight: 400; color: var(--secondary-text-color); }
  /* rondje met een ring eromheen: vol is 5000 W, net als de balkjes */
  .vbk .aan .vi { background: radial-gradient(closest-side, var(--card) 80%, transparent 81%), conic-gradient(var(--o) var(--p), rgba(127, 127, 127, .3) 0); color: var(--o); }
  @container (max-width: 700px) { .vbs { grid-template-columns: 1fr; gap: 12px; } .vbs .vm { margin-top: 6px; } }
`;
if (!customElements.get("msh-verbruik-rij")) customElements.define("msh-verbruik-rij", MshVerbruikRij);
