// Mijn Slim Huis: dashboard Start als één kaart (Nu, waarschuwing, afgelopen 24 uur, stroomprijs, zon).
// Wordt door de integratie meegeleverd en geladen; de entiteit-id's komen uit de kaartconfiguratie.
import { verbruikersVlak, verbruikersStyles } from "./msh-verbruikers.js";
import { LitElement, html, svg, nothing, css } from "./lit.js";
import { Rustig } from "./msh-rustig.js";
import {
  blokje, sleutel, ruil, langste, stapel, BUY, SELL, SELL_TEXT, SUN, BATT_CHARGE, BATT_DISCHARGE, num, ms, fx, watt, LEVELS, LABEL, levelColours, level,
  timeFmt, navigate, baseStyles, energyStatIds, hourlyKwh, followConfig, negAlerts, negColours, negLanes, negStyles } from "./msh-common.js";

const HOUR = 3600000;
const MAX_KWH = 50; // meer dan dit in één uur kan een woning niet: telt niet mee
const MAX_GAS = 50; // idem voor gas, in m³ of kWh
const GAS = "var(--energy-gas-color, #8e021b)";   // gaskleur van Home Assistant
/** Symbolen onder het getal in de wijzers (Material Design Icons, 24x24). */
const ICON = {
  house: "M10 20V14H14V20H19V12H22L12 3L2 12H5V20H10Z",
  grid: "M8.28 5.45L6.5 4.55L7.76 2H16.23L17.5 4.55L15.72 5.45L15 4H9L8.28 5.45M18.62 8H14.09L13.3 5H10.7L9.91 8H5.38L4.1 10.55L5.89 11.44L6.62 10H17.38L18.1 11.44L19.89 10.55L18.62 8M17.77 22H15.7L15.46 21.1L12 15.9L8.53 21.1L8.3 22H6.23L9.12 11H11.19L10.83 12.35L12 14.1L13.16 12.35L12.81 11H14.88L17.77 22M11.4 15L10.5 13.65L9.32 18.13L11.4 15M14.68 18.12L13.5 13.64L12.6 15L14.68 18.12Z",
  sun: "M12 7A5 5 0 0 1 17 12A5 5 0 0 1 12 17A5 5 0 0 1 7 12A5 5 0 0 1 12 7M12 9A3 3 0 0 0 9 12A3 3 0 0 0 12 15A3 3 0 0 0 15 12A3 3 0 0 0 12 9M12 2L14.39 5.42C13.65 5.15 12.84 5 12 5C11.16 5 10.35 5.15 9.61 5.42L12 2M3.34 7L7.5 6.65C6.9 7.16 6.36 7.78 5.94 8.5C5.5 9.24 5.25 10 5.11 10.79L3.34 7M3.36 17L5.12 13.23C5.26 14 5.53 14.78 5.95 15.5C6.37 16.24 6.91 16.86 7.5 17.37L3.36 17M20.65 7L18.88 10.79C18.74 10 18.47 9.23 18.05 8.5C17.63 7.78 17.1 7.15 16.5 6.64L20.65 7M20.64 17L16.5 17.36C17.09 16.85 17.62 16.22 18.04 15.5C18.46 14.77 18.73 14 18.87 13.21L20.64 17M12 22L9.59 18.56C10.33 18.83 11.14 19 12 19C12.82 19 13.63 18.83 14.37 18.56L12 22Z",
  battery: "M16 4H14V2H10V4H8C7.45 4 7 4.45 7 5V21C7 21.55 7.45 22 8 22H16C16.55 22 17 21.55 17 21V5C17 4.45 16.55 4 16 4M15 20H9V6H15V20Z",
};
export const MAX_W = 5000;                       // volle meter
const CALM_IN = 75, CALM_OUT = 150;   // W: twee dunne pijlen zijn er alleen voor kleine stromen; ertussen blijft staan wat er stond
const CALM_MS = 60000;   // zo lang na de laatste wisseling van richting is het weer één gewone pijl (Johan 1-1-2027)
const ZERO = "var(--secondary-text-color)";   // 0 W bij net en batterij: grijs zoals de W, geen richting
/** L1, L2, L3 in het historievenster: eigen kleuren (niet die van inkoop en verkoop), ook te onderscheiden bij
 *  kleurenblindheid; [licht thema, donker thema]. */
const PHASE_COL = { L1: ["#0d9488", "#2bb3a3"], L2: ["#d97706", "#d98a1f"], L3: ["#9d174d", "#c2306f"] };
const NEEDLE_V = 3500, NEEDLE_A = 4000;   // wijzer: W/s en W/s²
const PRICE_MIN = 100;   // W: daaronder geen prijs in de wijzer van het net (Johan 1-1-2027)
const STATS_EVERY = 5 * 60000;
const HOT = 30;   // °C: boven deze temperatuur staat er bij Feestelijk een ligbedje met parasol

/** Eerste paasdag (gregoriaans, anonieme methode). */
function easter(y) {
  const a = y % 19, b = Math.floor(y / 100), c = y % 100, d = Math.floor(b / 4), e = b % 4, f = Math.floor((b + 8) / 25);
  const g = Math.floor((b - f + 1) / 3), h = (19 * a + b - d - g + 15) % 30, i = Math.floor(c / 4), k = c % 4;
  const l = (32 + 2 * e + 2 * i - h - k) % 7, m = Math.floor((a + 11 * h + 22 * l) / 451);
  const month = Math.floor((h + l - 7 * m + 114) / 31), day = ((h + l - 7 * m + 114) % 31) + 1;
  return new Date(y, month - 1, day);
}

/** Feestelijke thema's die nu gelden (schakelaar Feestelijk op Systeem), op lokale datum:
 * sint: van de landelijke intocht (de zaterdag van 10 t/m 16 november) t/m pakjesavond 5 december;
 * kerst: 6 t/m 30 december; nieuwjaar: 31 december en 1 januari;
 * pasen: Goede Vrijdag t/m tweede paasdag; koningsdag: 27 april (26 april als de 27e op zondag valt);
 * halloween: 31 oktober. Los van de datum: zomer (ligbedje) boven 30 °C, zie HOT. */
export function festiveThemes(on, now) {
  if (!on) return [];
  const d = new Date(now), y = d.getFullYear(), day = new Date(y, d.getMonth(), d.getDate());
  const from = (m, dd) => new Date(y, m, dd), out = [];
  const nov10 = from(10, 10), intocht = from(10, 10 + ((6 - nov10.getDay() + 7) % 7));
  if (day >= intocht && day <= from(11, 5)) out.push("sint");
  if (day.getTime() === from(11, 5).getTime()) out.push("pakjes");
  if (day >= from(11, 6) && day <= from(11, 30)) out.push("kerst");
  if (day >= from(11, 31) || day <= from(0, 1)) out.push("nieuwjaar");
  const e = easter(y), goedeVrijdag = new Date(y, e.getMonth(), e.getDate() - 2), tweede = new Date(y, e.getMonth(), e.getDate() + 1);
  if (day >= goedeVrijdag && day <= tweede) out.push("pasen");
  const k = from(3, 27), koning = k.getDay() === 0 ? from(3, 26) : k;
  if (day.getTime() === koning.getTime()) out.push("koningsdag");
  if (day.getTime() === from(9, 31).getTime()) out.push("halloween");
  return out;
}
/** kWh in de legenda: drie cijfers, dus onder 10 twee decimalen (0,40), vanaf 10 één (19,3). */
const kwh = (v) => fx(v, Math.abs(v) < 9.995 ? 2 : 1);
const SUN_TEXT_LIGHT = "#b8860b";   // zongeel is te licht als tekst op wit; donkerder goudgeel voor het getal
const MODE_KEY = "mijnslimhuis_cockpit";   // 0 getallen, 1 wijzers, 2 energiestroom (per apparaat)
const MODES = ["Getallen", "Wijzers", "Energiestroom"];           // uurstatistieken elke 10 minuten opnieuw ophalen

class MshStartCard extends LitElement {
  static properties = {
    hass: { attribute: false },
    _config: { state: true },
    _stats: { state: true },              // {start, battery, hours: [{t, sun, buy, sell, charge, discharge}]} afgelopen 24 uur
    _hover: { state: true },              // index in _stats.hours
    _gas: { state: true },                // {unit, hours: [{t, v}]} afgelopen 24 uur, of null zonder gas in Energie
    _gasHover: { state: true },           // index in _gas.hours
    _mode: { state: true },               // Nu-strook: 0 getallen, 1 wijzers, 2 energiestroom; per apparaat (localStorage)
    _hist: { state: true },               // geopend historievenster: {key, range, data: [{t, v}] | null, hv}
  };

  constructor() {
    super();
    this._rustig = new Rustig(this);
    this._stats = null; this._hover = null; this._gas = null; this._gasHover = null; this._tip = {}; this._fetched = 0;
    try { this._mode = Math.min(2, Math.max(0, parseInt(localStorage.getItem(MODE_KEY) || "0", 10) || 0)); } catch (e) { this._mode = 0; }
  }

  setConfig(config) { this._config = config || {}; }
  getCardSize() { return 12; }

  _st(id) { return id ? this.hass?.states[id] : undefined; }
  _num(id) { return this._rustig.num(id); }
  /** Op de kiosk rustige getallen; `calm` komt van de kioskkaart, of van de kiosk zelf als Start daar een eigen scherm is. */
  willUpdate() { const k = window.mshKioskOptions; this._rustig.voed(this.hass, this.calm ?? (k?.enabled && k.calm || 0)); }

  updated() {
    if (this._config?.only_now) { this._needles(); if (this._mode === 2) this._subscribeWeather(); return; }
    if (this._config?.only) {             // detailscherm van de kiosk: één grafiek
      if (this._config.only === "zon") { if (this.hass && Date.now() - this._fetched > STATS_EVERY) { this._fetched = Date.now(); this._loadStats(); } }
      else if (this.hass && !this._hist) this._openHist(this._config.only);
      return;
    }
    followConfig(this, "slimhuis-start");
    if (this.hass && Date.now() - this._fetched > STATS_EVERY) { this._fetched = Date.now(); this._loadStats(); }
    this._needles();
    if (this._mode === 2) this._subscribeWeather();
  }

  /** Kiosk een tijd niet aangeraakt (msh-kiosk.js): vensters dicht en terug naar de gekozen weergave. */
  _kioskHome = (e) => { if (this._config?.only_now || this._config?.only) return; this._hist = null; if (e.detail?.mode >= 0) this._mode = e.detail.mode; };

  connectedCallback() {
    super.connectedCallback();
    window.addEventListener("msh-kiosk-home", this._kioskHome);
    if (this.hasAttribute("fit")) (this._size ??= new ResizeObserver(() => this.requestUpdate())).observe(this);   // landschap past zich aan
  }

  disconnectedCallback() { super.disconnectedCallback(); this._rustig.stop(); this._size?.disconnect(); window.removeEventListener("msh-kiosk-home", this._kioskHome); cancelAnimationFrame(this._raf); this._raf = null; this._unsubWeather(); }

  /** Wijzers: de balk staat meteen op de waarde, de wijzer gaat erachteraan met hooguit NEEDLE_V W/s en
   *  optrekken/afremmen met NEEDLE_A W/s² (Johan 19-12). Een %-wijzer telt 100% als 5000 W.
   *  Net en batterij half zo snel (rate): sinds hun meter per kant tot 2500 W loopt in plaats van 5000 W, draaide
   *  de wijzer bij dezelfde W/s twee keer zo hard (Johan 2-1-2027). */
  _needles() {
    const els = this.renderRoot?.querySelectorAll(".needle[data-k]") || [];
    this._nd = this._nd || {};
    const seen = new Set();
    for (const el of els) {
      const k = el.dataset.k, min = +el.dataset.min, max = +el.dataset.max, f = el.dataset.unit === "%" ? MAX_W / 100 : 1;
      const target = Math.max(min, Math.min(max, +el.dataset.v)) * f;
      let n = this._nd[k];
      if (!n || n.min !== min * f || n.max !== max * f) n = { x: target, v: 0, rate: min < 0 ? 0.5 : 1 };      // nieuw: meteen op de waarde
      Object.assign(n, { el, target, min: min * f, max: max * f });
      this._nd[k] = n; seen.add(k);
      this._place(n);
    }
    for (const k of Object.keys(this._nd)) if (!seen.has(k)) delete this._nd[k];
    if (!this._raf && Object.values(this._nd).some((n) => n.x !== n.target || n.v)) {
      this._last = performance.now();
      this._raf = requestAnimationFrame((t) => this._step(t));
    }
  }

  _place(n) {
    const t = Math.min(1, Math.max(0, (n.x - n.min) / (n.max - n.min)));
    n.el.style.transform = `rotate(${(150 + 240 * t).toFixed(2)}deg)`;
  }

  _step(now) {
    const dt = Math.min(0.05, (now - this._last) / 1000); this._last = now;
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    let busy = false;
    for (const n of Object.values(this._nd || {})) {
      const d = n.target - n.x;
      if (reduce || (Math.abs(d) < 0.5 && Math.abs(n.v) < 5)) { n.x = n.target; n.v = 0; }
      else {
        const V = NEEDLE_V * n.rate, A = NEEDLE_A * n.rate, dir = Math.sign(d), stop = (n.v * n.v) / (2 * A);
        const acc = n.v * dir < 0 ? dir * A : stop >= Math.abs(d) ? -Math.sign(n.v) * A : dir * A;
        n.v = Math.max(-V, Math.min(V, n.v + acc * dt));
        let nx = n.x + n.v * dt;
        if ((n.target - nx) * dir < 0) { nx = n.target; n.v = 0; }
        n.x = nx; busy = true;
      }
      this._place(n);
    }
    this._raf = busy ? requestAnimationFrame((t) => this._step(t)) : null;
  }

  /** Cockpit aan/uit per apparaat: iedereen logt in als familie, dus niet per gebruiker. */
  _nextMode() {
    this._mode = (this._mode + 1) % 3;
    try { localStorage.setItem(MODE_KEY, String(this._mode)); } catch (e) { /* privévenster */ }
  }

  _switch() {
    if (this._config.only_now) return nothing;
    const next = MODES[(this._mode + 1) % 3];
    return html`<button class="mode" @click=${() => this._nextMode()}
      title="${MODES[this._mode]} (tik voor ${next.toLowerCase()})" aria-label="${next} tonen">
      <i class=${["square", "round", "flow"][this._mode]}></i></button>`;
  }

  /** Energie per uur uit de statistieken die het Energiedashboard gebruikt (zon van alle omvormers, inkoop,
   * verkoop), zodat deze grafiek altijd hetzelfde toont als het Energiedashboard. Zonder Energiedashboard
   * (of zonder zon/net erin) vallen we terug op onze eigen sensoren uit de kaartconfiguratie. */
  async _loadStats() {
    const c = this._config;
    const e = await energyStatIds(this.hass);
    const pick = (list, own) => (list && list.length ? list : own ? [own] : []);
    const sol = pick(e?.solar, c.solar_energy), imp = pick(e?.import, c.net_import), exp = pick(e?.export, c.net_export);
    // de 24 afgeronde uren vóór het lopende uur (Johan 19-12: het lopende uur niet tonen)
    const end = Math.floor(Date.now() / HOUR) * HOUR;
    const start = end - 24 * HOUR;
    if (e) this._loadGas(e.gas, start, end);
    if (!sol.length && !imp.length) return;
    try {
      const cha = e?.charge || [], dis = e?.discharge || [];
      const [S, I, E, C, D] = await Promise.all([sol, imp, exp, cha, dis].map((ids) => hourlyKwh(this.hass, ids, start, end, MAX_KWH)));
      const hours = [];
      for (let t = start; t < end; t += HOUR) {
        const sun = S.get(t) ?? 0, sell = E.get(t) ?? 0;
        hours.push({ t, used: Math.max(0, sun - sell), buy: I.get(t) ?? 0, sell, sun,
          charge: C.get(t) ?? 0, discharge: D.get(t) ?? 0, known: S.has(t) || I.has(t) || E.has(t) });
      }
      this._stats = { start, battery: !!(cha.length || dis.length), hours };
    } catch (err) {
      console.warn("Mijn Slim Huis: statistieken niet op te halen", err);
    }
  }

  /** Gas per uur, alleen als het in het Energiedashboard staat. Eenheid zoals de meter telt: m³ of kWh. */
  async _loadGas(ids, start, end) {
    if (!ids.length) { this._gas = null; return; }
    try {
      const meta = await this.hass.callWS({ type: "recorder/get_statistics_metadata", statistic_ids: ids });
      const isKwh = (m) => m.unit_class === "energy" || /Wh$/.test(m.statistics_unit_of_measurement || "");
      // m³ en kWh zijn niet op te tellen: bij een mengeling telt de soort van de eerste meter
      const kind = meta.length ? isKwh(meta[0]) : false;
      const same = meta.filter((m) => isKwh(m) === kind).map((m) => m.statistic_id);
      const G = await hourlyKwh(this.hass, same, start, end, MAX_GAS);
      const hours = [];
      for (let t = start; t < end; t += HOUR) hours.push({ t, v: G.get(t) ?? 0 });
      this._gas = { unit: kind ? "kWh" : "m³", hours };
    } catch (err) {
      console.warn("Mijn Slim Huis: gas niet op te halen", err);
    }
  }

  // ---------- Nu ----------

  /** "Inkoop nu (25,8 ct)": met dynamische prijzen de prijs van nu erbij. */
  _netLabel(buying) {
    const c = this._config, ct = this._ctNow(buying ? c.buy : c.sell);
    return `${buying ? "Inkoop" : "Verkoop"} nu${ct === null ? "" : ` (${fx(ct, 1)} ct)`}`;
  }

  _tile(label, value, unit, meter, colour, key = "") {
    return html`<div class="tile ${key ? "clk" : ""}" @click=${() => key && this._openHist(key)}>
      <span class="lab">${label}</span>
      <div class="row"><span class="big" style=${colour ? `color:${colour}` : ""}>${value}</span><span class="unit">${unit}</span></div>
      <div class="meter">${meter}</div>
    </div>`;
  }

  /** Meter van 0 naar rechts, of vanuit het midden (net, batterij). De hele breedte is altijd MAX_W, dus 5000 W, en vanuit
   *  het midden 2500 W per kant: evenveel watt is overal een even lang balkje (Johan 27-12). */
  _bar(v, colour, centred = false) {
    const p = Math.min(centred ? 50 : 100, Math.abs(v) / MAX_W * 100);
    if (!centred) return html`<i style="left:0;width:${p}%;background:${colour}"></i>`;
    // recht tegen de nulstreep, rond aan de buitenkant
    return html`<i style="left:${v < 0 ? 50 - p : 50}%;width:${p}%;background:${colour};border-radius:${v < 0 ? "6px 0 0 6px" : "0 6px 6px 0"}"></i><b></b>`;
  }

  // ---------- cockpit: wijzers ----------

  /** Punt op de boog: t van 0 (linksonder) tot 1 (rechtsonder), 240 graden. */
  _pt(t, r) {
    const a = (150 + 240 * t) * Math.PI / 180;
    return [100 + r * Math.cos(a), 100 + r * Math.sin(a)];
  }

  _arc(t0, t1, r) {
    const [x0, y0] = this._pt(t0, r), [x1, y1] = this._pt(t1, r);
    return `M${x0.toFixed(2)} ${y0.toFixed(2)}A${r} ${r} 0 ${(t1 - t0) * 240 > 180 ? 1 : 0} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
  }

  /** Wijzer van min tot max; de boog kleurt van nul tot de waarde in `colour`. De hele boog is net als het balkje altijd
   *  5000 W, dus vanuit het midden 2500 W per kant (Johan 27-12). */
  // info: [getal, eenheid, onder nul] in de wijzerplaat boven de as; de wijzer gaat erachter langs (Johan 1-1-2027).
  // onder nul: "sell" (verkopen kost geld, boog gestreept) of "buy" (inkoop levert geld op, boog egaal), zie _underZero.
  // rim: kleuren van de zachte binnenrand, [links van nul, rechts van nul]; zonder rim de hele rand in `colour`.
  _gauge(label, v, min, max, colour, unit = "W", text = null, ends = ["0", "5 kW"], key = "", icon = null, info = null, rim = null) {
    const T = (x) => Math.min(1, Math.max(0, (x - min) / (max - min)));
    const t = T(v), tz = T(Math.min(max, Math.max(min, 0)));
    const neg = info?.[2], span = this._arc(Math.min(t, tz), Math.max(t, tz), 79);
    const ticks = [];
    for (let i = 0; i <= 20; i++) {
      const major = i % 5 === 0, [x0, y0] = this._pt(i / 20, major ? 54 : 59), [x1, y1] = this._pt(i / 20, 65);
      ticks.push(svg`<line x1=${x0} y1=${y0} x2=${x1} y2=${y1} stroke="var(--secondary-text-color)"
        stroke-width=${major ? 1.6 : 0.9} opacity=${major ? 0.9 : 0.5}></line>`);
    }
    // robuuste wijzer: driehoek van 16 breed bij de as naar een punt, getekend naar rechts en dan gedraaid.
    // De balk staat direct op de waarde; de wijzer gaat er met beperkte snelheid achteraan (zie _needles).
    const [lx, ly] = this._pt(0, 50), [rx, ry] = this._pt(1, 50);
    // bij een wijzer vanuit het midden krijgt het woord aan de actieve kant de kleur van die kant
    const endCol = (active) => (min < 0 && active && Math.abs(v) >= 10 ? `fill:${colour};font-weight:500` : "");
    return html`<div class="tile gauge clk" @click=${() => this._openHist(key)}>
      <svg viewBox="0 0 200 172" role="img" aria-label="${label}: ${text ?? watt(v)} ${unit}">
        <path d=${this._arc(0, 1, 79)} fill="none" stroke="var(--msh-field)" stroke-width="22"></path>
        ${Math.abs(t - tz) > 0.002 ? svg`<path d=${span} fill="none" stroke=${neg ? this._neg()[neg] : colour} stroke-width="22"></path>
          ${neg === "sell" ? svg`<path d=${span} fill="none" stroke="var(--msh-card)" stroke-width="22" stroke-dasharray="3 5" stroke-dashoffset="3"></path>` : nothing}` : nothing}
        ${(rim ?? [colour]).map((col, i, all) => svg`<path d=${this._arc(all.length > 1 ? (i ? tz : 0) : 0, all.length > 1 && !i ? tz : 1, 66.5)}
          fill="none" stroke=${col} stroke-width="5" opacity=".35"></path>`)}
        ${ticks}
        <text x=${lx - 4} y="160" class="end" text-anchor="middle" style=${endCol(v < 0)}>${ends[0]}</text>
        <text x=${rx + 4} y="160" class="end" text-anchor="middle" style=${endCol(v > 0)}>${ends[1]}</text>
        ${icon ? svg`<g transform="translate(90 148) scale(.83)">${typeof icon === "string" ? svg`<path d=${icon} fill="var(--primary-text-color)"></path>` : icon}</g>` : nothing}
        <g opacity=".85"><polygon class="needle" points="163,100 88,92 88,108" fill="var(--primary-text-color)"
          data-k=${key} data-v=${v} data-min=${min} data-max=${max} data-unit=${unit}></polygon>
        <circle cx="100" cy="100" r="11" fill="var(--primary-text-color)"></circle></g>
        <circle cx="100" cy="100" r="4" fill="var(--msh-card)"></circle>
        ${!info ? nothing : neg ? this._underZero(info) : info[1] === "%" ? svg`<text x="100" y="74" text-anchor="middle" class="gp">${info.join("")}</text>`
          : svg`<text x="100" y="70" text-anchor="middle" class="gp">${info[0]}</text><text x="100" y="81" text-anchor="middle" class="gp klein">${info[1]}</text>`}
        <text x="100" y="140" text-anchor="middle" class="gv" style=${colour ? `fill:${colour === SUN && !this.hass.themes?.darkMode ? SUN_TEXT_LIGHT : colour}` : ""}>${text ?? watt(v)}<tspan class="gu" dx="4">${unit}</tspan></text>
      </svg>
    </div>`;
  }

  /** Prijs onder nul: gevuld vlakje met wat het voor de bewoner betekent, dus zonder min (Johan 1-1-2027). */
  _underZero([n, unit, kind]) {
    const c = this._neg(), text = `fill:${c[`${kind}Text`]}`;
    return svg`<rect x="71" y="51" width="58" height="33" rx="6" fill=${c[kind]} stroke="var(--msh-card)" stroke-width="2"></rect>
      <text x="100" y="63" text-anchor="middle" class="nul" style=${text}>${kind === "sell" ? "Kost" : "Levert op"}</text>
      <text x="100" y="78" text-anchor="middle" class="nul ct" style=${text}>${n.replace(/^[−-]/, "")} ${unit}</text>`;
  }

  /** Batterijtje onder de wijzer, zo vol als het laadniveau: rood onder 20%, oranje tot 50%, lichtgroen tot 80%, daarboven
   *  groen (wens Johan 1-1-2027). Ook in het donker de felle kleuren, want het vlakje is klein. */
  _accu(soc) {
    const p = Math.min(100, Math.max(0, soc)), h = Math.max(3, 14 * p / 100);
    const col = levelColours(false, this._st(this._config.colourblind)?.state === "on")[p < 20 ? "d2" : p < 50 ? "d1" : p < 80 ? "g1" : "g2"];
    return svg`<path d="M9 1.5H15V4H9Z" fill="var(--primary-text-color)"></path>
      <rect class="accu" x="7" y=${20 - h} width="10" height=${h} fill=${col}></rect>
      <rect x="5.75" y="4.75" width="12.5" height="16.5" rx="2" fill="none" stroke="var(--primary-text-color)" stroke-width="1.5"></rect>`;
  }

  _cockpitView() {
    const c = this._config, tiles = [];
    const house = this._num(c.house);
    if (c.house && house !== null) tiles.push(this._gauge("Huis verbruikt nu", house, 0, MAX_W, "var(--msh-house)", "W", null, undefined, "house", ICON.house));
    const net = this._num(c.net);
    if (c.net && net !== null) {
      const ct = this._ctNow(net >= 0 ? c.buy : c.sell);   // prijs van nu, niet onder PRICE_MIN
      tiles.push(this._gauge(net >= 0 ? "Inkoop nu" : "Verkoop nu", net, -MAX_W / 2, MAX_W / 2, Math.round(net) === 0 ? ZERO : net >= 0 ? BUY : SELL_TEXT,
        "W", null, ["verkoop", "inkoop"], "net", ICON.grid, Math.abs(net) >= PRICE_MIN && ct !== null ? [fx(ct, 1), "ct", Math.round(ct * 10) >= 0 ? null : net < 0 ? "sell" : "buy"] : null, [SELL_TEXT, BUY]));   // zachte binnenrand per kant in zijn kleur
    }
    const sun = this._num(c.solar);
    if (c.solar && sun !== null) tiles.push(this._gauge("Zon levert nu", sun, 0, MAX_W, SUN, "W", null, undefined, "sun", ICON.sun));
    const bat = this._num(c.battery), soc = this._num(c.soc);
    if (c.battery && bat !== null) {
      const what = Math.abs(bat) < 10 ? "Batterij" : bat < 0 ? "Batterij laadt" : "Batterij ontlaadt";
      tiles.push(this._gauge(what, -bat, -MAX_W / 2, MAX_W / 2, Math.round(bat) === 0 ? ZERO : bat < 0 ? BATT_CHARGE : BATT_DISCHARGE,
        "W", null, ["ontladen", "laden"], "bat", soc === null ? ICON.battery : this._accu(soc), soc !== null ? [String(Math.round(soc)), "%"] : null, [BATT_DISCHARGE, BATT_CHARGE]));   // laden rechts
    } else if (c.soc && soc !== null) {
      tiles.push(this._gauge("Batterij", soc, 0, 100, BATT_DISCHARGE, "%", String(Math.round(soc)), ["0", "100"], "soc", this._accu(soc)));
    }
    if (!tiles.length) return nothing;
    return html`<section class="box hero cockpit" style="--n:${tiles.length}">${tiles}${this._switch()}</section>`;
  }


  // ---------- energiestroom ----------

  /** Zonsopkomst en -ondergang van vandaag uit sun.sun (next_rising/next_setting liggen soms morgen). */
  _sunTimes() {
    const sun = this.hass.states["sun.sun"], f = timeFmt(this.hass), now = Date.now();
    if (!sun) return null;
    const today = f.day(now);
    const fix = (t) => { if (t === null) return null; while (f.day(t) > today) t -= 86400000; return t; };
    const rise = fix(ms(sun.attributes.next_rising)), set = fix(ms(sun.attributes.next_setting));
    return rise && set && set > rise ? { rise, set } : null;
  }

  /** Weer: de eerste weather-entiteit (of config.weather), met verwachting per uur en per dag via
   *  weather/subscribe_forecast. */
  _weatherId() {
    const c = this._config;
    if (c.weather && this._st(c.weather)) return c.weather;
    // liefst een weerdienst met verwachting per uur (supported_features bit 2)
    const ids = Object.keys(this.hass?.states || {}).filter((id) => id.startsWith("weather."));
    return ids.find((id) => (this._st(id).attributes.supported_features || 0) & 2) || ids[0] || null;
  }

  _subscribeWeather() {
    const id = this._weatherId();
    if (!id || this._wxId === id || !this.hass?.connection?.subscribeMessage) return;
    this._unsubWeather();
    this._wxId = id; this._wx = { hourly: [], daily: [] };
    for (const kind of ["hourly", "daily"]) {
      this.hass.connection.subscribeMessage((m) => { this._wx = { ...this._wx, [kind]: m?.forecast || [] }; this.requestUpdate(); },
        { type: "weather/subscribe_forecast", forecast_type: kind, entity_id: id })
        .then((un) => { (this._wxUnsub = this._wxUnsub || []).push(un); })
        .catch(() => { /* deze weerdienst kent dit soort verwachting niet */ });
    }
  }

  _unsubWeather() { for (const un of this._wxUnsub || []) { try { un(); } catch (e) { /* al weg */ } } this._wxUnsub = []; this._wxId = null; }

  /** Weericoon in SVG (x, y = midden, k = schaal). */
  _wxIcon(cond, x, y, k, night) {
    const sunI = (x, y, k) => svg`${[0, 1, 2, 3, 4, 5, 6, 7].map((i) => { const a = i * Math.PI / 4;
        return svg`<line x1=${x + Math.cos(a) * 13 * k} y1=${y + Math.sin(a) * 13 * k} x2=${x + Math.cos(a) * 18 * k} y2=${y + Math.sin(a) * 18 * k}
          stroke=${SUN} stroke-width=${2.2 * k} stroke-linecap="round"></line>`; })}<circle cx=${x} cy=${y} r=${9 * k} fill=${SUN}></circle>`;
    const moonI = (x, y, k) => svg`<circle cx=${x} cy=${y} r=${10 * k} fill="#f4f1de"></circle><circle cx=${x + 5 * k} cy=${y - 4 * k} r=${9 * k} fill="#22325a"></circle>`;
    const cloudI = (x, y, k, fill = "#fff") => svg`<g fill=${fill}><ellipse cx=${x} cy=${y} rx=${16 * k} ry=${9 * k}></ellipse>
      <circle cx=${x - 6 * k} cy=${y - 6 * k} r=${8 * k}></circle><circle cx=${x + 5 * k} cy=${y - 8 * k} r=${10 * k}></circle></g>`;
    const drops = (x, y, k, snow) => svg`${[-8, 0, 8].map((d) => (snow
      ? svg`<circle cx=${x + d * k} cy=${y + 14 * k} r=${2 * k} fill="#fff"></circle>`
      : svg`<line x1=${x + d * k} y1=${y + 10 * k} x2=${x + (d - 3) * k} y2=${y + 17 * k} stroke="#8fc3ff" stroke-width=${2 * k} stroke-linecap="round"></line>`))}`;
    const c = String(cond || "");
    const sky = night || c === "clear-night" ? moonI : sunI;
    if (c === "sunny" || c === "clear-night") return sky(x, y, k);
    if (c === "partlycloudy") return svg`${sky(x - 6 * k, y - 6 * k, k * .9)}${cloudI(x + 4 * k, y + 4 * k, k)}`;
    if (c.includes("rain") || c === "pouring" || c === "lightning-rainy") return svg`${drops(x, y, k)}${cloudI(x, y, k, "#dfe5ee")}`;
    if (c.includes("snow")) return svg`${drops(x, y, k, true)}${cloudI(x, y, k, "#dfe5ee")}`;
    if (c === "fog") return svg`${[0, 6, 12].map((d) => svg`<line x1=${x - 16 * k} x2=${x + 16 * k} y1=${y - 6 * k + d * k} y2=${y - 6 * k + d * k}
      stroke="#e6ebf3" stroke-width=${2.4 * k} stroke-linecap="round"></line>`)}`;
    return cloudI(x, y, k, "#e6ebf3");
  }

  /** Gekozen huisje (select op Systeem): 1 modern, 2 hollands, 3 schuur, 4 aanbouw, 5 bungalow, 6 kasteel, 7 tent, 8 wit, 9 bouwsteentjes. */
  _houseStyle() {
    const st = this._st(this._config.house_style);
    return { modern: 1, hollands: 2, schuur: 3, aanbouw: 4, bungalow: 5, kasteel: 6, tent: 7, wit: 8, blokjes: 9 }[st?.state] || 3;
  }

  /** Breedte van het huisje links en rechts van het midden op de hoogte van de lijnen; de pijlpunt blijft er net buiten. */
  _houseSide() { return { 1: [66, 66], 2: [60, 60], 3: [78, 78], 4: [58, 72], 5: [80, 80], 6: [70, 70], 7: [46, 46], 8: [66, 66], 9: [82, 82] }[this._houseStyle()]; }

  /** Waar de zonnepijl eindigt: net boven het dak, per huisje. */
  _houseTip() { return { 1: [-17, -114], 2: [-22, -130], 3: [-14, -130], 4: [-30, -136], 5: [-10, -92], 6: [-8, -124], 7: [-6, -106], 8: [-8, -132], 9: [13, -91] }[this._houseStyle()]; }

  /** Huis in eigen eenheden: grond op y=0, midden op x=0 (geschaald met s). */
  _house(cx, cy, s, night, id, solar) {
    const v = this._houseStyle();
    const win = night ? `url(#${id}win)` : "#a9d3f0", frame = night ? "#8d9296" : "#fff",
      stoneFrame = night ? "#85827a" : "#e4e1d8";   // kozijnen: 's nachts grijs, alleen het glas geeft licht
    const dim = night ? "brightness(.62) saturate(.85)" : "none";
    // zonnepanelen als raster binnen vier hoeken (linksboven, rechtsboven, rechtsonder, linksonder)
    const grid = (c, rows, cols) => {
      if (!solar) return nothing;
      const lerp = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
      const at = (u, w) => lerp(lerp(c[0], c[1], u), lerp(c[3], c[2], u), w);
      const cells = [];
      for (let r = 0; r < rows; r++) for (let k = 0; k < cols; k++) {
        const g = .06, p = [at(k / cols + g / cols, r / rows + g / rows), at((k + 1) / cols - g / cols, r / rows + g / rows),
          at((k + 1) / cols - g / cols, (r + 1) / rows - g / rows), at(k / cols + g / cols, (r + 1) / rows - g / rows)];
        cells.push(svg`<polygon points=${p.map((q) => q.join(",")).join(" ")} fill="#1b2d4f" stroke="#6f93c4" stroke-width=".7"></polygon>`);
      }
      // panelen aan te tikken voor de geschiedenis van de zon, ook 's nachts of zonder opwek (Johan 25-12)
      return svg`<g class="clk" data-k="panels" @click=${() => this._openHist("sun")}><title>Zon: verloop bekijken</title>
        <polygon points=${c.map((q) => q.join(",")).join(" ")} fill="transparent"></polygon>${cells}</g>`;
    };
    // gedeelde details: schaduw onder de dakrand, spiegeling in het glas, vensterbank, voegen en struikjes
    const eave = (x, y, w, h = 5) => svg`<rect x=${x} y=${y} width=${w} height=${h} fill="#000" opacity=".16"></rect>`;
    const shine = (x, y, w, h) => night ? nothing
      : svg`<path d="M${x + w * .12} ${y + h} L${x + w * .5} ${y} H${x + w * .78} L${x + w * .4} ${y + h}Z" fill="#fff" opacity=".32"></path>`;
    const sill = (x, y, w, c = "#dfe3e6") => svg`<rect x=${x - 2} y=${y} width=${w + 4} height="2.6" fill=${night ? "#7b8084" : c}></rect>`;
    const joints = (x0, x1, y0, y1, row, len, c) => {
      let d = "";
      for (let y = y1 - row, r = 0; y >= y0 - .1; y -= row, r++) {
        d += `M${x0} ${y}H${x1}`;
        for (let x = x0 + (r % 2 ? len / 2 : len); x < x1 - 1; x += len) d += `M${x} ${y}v${row}`;
      }
      return svg`<path d=${d} stroke=${c} stroke-width=".7" fill="none"></path>`;
    };
    const bush = (x, k = 1, bloom = null) => svg`<g transform="translate(${x} 2) scale(${k})">
      <circle cx="-6" cy="-5" r="5.5" fill="#2f6b35"></circle><circle cx="6" cy="-5" r="5.5" fill="#2f6b35"></circle>
      <circle cx="0" cy="-8" r="7" fill="#3f8443"></circle><circle cx="-2" cy="-10" r="3.5" fill="#5aa055"></circle>
      ${bloom ? [[-6, -6], [1, -12], [5, -6], [0, -5]].map(([a, b]) => svg`<circle cx=${a} cy=${b} r="1.4" fill=${bloom}></circle>`) : nothing}</g>`;
    const door = (x, y, w, h) => svg`<rect x=${x - 2} y=${y - 2} width=${w + 4} height=${h + 2} fill="#fff" opacity=".85" rx="1"></rect>
      <rect x=${x} y=${y} width=${w} height=${h} fill="var(--msh-house)" rx="1"></rect>
      <rect x=${x + 3.5} y=${y + 4} width=${w - 7} height=${h * .3} rx="1" fill=${night ? "#ffd97a" : "#cfe6f5"}></rect>
      <rect x=${x + 3.5} y=${y + h * .5} width=${w - 7} height=${h * .38} rx="1" fill="#000" opacity=".12"></rect>
      <circle cx=${x + w - 2.6} cy=${y + h * .47} r="1.3" fill="#fff"></circle>
      <rect x=${x - 4} y="-2.5" width=${w + 8} height="4" rx="1" fill="#c4c8cc"></rect>`;
    let body, glass, front = nothing;   // front = voor de ramen langs (struikjes)
    if (v === 1) {            // modern: witte kubus met houten deel, plat dak met schuine panelen
      body = svg`<rect x="-66" y="-82" width="132" height="82" fill="#f6f4ef"></rect>
        <rect x="18" y="-82" width="48" height="82" fill="#9a6b45"></rect>
        <path d="M24 -82V0M30 -82V0M36 -82V0M42 -82V0M48 -82V0M54 -82V0M60 -82V0" stroke="#7d5536" stroke-width="1"></path>
        <path d="M27 -82V0M45 -82V0M57 -82V0" stroke="#b07f56" stroke-width="1"></path>
        <rect x="-66" y="-4" width="132" height="4" fill="#8d9299"></rect>
        ${eave(-66, -81, 132, 6)}
        <rect x="-72" y="-88" width="144" height="7" fill="#3b3f45"></rect><rect x="-72" y="-88" width="144" height="1.8" fill="#626870"></rect>
        ${solar ? [-60, -30, 0, 30].map((x) => svg`<polygon points="${x},-89 ${x + 26},-89 ${x + 22},-104 ${x + 4},-104" fill="#1b2d4f" stroke="#6f93c4" stroke-width=".8"></polygon>
          <path d="M${x + 13} -89V-104M${x + 2} -96.5H${x + 24}" stroke="#6f93c4" stroke-width=".6"></path>`) : nothing}
        ${door(-6, -40, 18, 40)}<rect x="-10" y="-43.5" width="26" height="3" fill="#3b3f45"></rect>`;
      glass = svg`${[[-58, -70, 56, 26, "#3b3f45"], [-58, -36, 40, 27, "#3b3f45"], [26, -66, 32, 40, "#5d3f27"]].map(([x, y, w, h, c]) =>
          svg`<rect x=${x} y=${y} width=${w} height=${h} fill=${win} stroke=${c} stroke-width="2"></rect>${shine(x + 1, y + 1, w - 2, h - 2)}`)}
        <path d="M-39 -70V-44M-21 -70V-44M-38 -36V-9" stroke="#3b3f45" stroke-width="1.6"></path><path d="M42 -66V-26" stroke="#5d3f27" stroke-width="1.6"></path>`;
      front = svg`${bush(-56, .8)}${bush(36, .75)}${bush(54, .95)}`;
    } else if (v === 2) {     // Hollands: baksteen, steil pannendak, witte kozijnen
      body = svg`<rect x="-60" y="-74" width="120" height="74" fill="#b4563c"></rect>
        ${joints(-60, 60, -72, 0, 6, 12, "#9c4632")}
        <rect x="-60" y="-5" width="120" height="5" fill="#7a3828"></rect>
        <path d="M-72 -72 L0 -138 L72 -72Z" fill="#3c4148"></path>
        ${[-126, -117, -108, -99, -90, -81].map((y) => { const w = (y + 138) * 72 / 66; return svg`<line x1=${-w} x2=${w} y1=${y} y2=${y} stroke="#2c3036" stroke-width="1.1"></line>`; })}
        ${grid([[-14, -125], [-2, -125], [-46, -80], [-60, -80]], 3, 2)}
        <path d="M-72 -72H72" stroke="#59626b" stroke-width="2.4" stroke-linecap="round"></path>
        ${eave(-60, -72, 120, 5)}
        ${[-50, 24].map((x) => svg`<rect x=${x} y="-66" width="28" height="4.5" fill="#8f3d2a"></rect>`)}
        <path d="M-15 -47 h30 l-3 -5 h-24z" fill="#2c3036"></path>${door(-10, -42, 20, 42)}`;
      glass = svg`${[[-48, -60], [26, -60]].map(([x, y]) => svg`<rect x=${x} y=${y} width="24" height="30" fill=${win} stroke=${frame} stroke-width="3"></rect>
          ${shine(x + 1, y + 1, 22, 28)}
          <path d="M${x + 12} ${y}v30M${x} ${y + 11}h24" stroke=${frame} stroke-width="2"></path>`)}
        <circle cx="0" cy="-96" r="7" fill=${win} stroke=${frame} stroke-width="2"></circle><path d="M0 -103v14M-7 -96h14" stroke=${frame} stroke-width="1.3"></path>`;
      front = svg`${[-49, 25].map((x) => svg`<rect x=${x} y="-28" width="26" height="5" rx="1" fill="#6d4c41"></rect>
          ${[3, 8, 13, 18, 23].map((d, i) => svg`<circle cx=${x + d} cy="-29.5" r="2.6" fill="#3f8443"></circle><circle cx=${x + d} cy="-31" r="1.6" fill=${i % 2 ? "#ffd54f" : "#f06292"}></circle>`)}`)}
        ${bush(-46, .85)}${bush(46, .85)}`;
    } else if (v === 3) {     // schuurwoning van opzij: lang zwart dak vol panelen, houten gevel
      body = svg`<rect x="-78" y="-62" width="156" height="62" fill="#2f3439"></rect>
        <path d=${Array.from({ length: 19 }, (_, i) => `M${-74 + i * 8} -62V0`).join("")} stroke="#3d444b" stroke-width="1.2"></path>
        <rect x="22" y="-60" width="32" height="60" fill="#9a6b45"></rect>
        <path d="M28 -60V0M34 -60V0M40 -60V0M46 -60V0" stroke="#7d5536" stroke-width="1"></path>
        <rect x="-78" y="-4" width="156" height="4" fill="#6b7178"></rect>
        <polygon points="-84,-60 84,-60 62,-122 -62,-122" fill="#1e2226"></polygon>
        ${eave(-78, -59, 156, 6)}
        ${grid([[-56, -116], [56, -116], [72, -68], [-72, -68]], 2, 6)}
        <path d="M-62 -122H62" stroke="#4a5259" stroke-width="2.5" stroke-linecap="round"></path>
        <path d="M-84 -60H84M-75 -59V-1" stroke="#7b858e" stroke-width="2.4" fill="none"></path>
        ${door(30, -40, 18, 40)}<circle cx="26" cy="-44" r="1.8" fill="#ffd97a"></circle>`;
      glass = svg`<rect x="-66" y="-50" width="80" height="42" fill=${win} stroke="#14171a" stroke-width="3"></rect>
        ${[-65, -45, -25, -5].map((x) => shine(x, -49, 18, 40))}
        <path d="M-46 -50V-8M-26 -50V-8M-6 -50V-8" stroke="#14171a" stroke-width="2.5"></path>
        <rect x="58" y="-50" width="14" height="30" fill=${win} stroke="#14171a" stroke-width="2.5"></rect>${shine(59, -49, 12, 28)}`;
      front = svg`<rect x="-68" y="-3.5" width="84" height="5" rx="1" fill="#b08a63"></rect>${bush(66, .85)}${bush(20, .5)}`;
    } else if (v === 5) {     // bungalow: breed en laag, één laag met een laag schilddak vol panelen
      body = svg`<rect x="-80" y="-50" width="160" height="50" fill="#e8dccb"></rect>
        ${joints(-80, 80, -48, 0, 6, 14, "#d6c7b1")}
        <rect x="-80" y="-6" width="160" height="6" fill="#a08f79"></rect>
        <polygon points="-92,-48 92,-48 62,-84 -62,-84" fill="#4a4f57"></polygon>
        ${eave(-80, -47, 160, 5)}
        ${grid([[-56, -80], [56, -80], [80, -53], [-80, -53]], 2, 6)}
        <path d="M-62 -84H62" stroke="#6b727b" stroke-width="2.5" stroke-linecap="round"></path>
        <path d="M-92 -48H92M-76 -47V-1M76 -47V-1" stroke="#f6f4ef" stroke-width="2.4" fill="none"></path>
        ${door(-9, -38, 18, 38)}`;
      glass = svg`${[-68, 20].map((x) => svg`<rect x=${x} y="-38" width="48" height="24" fill=${win} stroke=${frame} stroke-width="3"></rect>
          ${shine(x + 1, -37, 14, 22)}${shine(x + 17, -37, 14, 22)}${shine(x + 33, -37, 14, 22)}
          <path d="M${x + 16} -38v24M${x + 32} -38v24" stroke=${frame} stroke-width="2"></path>${sill(x, -13, 48, "#f6f4ef")}`)}`;
      front = svg`${bush(-60, .75, "#f06292")}${bush(-40, .65)}${bush(-22, .5, "#ffd54f")}${bush(26, .5, "#ffd54f")}${bush(44, .65)}${bush(62, .75, "#f06292")}`;
    } else if (v === 6) {     // kasteel: hoge burcht tussen twee torens met kantelen en spitse daken erachter, panelen op het dak
      const stone = "#a7a39a", dark = "#8a867d";
      const crenels = (x0, x1, y) => { const out = []; for (let x = x0; x < x1 - 1; x += 8) out.push(svg`<rect x=${x} y=${y - 7} width="5" height="7" fill=${stone}></rect>`); return out; };
      body = svg`<rect x="-46" y="-100" width="92" height="100" fill=${stone}></rect>
        ${joints(-46, 46, -96, 0, 12, 18, dark)}
        ${crenels(-46, 46, -100)}<rect x="-46" y="-101" width="92" height="3" fill="#bdb9b0"></rect>
        ${[-58, 58].map((x) => svg`<path d="M${x - 12} -118 L${x} -152 L${x + 12} -118Z" fill="#3f4a5a"></path><path d="M${x} -152 L${x + 12} -118 H${x + 3}Z" fill="#2f3846"></path>`)}
        ${[-72, 44].map((x) => svg`<rect x=${x} y="-118" width="28" height="118" fill=${stone}></rect>${joints(x, x + 28, -110, 0, 10, 14, dark)}
          <rect x=${x + 20} y="-118" width="8" height="118" fill="#000" opacity=".1"></rect>
          <rect x=${x - 2} y="-119" width="32" height="4" fill="#bdb9b0"></rect>${eave(x, -115, 28, 3)}`)}
        ${crenels(-72, -44, -118)}${crenels(44, 72, -118)}
        <path d="M-58 -151V-168M58 -151V-168" stroke="#eceff1" stroke-width="1.5"></path>
        <path d="M-58 -168 L-43 -163.5 L-58 -159Z M58 -168 L73 -163.5 L58 -159Z" fill="var(--msh-house)"></path>
        ${solar ? [-40, -14, 12].map((x) => svg`<polygon points="${x},-101 ${x + 24},-101 ${x + 20},-114 ${x + 4},-114" fill="#1b2d4f" stroke="#6f93c4" stroke-width=".8"></polygon>
          <path d="M${x + 12} -101V-114M${x + 2} -107.5H${x + 22}" stroke="#6f93c4" stroke-width=".6"></path>`) : nothing}
        <path d="M-14 0 V-30 A14 14 0 0 1 14 -30 V0Z" fill="var(--msh-house)"></path>
        <path d="M-7 0V-42M0 0V-44M7 0V-42" stroke="#000" stroke-opacity=".22" stroke-width="1.2"></path>
        <path d="M-13 -12H13M-13 -28H13" stroke="#3b3f45" stroke-width="2"></path><circle cx="4" cy="-20" r="1.6" fill="#3b3f45"></circle>
        <path d="M-15 0 V-30 A15 15 0 0 1 15 -30 V0" fill="none" stroke="#6f6b63" stroke-width="3.5"></path>`;
      glass = svg`<path d="M-8 -62 V-74 A8 8 0 0 1 8 -74 V-62Z" fill=${win} stroke=${stoneFrame} stroke-width="2"></path><path d="M0 -82V-62M-8 -71H8" stroke=${stoneFrame} stroke-width="1.3"></path>
        ${[-29, 29].map((x) => svg`<path d="M${x - 4} -62 V-72 A4 4 0 0 1 ${x + 4} -72 V-62Z" fill=${win} stroke=${stoneFrame} stroke-width="1.6"></path>`)}
        ${[-58, 58].map((x) => [-92, -56].map((y) => svg`<rect x=${x - 3} y=${y} width="6" height="16" rx="3" fill=${win} stroke="#6f6b63" stroke-width="1.4"></rect>`))}`;
      front = svg`<path d="M-72 0 V-46 Q-66 -40 -67 -28 Q-60 -26 -62 -14 Q-54 -12 -54 0Z" fill="#3f8443"></path>
        ${[[-70, -34], [-68, -20], [-63, -8], [-69, -7]].map(([x, y]) => svg`<circle cx=${x} cy=${y} r="3" fill="#5aa055"></circle>`)}
        ${bush(-28, .7)}${bush(28, .7)}${bush(60, .85)}`;
    } else if (v === 7) {     // tent: tentdoek met ingang, scheerlijnen, kampvuur en een los zonnepaneel ernaast
      body = svg`<path d="M-86 2 L-37 -45 M86 2 L37 -45" stroke="#cfd8dc" stroke-width="1"></path>
        <path d="M-86 4 v-7 M86 4 v-7" stroke="#6d4c41" stroke-width="2"></path>
        <polygon points="-74,0 0,-90 74,0" fill="#2e7d5b"></polygon>
        <polygon points="0,-90 74,0 30,0" fill="#256a4c"></polygon>
        <path d="M0 -90 L-52 0 M0 -90 L52 0" stroke="#1c5a40" stroke-width="1" opacity=".7"></path>
        <path d="M-8.2 -80 L0 -90 L8.2 -80 L0 -76Z" fill="#f2c94c"></path>
        <path d="M-74 0 L-69 -6 H69 L74 0Z" fill="#1c5a40"></path>
        <line x1="0" y1="-90" x2="0" y2="-100" stroke="#5d4037" stroke-width="2.5"></line>
        <path d="M0 -100 L12 -96.5 L0 -93Z" fill="var(--msh-house)"></path>
        <path d="M-74 0 L0 -90 L74 0" fill="none" stroke="#1c5a40" stroke-width="2.5" stroke-linejoin="round"></path>
        ${solar ? svg`<path d="M60 -8 L56 1 M84 -8 L88 1" stroke="#90a4ae" stroke-width="2"></path><polygon points="52,-30 86,-30 92,-6 58,-6" fill="#1b2d4f" stroke="#6f93c4" stroke-width="1"></polygon>
          <path d="M63.3 -30L69.3 -6M74.6 -30L80.6 -6M55 -18H89" stroke="#6f93c4" stroke-width=".7"></path>` : nothing}`;
      glass = svg`<polygon points="-22,0 0,-50 22,0" fill=${night ? `url(#${id}win)` : "#173f2e"}></polygon>
        <path d="M0 -50 L-30 0 H-20 Q-14 -22 0 -50 M0 -50 L30 0 H20 Q14 -22 0 -50" fill=${night ? "#256048" : "#3b9470"} stroke=${night ? "#a08a3c" : "#f2c94c"} stroke-width="1.2" stroke-linejoin="round"></path>`;
      front = svg`${night ? [20, 16, 12, 8].map((r) => svg`<circle cx="-56" cy="-4" r=${r} fill="#ffb300" opacity=".09"></circle>`) : nothing}
        <path d="M-65 4 L-47 -1 M-65 -1 L-47 4" stroke="#6d4c41" stroke-width="3.2" stroke-linecap="round"></path>
        <path d="M-56 -17 Q-48 -8 -51 -1 H-61 Q-64 -7 -59 -10 Q-58 -13 -56 -17Z" fill="#f57c00"></path><path d="M-56 -10 Q-52 -5 -54 -1 H-58.5 Q-60 -5 -56 -10Z" fill="#ffd54f"></path>`;
    } else if (v === 8) {     // wit huis: witte gevel met twee verdiepingen en een donker schilddak vol panelen
      body = svg`<rect x="-66" y="-78" width="132" height="78" fill="#fbfaf6"></rect>
        <rect x="-66" y="-40.5" width="132" height="2.5" fill="#e3e0d7"></rect>
        <rect x="-66" y="-7" width="132" height="7" fill="#8d9299"></rect>
        ${eave(-66, -77, 132, 5)}
        <polygon points="-76,-77 76,-77 46,-124 -46,-124" fill="#3f4650"></polygon>
        ${grid([[-42, -119], [42, -119], [64, -83], [-64, -83]], 2, 5)}
        <path d="M-46 -124H46" stroke="#626b76" stroke-width="2.5" stroke-linecap="round"></path>
        <path d="M-76 -77H76M-62 -76V-7M62 -76V-7" stroke="#b9bfc5" stroke-width="2.2" fill="none"></path>
        ${door(-10, -40, 20, 40)}<path d="M-17 -44 H17 L13 -49 H-13Z" fill="#3f4650"></path>
        ${[-15, 15].map((x) => svg`<circle cx=${x} cy="-32" r="1.6" fill="#ffd97a"></circle>`)}`;
      glass = svg`${[-52, 28].map((x) => [-67, -34].map((y) => svg`<rect x=${x} y=${y} width="24" height="19" fill=${win} stroke="#3f4650" stroke-width="1.8"></rect>
          ${shine(x + 1, y + 1, 22, 17)}<path d="M${x + 12} ${y}v19M${x} ${y + 6.5}h24" stroke="#3f4650" stroke-width="1.2"></path>${sill(x, y + 20, 24, "#cfd3d6")}`))}
        <rect x="-8" y="-67" width="16" height="15" fill=${win} stroke="#3f4650" stroke-width="1.8"></rect>${shine(-7, -66, 14, 13)}${sill(-8, -51, 16, "#cfd3d6")}`;
      front = svg`${bush(-52, .8, "#f06292")}${bush(-32, .7)}${bush(32, .7)}${bush(52, .8, "#f06292")}`;
    } else if (v === 9) {     // bouwsteentjes: gele muren, rood puntdak met lage aanbouw, groene luiken, schoorsteen en parasol
      const stud = (x, y, c, hi) => svg`<rect x=${x - 2.8} y=${y - 3.2} width="5.6" height="3.7" rx=".8" fill=${c}></rect><rect x=${x - 2.8} y=${y - 3.2} width="5.6" height="1.2" rx=".6" fill=${hi}></rect>`;
      const studs = (x0, x1, y, c, hi, step = 10) => { const out = []; for (let x = x0 + step / 2; x < x1; x += step) out.push(stud(x, y, c, hi)); return out; };
      const red = "#d5281f", redHi = "#ee5a4c", redLo = "#a81a14", green = "#1f7a3e", greenHi = "#4db36c", plate = "#2e8b3d", plateHi = "#57b263";
      const yellow = "#f6c21c", black = "#2a2d31";
      const shutter = (x, y, w, h) => svg`<rect x=${x} y=${y} width=${w} height=${h} fill=${green}></rect>
        <path d=${Array.from({ length: Math.floor(h / 3) - 1 }, (_, i) => `M${x + 1.2} ${y + 3 * (i + 1)}h${w - 2.4}`).join("")} stroke="#145a2c" stroke-width="1"></path>`;
      // puntdak van schuine dakstenen: elke laag loopt schuin toe en steekt een randje over de volgende uit
      const layers = [45, 37.5, 30, 22.5, 15].map((w, i) => [w, -58 - 11 * i]);
      const flower = (x, c) => svg`<path d="M${x} -2v-8" stroke=${green} stroke-width="1.6"></path><circle cx=${x - 2.4} cy="-11" r="2.2" fill=${c}></circle><circle cx=${x + 2.4} cy="-11" r="2.2" fill=${c}></circle>
        <circle cx=${x} cy="-13.4" r="2.2" fill=${c}></circle><circle cx=${x} cy="-8.8" r="2.2" fill=${c}></circle><circle cx=${x} cy="-11" r="1.3" fill="#fff3c4"></circle>`;
      body = svg`<rect x="-92" y="-2" width="184" height="7" rx="1" fill=${plate}></rect><rect x="-92" y="-2" width="184" height="1.6" fill=${plateHi}></rect>
        ${studs(-92, -82, -2, plate, plateHi)}${studs(82, 92, -2, plate, plateHi)}
        <rect x="-6" y="-58" width="86" height="56" fill=${yellow}></rect>${joints(-6, 80, -58, -2, 11.2, 22, "#d9a50f")}
        <rect x="43" y="-50" width="22" height="48" fill="#3a3f45"></rect>
        <rect x="46" y="-47" width="17" height="45" fill=${black} stroke="#50565d" stroke-width="1"></rect>
        <rect x="49" y="-43" width="11" height="13" fill=${night ? "#ffd97a" : "#a9d3f0"}></rect><path d="M54.5 -43v13M49 -36.5h11" stroke="#50565d" stroke-width="1.2"></path>
        <rect x="49" y="-24" width="11" height="17" fill="#1d2024"></rect><circle cx="60.8" cy="-26" r="1.1" fill="#d6dade"></circle>
        <polygon points="-6,-58 88,-58 82,-82 -6,-82" fill=${red}></polygon>
        <path d="M-6 -69.6H85M-6 -81.3H82" stroke=${redHi} stroke-width="1.4"></path><path d="M-6 -70.8H85.3M-6 -58.5H88" stroke=${redLo} stroke-width="1"></path>
        <path d="M10 -58v-11.5M26 -58v-11.5M42 -58v-11.5M58 -58v-11.5M74 -58v-11.5M18 -71v-11M34 -71v-11M50 -71v-11M66 -71v-11" stroke=${redLo} stroke-width=".8"></path>
        ${grid([[1, -79.5], [29, -79.5], [29, -61], [1, -61]], 2, 3)}${grid([[51, -79.5], [79, -79.5], [83, -61], [51, -61]], 2, 3)}
        ${studs(32.5, 47.5, -104, black, "#555b62", 7.5)}<rect x="32.5" y="-98" width="15" height="32" fill=${yellow}></rect>
        <path d="M32.5 -87h15M32.5 -76h15M40 -98v11M40 -76v10" stroke="#c99608" stroke-width=".8"></path><rect x="31.5" y="-104" width="17" height="7" fill=${black}></rect>
        ${eave(-6, -58, 86, 4)}
        <rect x="-80" y="-58" width="74" height="56" fill=${yellow}></rect>${joints(-80, -6, -58, -2, 11.2, 22, "#d9a50f")}
        <rect x="-8" y="-58" width="2" height="56" fill="#000" opacity=".12"></rect>
        ${layers.map(([w, y]) => svg`<polygon points="${-43 - w},${y} ${-43 + w},${y} ${-43 + w},${y - 1.8} ${-43 + w - 8.5},${y - 11} ${-43 - w + 8.5},${y - 11} ${-43 - w},${y - 1.8}" fill=${red}></polygon>
          <path d="M${-43 - w} ${y - 0.5}H${-43 + w}" stroke=${redLo} stroke-width="1"></path>
          <path d="M${-43 - w + 0.5} ${y - 2}L${-43 - w + 8.8} ${y - 10.8}" stroke=${redHi} stroke-width="1.3"></path>`)}
        <polygon points="-51,-113 -35,-113 -35,-114.8 -43,-125 -51,-114.8" fill=${red}></polygon>
        <path d="M-51 -113.5H-35" stroke=${redLo} stroke-width="1"></path><path d="M-50.5 -115L-43.2 -124.3" stroke=${redHi} stroke-width="1.3"></path>
        ${layers.slice(0, 4).map(([w, y]) => svg`<rect x=${-43 - w + 17} y=${y - 11.2} width=${2 * w - 34} height="11.3" fill=${black}></rect>`)}
        <path d="M-71 -58.5h56M-63.5 -69.3h41M-56 -80.3h26M-48.5 -91.3h11" stroke="#454a51" stroke-width=".9"></path>
        ${eave(-80, -58, 74, 4)}
        ${shutter(-72, -47, 13, 26)}${shutter(-27, -47, 13, 26)}<rect x="-59" y="-49" width="32" height="2.5" fill=${black}></rect><rect x="-59" y="-21" width="32" height="2.5" fill=${black}></rect>
        ${shutter(-3, -47, 9, 26)}${shutter(28, -47, 9, 26)}`;
      glass = svg`${[[-57, 28], [8, 18]].map(([x, w]) => svg`<rect x=${x} y="-45" width=${w} height="22.5" fill=${win} stroke=${frame} stroke-width="2.6"></rect>
        ${shine(x + 1.5, -43.5, w - 3, 19)}<path d="M${x + w / 2} -45v22.5M${x} -34h${w}" stroke=${frame} stroke-width="1.9"></path>`)}`;
      front = svg`${[[-74, "#d5281f"], [-65, "#ffe14d"], [-56, "#d5281f"], [-32, "#ffe14d"], [-23, "#d5281f"], [-1, "#d5281f"], [8, "#ffe14d"]].map(([x, c]) => flower(x, c))}
        <rect x="27" y="-10" width="15" height="8" fill="#f4f4f0"></rect><rect x="27" y="-10" width="15" height="1.6" fill="#fff"></rect><rect x="29" y="-15" width="5" height="5" rx=".8" fill="#ffe14d"></rect>
        <rect x="37" y="-36" width="2.4" height="27" fill="#e8eaec"></rect>
        <path d="M20.2 -33 Q38.2 -51 56.2 -33Z" fill="#fff"></path>
        <path d="M20.2 -33 Q26 -39.5 31 -40.8 L29 -33Z M38.2 -42 Q35.5 -39 35 -33 H41.5 Q41 -39 38.2 -42Z M56.2 -33 Q50.5 -39.5 45.5 -40.8 L47.5 -33Z" fill=${red}></path>
        <rect x="72.5" y="-7" width="4" height="5" fill="#7a4a2b"></rect>
        ${[[66, 17, -12], [67.8, 13.4, -18], [69.6, 9.8, -24], [71.4, 6.2, -30]].map(([x, w, y]) => svg`<rect x=${x} y=${y} width=${w} height="6" rx="1" fill=${green}></rect><rect x=${x} y=${y} width=${w} height="1.3" rx=".6" fill=${greenHi}></rect>`)}
        ${stud(74.5, -30, green, greenHi)}`;
    } else {                  // twee volumes: hoge kap met panelen en lage glazen aanbouw
      body = svg`<rect x="10" y="-44" width="62" height="44" fill="#e9e4da"></rect>${eave(12, -42, 60, 5)}
        <rect x="6" y="-49" width="70" height="7" fill="#3b3f45"></rect><rect x="6" y="-49" width="70" height="1.8" fill="#626870"></rect>
        <rect x="-58" y="-80" width="70" height="80" fill="#f3efe6"></rect>
        <rect x="-58" y="-5" width="130" height="5" fill="#8d9299"></rect>
        <path d="M-66 -78 L-23 -136 L20 -78Z" fill="#4a4f57"></path>
        ${[-124, -115, -106, -97, -88].map((y) => { const w = (y + 136) * 43 / 58; return svg`<line x1=${-23 - w} x2=${-23 + w} y1=${y} y2=${y} stroke="#393d44" stroke-width="1.1"></line>`; })}
        ${grid([[-28, -128], [-20, -128], [-52, -84], [-60, -84]], 3, 2)}
        <path d="M-66 -78H20" stroke="#6b727b" stroke-width="2.4" stroke-linecap="round"></path>
        ${eave(-58, -78, 70, 5)}
        ${door(-30, -40, 18, 40)}<rect x="-35" y="-46" width="28" height="3.5" fill="#3b3f45"></rect>`;
      glass = svg`<rect x="18" y="-36" width="48" height="31" fill=${win} stroke="#3b3f45" stroke-width="2"></rect>
        ${shine(19, -35, 15, 29)}${shine(35, -35, 15, 29)}${shine(50, -35, 15, 29)}
        <path d="M34 -36V-5M50 -36V-5" stroke="#3b3f45" stroke-width="2"></path>
        <rect x="-50" y="-70" width="18" height="20" fill=${win} stroke=${frame} stroke-width="2"></rect>${shine(-49, -69, 16, 18)}<path d="M-41 -70v20" stroke=${frame} stroke-width="1.5"></path>${sill(-50, -49, 18, "#c4c8cc")}
        <rect x="-7" y="-70" width="13" height="30" fill=${win} stroke=${frame} stroke-width="2"></rect>${shine(-6, -69, 11, 28)}<path d="M-7 -56h13" stroke=${frame} stroke-width="1.5"></path>${sill(-7, -39, 13, "#c4c8cc")}
        <path d="M-30 -104 l7 -9 l7 9z" fill=${win} stroke=${frame} stroke-width="1.5"></path>`;
      front = svg`${bush(-49, .85, "#f06292")}${bush(2, .7)}`;
    }
    return svg`<g transform="translate(${cx} ${cy}) scale(${s})">
      <ellipse cx="0" cy="4" rx="95" ry="8" fill="#000" opacity=".18"></ellipse>
      <g style="filter:${dim}">${body}</g>${glass}<g style="filter:${dim}">${front}</g></g>`;
  }

  /** Stalen hoogspanningsmast met isolatoren en twee draden naar de rand; 's nachts valt het maanlicht van links: linkerkant lichter,
   *  rechterkant en schoren donkerder. */
  _pylon(gx, cy, s, night) {
    const steel = night ? "#7a8692" : "#4d5862", shade = night ? "#55606b" : "#39434d", brace = night ? "#66727e" : "#2f3841";
    const glass = night ? "#6d8c9c" : "#8fc1d9", foot = night ? "#5f6367" : "#b9bcc0";
    const wire = (x, y) => svg`<path d="M${gx + x * s} ${cy + y * s} Q${(gx + x * s) / 2} ${cy + (y + 16) * s} 0 ${cy + (y + 4) * s}"
      fill="none" stroke=${night ? "#7a8692" : "#39424c"} stroke-opacity=".7" stroke-width=${1.4 * s}></path>`;
    return svg`${wire(-31, -64)}${wire(-22, -86)}<g transform="translate(${gx} ${cy}) scale(${s})">
      <ellipse cx="0" cy="3" rx="42" ry="6" fill="#000" opacity=".18"></ellipse>
      <rect x="-31" y="-4" width="12" height="5" fill=${foot}></rect><rect x="19" y="-4" width="12" height="5" fill=${foot}></rect>
      <path d="M-22 -11 L16 -36 M22 -11 L-16 -36 M-16 -36 L10 -59 M16 -36 L-10 -59 M-10 -59 L6 -76 M10 -59 L-6 -76 M-16 -36 H16 M-10 -59 H10"
        stroke=${brace} stroke-width="2.7" fill="none"></path>
      <path d="M0 -112 H3 L6 -74 L25 0" fill="none" stroke=${shade} stroke-width="4" stroke-linejoin="round"></path>
      <path d="M-25 0 L-6 -74 L-3 -112 H0" fill="none" stroke=${steel} stroke-width="4" stroke-linejoin="round"></path>
      <path d="M-34 -76 L0 -84 V-73 H-34Z M-25 -98 L0 -105 V-95 H-25Z" fill=${steel}></path>
      <path d="M34 -76 L0 -84 V-73 H34Z M25 -98 L0 -105 V-95 H25Z" fill=${shade}></path>
      ${[[-31, -73], [31, -73], [-22, -95], [22, -95]].map(([x, y]) => svg`<rect x=${x - 2} y=${y} width="4" height="9" rx="1.5" fill=${glass}></rect>`)}</g>`;
  }

  /** Witte thuisbatterij met laadvenster; soc = 0..1, bliksem tijdens het laden. */
  _homeBattery(bx, cy, s, soc, laden, night) {
    return svg`<g transform="translate(${bx} ${cy}) scale(${s})"><ellipse cx="0" cy="3" rx="38" ry="6" fill="#000" opacity=".18"></ellipse>
      <g style=${night ? "filter:brightness(.62) saturate(.85)" : ""}><rect x="-24" y="-3" width="48" height="4" fill="#8d9299"></rect>
        <rect x="-28" y="-94" width="56" height="92" rx="6" fill="#fbfaf6"></rect>
        <path d="M20 -94 h2 a6 6 0 0 1 6 6 v80 a6 6 0 0 1 -6 6 h-2z" fill="#dcdad2"></path></g>
      <rect x="-8" y="-85" width="12" height="8" rx="2" fill="#2b3138"></rect>
      <rect x="-17" y="-80" width="30" height="68" rx="4" fill="#2b3138"></rect>
      <rect x="-14" y=${-15 - 62 * soc} width="24" height=${62 * soc} rx="2" fill=${laden ? BATT_CHARGE : BATT_DISCHARGE}></rect>
      ${laden ? svg`<path transform="translate(-2 -46) scale(.85)" d="M3 -22 L-9 4 H1 L-3 24 L10 -4 H0 Z" fill="#fff"></path>` : nothing}</g>`;
  }

  /** De maan in de stand van vandaag: verlicht deel uit de maanfase (synodische maand vanaf de nieuwe maan van
   *  6 januari 2000), wassend rechts verlicht en afnemend links, zoals je hem in Nederland ziet. */
  _moon(cx, cy, r, now) {
    const SYN = 29.530588853 * 86400000, NEW = Date.UTC(2000, 0, 6, 18, 14);
    const p = (((now - NEW) % SYN) + SYN) % SYN / SYN;          // 0 nieuw, 0,5 vol
    const q = p < .5 ? p : 1 - p;                                 // gespiegeld naar wassend
    const rx = Math.abs(Math.cos(2 * Math.PI * q)) * r;
    const lit = `M${cx} ${cy - r} A${r} ${r} 0 0 1 ${cx} ${cy + r} A${rx} ${r} 0 0 ${q < .25 ? 0 : 1} ${cx} ${cy - r}Z`;
    return svg`<g transform=${p < .5 ? "" : `translate(${2 * cx} 0) scale(-1 1)`}>
      <circle cx=${cx} cy=${cy} r=${r * 2.2} fill="#f4f1de" opacity=${.05 + .1 * (1 - 2 * Math.abs(.5 - p))}></circle>
      <circle cx=${cx} cy=${cy} r=${r} fill="#f4f1de" opacity=".12"></circle>
      <path d=${lit} fill="#f4f1de"></path></g>`;
  }

  /** Prijs van nu in ct/kWh (sensor in EUR/kWh), of null. */
  _ctNow(id) { const v = id ? num(this._st(id)?.state) : null; return v === null ? null : v * 100; }

  /** Kerstboom met lampjes en een ster. */
  _tree(x, y, k, night) {
    const g = night ? "#1d5a33" : "#1f7a3e", lights = ["#ff5252", "#ffd54f", "#40c4ff", "#fff", "#ff80ab"];
    const dots = [[-6, -9], [3, -11], [7, -7], [-3, -16], [4, -19], [-5, -22], [1, -26], [-1, -13], [6, -14]];
    return svg`<g transform="translate(${x} ${y}) scale(${k})">
      <ellipse cx="0" cy="0.5" rx="9" ry="1.5" fill="#000" opacity=".15"></ellipse>
      <rect x="-1.6" y="-5" width="3.2" height="5" fill="#6d4c41"></rect>
      <path d="M-10 -5 L10 -5 L4 -13 L8 -13 L2.5 -21 L5.5 -21 L0 -31 L-5.5 -21 L-2.5 -21 L-8 -13 L-4 -13Z" fill=${g}></path>
      ${dots.map(([dx, dy], i) => svg`<circle cx=${dx} cy=${dy} r=${night ? 1.3 : 1} fill=${lights[i % lights.length]}
        opacity=${night ? 1 : .9}></circle>`)}
      <path d="M0 -35.5 L1.1 -32.8 L3.9 -32.6 L1.7 -30.9 L2.4 -28.2 L0 -29.7 L-2.4 -28.2 L-1.7 -30.9 L-3.9 -32.6 L-1.1 -32.8Z" fill="#ffd54f"></path>
    </g>`;
  }

  /** Vlaggenmast met de Nederlandse vlag en een oranje wimpel (Koningsdag). */
  _flag(x, y, k) {
    return svg`<g transform="translate(${x} ${y}) scale(${k})">
      <ellipse cx="0" cy="0.5" rx="4" ry="1" fill="#000" opacity=".15"></ellipse>
      <line x1="0" y1="0" x2="0" y2="-38" stroke="#eceff1" stroke-width="1.2"></line><circle cx="0" cy="-38.5" r="1" fill="#ffd54f"></circle>
      <rect x="0.6" y="-37" width="15" height="3.4" fill="#ae1c28"></rect><rect x="0.6" y="-33.6" width="15" height="3.4" fill="#fff"></rect>
      <rect x="0.6" y="-30.2" width="15" height="3.4" fill="#21468b"></rect>
      <path d="M0.6 -26 L18 -24.6 L0.6 -23.2Z" fill="#ff7f00"></path>
    </g>`;
  }

  /** Pakjes voor het huis (5 december); x = linkerkant van de stapel, y = grond. */
  _presents(x, y, k) {
    const box = (bx, w, h, c, r) => svg`<rect x=${bx} y=${-h} width=${w} height=${h} rx="1" fill=${c}></rect>
      <rect x=${bx + w / 2 - 1.3} y=${-h} width="2.6" height=${h} fill=${r}></rect><rect x=${bx} y=${-h / 2 - 1.3} width=${w} height="2.6" fill=${r}></rect>
      <path d="M${bx + w / 2} ${-h} c-4 -5 -7 -1 0 0 c7 -1 4 -5 0 0" fill="none" stroke=${r} stroke-width="1.6"></path>`;
    return svg`<g transform="translate(${x} ${y}) scale(${k})">
      <ellipse cx="18" cy="1.5" rx="22" ry="2.5" fill="#000" opacity=".15"></ellipse>
      ${box(0, 16, 16, "#e53935", "#ffd54f")}${box(17, 13, 11, "#1e88e5", "#fff")}${box(4, 10, 9, "#8e24aa", "#ffd54f")}
    </g>`;
  }

  /** Paashaas, zittend, van opzij. */
  _bunny(x, y, k, night) {
    const fur = night ? "#8d7b6a" : "#b89f86", ear = "#f3b8c4";
    return svg`<g transform="translate(${x} ${y}) scale(${k})">
      <ellipse cx="0" cy="0.5" rx="7" ry="1.3" fill="#000" opacity=".15"></ellipse>
      <ellipse cx="-1" cy="-5" rx="6" ry="5" fill=${fur}></ellipse><circle cx="-6.5" cy="-4" r="1.8" fill="#fff"></circle>
      <circle cx="4" cy="-10.5" r="3.4" fill=${fur}></circle>
      <ellipse cx="3" cy="-17.5" rx="1.3" ry="4.5" fill=${fur} transform="rotate(-12 3 -17.5)"></ellipse>
      <ellipse cx="5.6" cy="-17" rx="1.3" ry="4.5" fill=${fur} transform="rotate(14 5.6 -17)"></ellipse>
      <ellipse cx="5.6" cy="-17" rx=".5" ry="3" fill=${ear} transform="rotate(14 5.6 -17)"></ellipse>
      <circle cx="5.4" cy="-11" r=".6" fill="#222"></circle><circle cx="7.3" cy="-10" r=".6" fill="#e57373"></circle>
      <ellipse cx="3" cy="-0.6" rx="2.6" ry="1" fill=${fur}></ellipse>
    </g>`;
  }

  /** Paasei in het gras. */
  _egg(x, y, k, c, rot) {
    return svg`<g transform="translate(${x} ${y}) rotate(${rot}) scale(${k})">
      <ellipse cx="0" cy="0" rx="5" ry="6.6" fill=${c} stroke="#fff" stroke-width=".8"></ellipse>
      <path d="M-4.9 -0.8 Q-2.5 -2.6 0 -0.8 T4.9 -0.8" stroke="#fff" stroke-width="1.1" fill="none"></path>
    </g>`;
  }

  /** Pompoen met gezicht (halloween); 's avonds brandt er een lichtje in. */
  _pumpkin(x, y, k, night) {
    const glow = night ? "#ffe082" : "#3e2723";
    return svg`<g transform="translate(${x} ${y}) scale(${k})">
      <ellipse cx="0" cy="0.5" rx="9" ry="1.5" fill="#000" opacity=".15"></ellipse>
      ${night ? svg`<circle cx="0" cy="-6" r="13" fill="#ffb300" opacity=".18"></circle>` : nothing}
      <ellipse cx="-3.6" cy="-6" rx="4.6" ry="6" fill="#e66a00"></ellipse><ellipse cx="3.6" cy="-6" rx="4.6" ry="6" fill="#e66a00"></ellipse>
      <ellipse cx="0" cy="-6" rx="4.8" ry="6.3" fill="#f57c00"></ellipse>
      <path d="M-0.6 -12 q0 -3 2.2 -3.6" stroke="#4e7a2e" stroke-width="1.4" fill="none" stroke-linecap="round"></path>
      <path d="M-4.5 -8 l1.6 -2.2 l1.6 2.2Z M1.3 -8 l1.6 -2.2 l1.6 2.2Z M-4.6 -4.6 q4.6 3.6 9.2 0 l-1.6 .9 l-1 -1 l-1 1.2 l-1 -1.2 l-1 1.2 l-1 -1.2 l-1 1Z" fill=${glow}></path>
    </g>`;
  }

  /** Ligbedje met parasol (bij hitte). */
  _lounger(x, y, k, night) {
    return svg`<g transform="translate(${x} ${y}) scale(${k})" opacity=${night ? .8 : 1}>
      <ellipse cx="0" cy="0.5" rx="13" ry="1.8" fill="#000" opacity=".15"></ellipse>
      <line x1="-2" y1="0" x2="-4" y2="-27" stroke="#eceff1" stroke-width="1"></line>
      <path d="M-18 -21 Q-4 -34 10 -27 Z" fill="#e53935"></path>
      <path d="M-13.3 -24.6 Q-8 -30.5 -3 -30 L-4 -27.6Z M-1.6 -29.6 Q3 -30 6 -28.4 L-4.1 -27.3Z" fill="#fff"></path>
      <path d="M-11 -2.5 L6 -2.5 L11 -9" stroke="#90a4ae" stroke-width="1" fill="none"></path>
      <path d="M-11 -4 L6 -4 L11 -10.5" stroke="#4fc3f7" stroke-width="2.2" fill="none" stroke-linejoin="round" stroke-linecap="round"></path>
      <path d="M-9.5 -2.5 L-10.5 0 M4.5 -2.5 L5.5 0" stroke="#90a4ae" stroke-width="1"></path>
      <rect x="-15" y="-4" width="2.6" height="4" rx=".5" fill="#ffd54f"></rect>
    </g>`;
  }

  /** Vleermuis (halloween). */
  _bat(x, y, k, night) {
    return svg`<path transform="translate(${x} ${y}) scale(${k * 1.6})" fill=${night ? "#1a1f2b" : "#263238"} stroke=${night ? "#6b7b96" : "none"} stroke-width=".4" opacity=".95"
      d="M0 -1.5 C2 -4 6 -5 11 -2.5 C9 -1.5 8.5 0 8.6 1.4 C7 .2 5.5 .2 4.2 1.6 C3.2 .4 1.6 .3 0 1.8 C-1.6 .3 -3.2 .4 -4.2 1.6 C-5.5 .2 -7 .2 -8.6 1.4 C-8.5 0 -9 -1.5 -11 -2.5 C-6 -5 -2 -4 0 -1.5Z"></path>`;
  }

  /** Vuurpijl die openspat (nieuwjaar). */
  _burst(x, y, r, c, night) {
    const rays = [];
    for (let i = 0; i < 14; i++) {
      const a = i / 14 * Math.PI * 2, ca = Math.cos(a), sa = Math.sin(a);
      rays.push(svg`<line x1=${x + ca * r * .3} y1=${y + sa * r * .3} x2=${x + ca * r} y2=${y + sa * r} stroke=${c} stroke-width=${r / 18}
        stroke-linecap="round"></line><circle cx=${x + ca * r * 1.12} cy=${y + sa * r * 1.12} r=${r / 22} fill="#fff"></circle>`);
    }
    return svg`<g opacity=${night ? 1 : .85}><circle cx=${x} cy=${y} r=${r * .18} fill="#fff" opacity=".9"></circle>${rays}</g>`;
  }

  /** Sinterklaas op zijn witte paard, klein (ver weg). (x, y) = waar de hoeven de heuvel raken. */
  _sint(x, y, k, night) {
    const white = night ? "#d9dee6" : "#f7f7f4", edge = night ? "#8f9aa8" : "#c4ccd4", red = "#c62828", gold = "#e0b43a";
    return svg`<g transform="translate(${x} ${y}) scale(${k})" opacity=${night ? .85 : 1}>
      <ellipse cx="0" cy="0.6" rx="11" ry="1.6" fill="#000" opacity=".15"></ellipse>
      <g stroke=${edge} stroke-width=".5">
        <path d="M-9 -12 Q-14 -9 -12.5 -3.5 Q-11 -8 -8.5 -10Z" fill=${white}></path>
        <path d="M-6.5 -8 L-7.2 0 M-4 -8 L-3.6 0 M4 -8 L4.6 0 M6.4 -8.5 L7.6 -0.2" stroke=${white} stroke-width="1.5" stroke-linecap="round"></path>
        <ellipse cx="0" cy="-11" rx="9" ry="4.4" fill=${white}></ellipse>
        <path d="M5.5 -13 L9 -20.5 L12 -19.5 L9.5 -11.5Z" fill=${white}></path>
        <ellipse cx="12.2" cy="-19.6" rx="3.6" ry="1.9" transform="rotate(28 12.2 -19.6)" fill=${white}></ellipse>
      </g>
      <path d="M-3.5 -14.5 L3.5 -14.5 L2 -24 L-1.6 -24Z" fill=${red}></path>
      <path d="M1.5 -14.5 L2.6 -9.5" stroke=${red} stroke-width="1.6" stroke-linecap="round"></path>
      <circle cx="0.4" cy="-25.6" r="1.7" fill="#f1c9a5"></circle>
      <ellipse cx="0.9" cy="-24.4" rx="1.7" ry="1.6" fill="#fff"></ellipse>
      <path d="M-1.2 -27 L2 -27 L0.4 -32Z" fill=${red}></path>
      <path d="M-1.2 -27.2 L2 -27.2" stroke=${gold} stroke-width=".6"></path>
      <path d="M4.2 -13 L5.4 -32 M5.4 -32 q1.8 -.6 1.6 1.2" stroke=${gold} stroke-width=".9" fill="none" stroke-linecap="round"></path>
    </g>`;
  }

  /** De energiestroom als plaatje: lucht (dag/nacht), gras, net links, huis midden, batterij rechts, weer bovenin.
   *  Alleen de woorden inkoop, verkoop, laden en ontladen (Johan 19-12). */
  _flowSvg(W, H, m, P) {
    const s = m.s, hz = m.hz, cx = m.hx, cy = m.hy, bx = m.bx, gx = m.gx, id = `s${W}`;
    const night = P.night, f = timeFmt(this.hass);
    const sky = night ? ["#071026", "#0f1d42", "#24345f"] : ["#2f74c8", "#5fa3e6", "#cfe7f8"];
    const grass = night ? ["#1f3d27", "#122717", "#0b190f"] : ["#7fbf5a", "#4f9a3f", "#2f6e2c"];
    const out = [];
    let seed = 3; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    // lucht
    out.push(svg`<rect width=${W} height=${hz + 2} fill="url(#${id}sky)"></rect>`);
    const behindClouds = out.length;   // de zon komt hier, achter de wolken
    if (night) {
      for (let i = 0; i < 70 * W / 1000; i++) {
        out.push(svg`<circle cx=${rnd() * W} cy=${rnd() * (hz - 30 * s)} r=${[.6, .8, 1, 1.3][Math.floor(rnd() * 4)] * s} fill="#fff" opacity=${.35 + rnd() * .6}></circle>`);
      }
    } else if (!["sunny", "clear-night"].includes(P.cond)) {
      for (const [x, y, k] of m.clouds) {
        out.push(svg`<g opacity=".9" fill="#fff"><ellipse cx=${x} cy=${y} rx=${38 * k * s} ry=${13 * k * s}></ellipse>
          <ellipse cx=${x - 16 * k * s} cy=${y - 8 * k * s} rx=${18 * k * s} ry=${13 * k * s}></ellipse>
          <ellipse cx=${x + 10 * k * s} cy=${y - 12 * k * s} rx=${20 * k * s} ry=${15 * k * s}></ellipse></g>`);
      }
    }
    // zonneboog met op- en ondergang
    const ay = hz - 26 * s, qx = W / 2, qy = 2 * m.peak - ay;
    const onArc = (t) => [(1 - t) ** 2 * m.ax0 + 2 * (1 - t) * t * qx + t * t * m.ax1, (1 - t) ** 2 * ay + 2 * (1 - t) * t * qy + t * t * ay];
    if (P.sunTimes) {
      out.push(svg`<path d="M${m.ax0} ${ay} Q${qx} ${qy} ${m.ax1} ${ay}" fill="none" stroke="#fff" stroke-opacity=".35"
        stroke-width=${1.5 * s} stroke-dasharray="${2 * s} ${6 * s}"></path>`);
      for (const [x, t] of [[m.ax0, P.sunTimes.rise], [m.ax1, P.sunTimes.set]]) {
        out.push(svg`<circle cx=${x} cy=${ay} r=${3.5 * s} fill="#fff" fill-opacity=".8"></circle>
          <text x=${x} y=${ay - 10 * s} text-anchor="middle" font-size=${12 * s} fill="#fff" fill-opacity=".85">${f.hm(t)}</text>`);
      }
    }
    if (night) {
      const [mx, my] = m.moon;
      out.push(this._moon(mx, my, 16 * s, Date.now()));
    }
    if (P.festive.includes("halloween")) {
      for (const [bx_, by, k] of [[.3, .45, 1], [.38, .33, .75], [.62, .52, .9]]) out.push(this._bat(W * bx_, hz * by, k * s, night));
    }
    if (P.festive.includes("nieuwjaar")) {
      for (const [fx_, fy, r, c] of [[.3, .5, 30, "#ffd54f"], [.55, .38, 24, "#f06292"], [.72, .62, 26, "#4fc3f7"], [.44, .72, 16, "#aed581"]]) {
        out.push(this._burst(W * fx_, hz * fy, r * s, c, night));
      }
    }
    // zon (achter de wolken en de heuvels): de boog loopt aan beide kanten door tot onder de horizon, zodat de zon
    // bij op- en ondergang half achter de heuvel staat in plaats van erboven te zweven
    let sunAt = null;
    if (!night && P.sunTimes) {
      const u = Math.min(1, Math.max(0, (Date.now() - P.sunTimes.rise) / (P.sunTimes.set - P.sunTimes.rise)));
      const drop = 24 * s, D = 2 * (ay - qy), e = (-1 + Math.sqrt(1 + 2 * drop / D)) / 2;   // 2e(1+e)D = drop
      sunAt = onArc(-e + u * (1 + 2 * e));
      const [sx, sy] = sunAt;
      out.splice(behindClouds, 0, svg`<circle cx=${sx} cy=${sy} r=${60 * s} fill="url(#${id}glow)"></circle>
        <circle cx=${sx} cy=${sy} r=${15 * s} fill=${SUN} stroke="#fff3c4" stroke-width=${3 * s}></circle>`);
    }
    // heuvels en gras
    out.push(svg`<path d="M0 ${hz} C${W * .15} ${hz - 26 * s} ${W * .3} ${hz - 8 * s} ${W * .45} ${hz - 18 * s} S${W * .8} ${hz - 30 * s} ${W} ${hz - 10 * s} V${hz + 4} H0Z"
        fill=${night ? "#16301d" : grass[1]} opacity=".85"></path>
      <rect y=${hz} width=${W} height=${H - hz} fill="url(#${id}gr)"></rect>
      <path d="M0 ${hz + 28 * s} C${W * .2} ${hz + 10 * s} ${W * .35} ${hz + 40 * s} ${W * .55} ${hz + 24 * s} S${W * .85} ${hz + 12 * s} ${W} ${hz + 30 * s} V${H} H0Z" fill=${grass[1]} opacity=".55"></path>
      <path d="M0 ${H - 30 * s} C${W * .25} ${H - 55 * s} ${W * .6} ${H - 20 * s} ${W} ${H - 48 * s} V${H} H0Z" fill=${grass[2]} opacity=".7"></path>`);
    // feestelijk: klein en ver weg op de achterste heuvel; paaseieren vooraan in het gras
    const fe = P.festive;
    if (fe.includes("sint")) out.push(this._sint(W * .706, hz - 25 * s, .95 * s, night));
    if (fe.includes("kerst")) out.push(this._tree(W * .3, hz - 14.7 * s, 1.1 * s, night));
    if (fe.includes("koningsdag")) out.push(this._flag(W * .3, hz - 14.7 * s, 1.1 * s));
    if (fe.includes("halloween")) out.push(this._pumpkin(W * .3, hz - 14.7 * s, 1.1 * s, night));
    if (fe.includes("zomer")) out.push(this._lounger(W * .3, hz - 14.7 * s, 1.15 * s, night));
    if (fe.includes("pasen")) {
      out.push(this._bunny(W * .706, hz - 25 * s, 1 * s, night));
      for (const [ex, ey, c, r] of [[.07, 26, "#f06292", -20], [.16, 14, "#ffd54f", 15], [.37, 16, "#4fc3f7", -8], [.63, 12, "#aed581", 12], [.9, 22, "#ba68c8", -15]]) {
        out.push(this._egg(W * ex, H - ey * s, s, c, r));
      }
    }
    for (let i = 0; i < 60 * W / 1000; i++) {
      const x = rnd() * W, y = hz + 20 * s + rnd() * (H - hz - 26 * s);
      out.push(svg`<path d="M${x} ${y} l${-2 * s} ${-7 * s} M${x} ${y} l${2 * s} ${-8 * s}" stroke=${grass[0]} stroke-width=${1.2 * s} opacity=".6"></path>`);
    }
    // lijnen
    const hw = 120 * s, hh = 78 * s, ly = cy - 40 * s;
    const width = (w) => (3 + 12 * Math.sqrt(Math.min(Math.abs(w), 5000) / 5000)) * s;
    const rim = 3 * s;   // dunne witte rand om lijnen en pijlpunten (leesbaarheid)
    const arrow = (x0, x1, col, w) => {
      const sw = width(w), d = x1 > x0 ? 1 : -1, L = Math.max(16 * s, sw * 1.9), half = Math.max(8 * s, sw * 1.3), b = x1 - d * L;
      const pts = `${x1},${ly} ${b},${ly - half} ${b},${ly + half}`;
      return svg`<g stroke="#fff" stroke-width=${rim} stroke-linejoin="round" stroke-linecap="round">
          <line x1=${x0} y1=${ly} x2=${b + d} y2=${ly} stroke-width=${sw + rim}></line><polygon points=${pts} fill="#fff"></polygon></g>
        <line x1=${x0} y1=${ly} x2=${b + d} y2=${ly} stroke=${col} stroke-width=${sw} stroke-linecap="round"></line>
        <polygon points=${pts} fill=${col}></polygon>`;
    };
    // waarde-labels: licht thema wit vlak met donkerdere tekstkleur (leesbaar op wit), donker thema donker vlak
    const light = !this.hass.themes?.darkMode;
    const pill = (x, y, text, col, key = "") => {
      const w = (text.length * 10 + 26) * s;
      const tc = light ? ({ [SUN]: SUN_TEXT_LIGHT, [SELL_TEXT]: SELL, "#c3a6ee": SELL, [BATT_CHARGE]: "#d81b60", [BATT_DISCHARGE]: "#00897b" }[col] || col) : col;
      return svg`<g class="clk" @click=${() => key && this._openHist(key)}><rect x=${x - w / 2} y=${y - 17 * s} width=${w} height=${34 * s} rx=${17 * s}
          fill=${light ? "#fff" : "#0b1220"} fill-opacity=${light ? .92 : .55} stroke=${col} stroke-opacity=".8" stroke-width="2"></rect>
        <text x=${x} y=${y + 6 * s} text-anchor="middle" font-size=${17 * s} font-weight="700" fill=${tc}>${text}</text></g>`;
    };
    const word = (x, y, t) => svg`<text x=${x} y=${y} text-anchor="middle" font-size=${13 * s} font-weight="500" fill="#fff" fill-opacity=".92"
      style="paint-order:stroke" stroke="#000" stroke-opacity=".25" stroke-width=${3 * s}>${t}</text>`;
    const link = (nx, w, col, tcol, intoHouse, label, sub = null, key = "") => {
      const sg = nx > cx ? 1 : -1, he = cx + sg * (this._houseSide()[sg > 0 ? 1 : 0] + 8) * s, ne = nx - sg * 36 * s, mid = (he + ne) / 2;
      out.push(intoHouse ? arrow(ne, he, col, w) : arrow(he, ne, col, w), pill(mid, ly - 30 * s, `${watt(w)} W`, tcol, key), word(mid, ly + 30 * s, label));
      if (sub) out.push(svg`<text x=${mid} y=${ly + 47 * s} text-anchor="middle" font-size=${12 * s} fill="#fff" fill-opacity=".8"
        style="paint-order:stroke" stroke="#000" stroke-opacity=".25" stroke-width=${3 * s}>${sub}</text>`);
    };
    // zon (of 's nachts de maan) zelf aan te tikken, ook zonder opwek; komt helemaal bovenop, want wolken en
    // het weervlak kunnen ervoor staan
    const sky2 = night ? m.moon : sunAt;
    const skyTap = P.solar && sky2 ? svg`<circle class="clk" data-k="sky" cx=${sky2[0]} cy=${sky2[1]} r=${30 * s} fill="transparent"
      @click=${() => this._openHist("sun")}><title>Zon: verloop bekijken</title></circle>` : nothing;
    // zon met lijn naar de panelen
    if (sunAt) {
      const [sx, sy] = sunAt;
      let lift = 0;            // bij lage zon loopt de pijl bijna vlak: label erboven in plaats van eroverheen
      if (P.sun !== null) {
        if (P.sun >= 10) {
          const [tx, ty] = this._houseTip(), ex = cx + tx * s, ey = cy + ty * s, sw = width(P.sun), half = Math.max(8 * s, sw * 1.3);
          // begint net buiten de zonneschijf (straal 16,5 met rand), in de richting van het dak
          const vx = ex - sx, vy = ey - 60 * s - sy, L = Math.hypot(vx, vy) || 1, r0 = 22 * s + (sw + rim) / 2;
          lift = 34 * s * Math.max(0, 1 - Math.max(0, vy) / (Math.abs(vx) || 1));
          const at = (r) => `${sx + vx / L * r} ${sy + vy / L * r}`;
          const d = `M${at(r0)} C${at(r0 + L * .3)} ${ex} ${ey - 60 * s} ${ex} ${ey - 18 * s}`;
          const pts = `${ex},${ey} ${ex - half},${ey - 18 * s} ${ex + half},${ey - 18 * s}`;
          out.push(svg`<path d=${d} fill="none" stroke="#fff" stroke-width=${sw + rim} stroke-linecap="round"></path>
            <polygon points=${pts} fill="#fff" stroke="#fff" stroke-width=${rim} stroke-linejoin="round"></polygon>
            <path d=${d} fill="none" stroke=${SUN} stroke-width=${sw} stroke-linecap="round"></path>
            <polygon points=${pts} fill=${SUN}></polygon>`);
        }
        if (P.sun >= 10) out.push(pill(sx + (sx < W / 2 ? 80 : -80) * s, sy - 2 * s - lift, `${watt(P.sun)} W`, SUN, "sun"));   // onder 10 W geen label
      }
    }
    const onTop = [];      // labels die over huis en mast heen mogen vallen (telefoon, kampvuur bij de tent)
    if (P.net !== null && P.calm) {
      // rond nul op de meter: inkoop en verkoop allebei als dunne pijl, zodat er niets omklapt of verdwijnt (Johan 1-1-2027)
      const he = cx - (this._houseSide()[0] + 8) * s, ne = gx + 36 * s, mid = (he + ne) / 2, grey = light ? "#6b757d" : "#a9b3ba";
      const thin = (x0, x1, y, col, off) => {
        const d = x1 > x0 ? 1 : -1, b = x1 - d * 13 * s, pts = `${x1},${y} ${b},${y - 6 * s} ${b},${y + 6 * s}`;
        return svg`<g opacity=${off ? .5 : 1}><g stroke="#fff" stroke-width=${2.5 * s} stroke-linejoin="round">
            <line x1=${x0} y1=${y} x2=${b} y2=${y} stroke-width=${5.5 * s} stroke-linecap="round"></line><polygon points=${pts} fill="#fff"></polygon></g>
          <line x1=${x0} y1=${y} x2=${b + d} y2=${y} stroke=${col} stroke-width=${3 * s} stroke-linecap="round"></line>
          <polygon points=${pts} fill=${col}></polygon></g>`;
      };
      const buy = Math.round(Math.max(P.net, 0)), sell = Math.round(Math.max(-P.net, 0));
      out.push(thin(ne, he, ly - 9 * s, BUY, !buy), thin(he, ne, ly + 9 * s, SELL, !sell));
      onTop.push(pill(mid, ly - 38 * s, `${watt(buy)} W`, buy ? BUY : grey, "net"), pill(mid, ly + 38 * s, `${watt(sell)} W`, sell ? "#c3a6ee" : grey, "net"),
        word(mid, ly - 62 * s, "inkoop"), word(mid, ly + 71 * s, "verkoop"));
    } else if (P.net !== null) {
      const buy = P.netDir > 0;      // onder 10 W blijft de pijl staan zoals hij stond
      const ct = buy ? P.buyCt : P.sellCt;     // prijs van nu onder het woord (alleen met dynamische prijzen)
      link(gx, Math.max(0, buy ? P.net : -P.net), buy ? BUY : SELL, buy ? BUY : "#c3a6ee", buy, buy ? "inkoop" : "verkoop", ct === null ? null : `${fx(ct, 1)} ct`, "net");
    }
    if (P.bat !== null && Math.abs(P.bat) >= 10) {
      const laden = P.bat < 0;
      link(bx, P.bat, laden ? BATT_CHARGE : BATT_DISCHARGE, laden ? BATT_CHARGE : BATT_DISCHARGE, !laden, laden ? "laden" : "ontladen", null, "bat");
    }
    // huis met zonnepanelen; ramen branden 's nachts
    out.push(this._house(cx, cy, s, night, id, P.solar));
    // pakjesavond: cadeautjes voor het huis, linksvoor (los van de lijnen en hun woorden)
    if (P.festive.includes("pakjes")) out.push(this._presents(cx - (this._houseSide()[0] - 2) * s, cy + 7 * s, 1.4 * s));
    if (P.house !== null) {
      out.push(pill(cx, cy + 34 * s, `${watt(P.house)} W`, "var(--msh-house)", "house"));   // zelfde label als zon en net
    }
    // mast en batterij zijn zelf ook aan te tikken: onder 10 W is er geen lijn en dus geen label (Johan 25-12)
    const tap = (x, w, top, bottom, key, title, art) => svg`<g class="clk" @click=${() => this._openHist(key)}><title>${title}</title>
      <rect x=${x - w / 2 * s} y=${cy + top * s} width=${w * s} height=${(bottom - top) * s} fill="transparent"></rect>${art}</g>`;
    // batterij
    if (P.soc !== null || P.bat !== null) {
      const art = [];
      const soc = P.soc === null ? 0 : Math.max(0, Math.min(100, P.soc)) / 100, laden = (P.bat ?? 0) < -10;
      art.push(this._homeBattery(bx, cy, s, soc, laden, night));
      if (P.soc !== null) {
        art.push(svg`<text x=${bx} y=${cy + 28 * s} text-anchor="middle" font-size=${17 * s} font-weight="500" fill="#fff"
          style="paint-order:stroke" stroke="#000" stroke-opacity=".25" stroke-width=${3 * s}>${Math.round(P.soc)}%</text>`);
      }
      out.push(tap(bx, 84, -102, 36, this._config.battery ? "bat" : "soc", "Batterij: verloop bekijken", art));
    }
    // hoogspanningsmast met draden naar de rand
    if (P.net !== null) out.push(tap(gx, 88, -118, 10, "net", "Inkoop en verkoop: verloop bekijken", this._pylon(gx, cy, s, night)));
    out.push(onTop);
    // weer: links nu en de komende uren, rechts de temperatuur met hoogste en laagste
    if (P.wx) {
      const { wx, wy } = m;
      const hours = P.wx.hours.slice(0, m.nh);
      const pw = (78 + hours.length * 46) * s;
      out.push(svg`<rect x=${wx} y=${wy} width=${pw} height=${58 * s} rx=${14 * s} fill="#0b1220" fill-opacity=".28"></rect>
        ${this._wxIcon(P.wx.cond, wx + 32 * s, wy + 30 * s, 1.25 * s, night)}`);
      hours.forEach((h, i) => {
        const x = wx + 82 * s + i * 46 * s;
        out.push(svg`${this._wxIcon(h.cond, x, wy + 22 * s, .62 * s, h.night)}
          <text x=${x} y=${wy + 49 * s} text-anchor="middle" font-size=${11 * s} fill="#fff" fill-opacity=".85">${h.label}</text>`);
      });
      if (P.wx.temp !== null) {
        const tp = (P.wx.hi !== null ? m.tpanel : m.tpanel * .55), tx = m.tx;
        out.push(svg`<rect x=${tx - tp} y=${m.ty} width=${tp} height=${58 * s} rx=${14 * s} fill="#0b1220" fill-opacity=".28"></rect>
          <text x=${tx - 14 * s} y=${m.ty + 42 * s} text-anchor="end" font-size=${36 * s} font-weight="500" fill="#fff">${Math.round(P.wx.temp)}°<tspan font-size=${18 * s} dx=${1 * s}>C</tspan></text>`);
        if (P.wx.hi !== null) {
          out.push(svg`<text x=${tx - tp + 14 * s} y=${m.ty + 24 * s} font-size=${12 * s} fill="#fff" fill-opacity=".85">▲ ${Math.round(P.wx.hi)}°C</text>
            ${P.wx.lo !== null ? svg`<text x=${tx - tp + 14 * s} y=${m.ty + 44 * s} font-size=${12 * s} fill="#fff" fill-opacity=".85">▼ ${Math.round(P.wx.lo)}°C</text>` : nothing}`);
        }
      }
    }
    out.push(skyTap);
    return html`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Energiestroom nu">
      <defs>
        <linearGradient id="${id}sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color=${sky[0]}></stop><stop offset=".6" stop-color=${sky[1]}></stop><stop offset="1" stop-color=${sky[2]}></stop></linearGradient>
        <linearGradient id="${id}gr" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color=${grass[0]}></stop><stop offset=".45" stop-color=${grass[1]}></stop><stop offset="1" stop-color=${grass[2]}></stop></linearGradient>
        <radialGradient id="${id}glow"><stop offset="0" stop-color="#fff3c4" stop-opacity=".9"></stop><stop offset=".35" stop-color=${SUN} stop-opacity=".55"></stop><stop offset="1" stop-color=${SUN} stop-opacity="0"></stop></radialGradient>
        <radialGradient id="${id}win"><stop offset="0" stop-color="#ffd97a"></stop><stop offset="1" stop-color="#f5a623"></stop></radialGradient>
      </defs>${out}</svg>`;
  }

  /** Wisselt de richting van een kleine stroom, dan staan inkoop en verkoop er allebei als dunne pijl. Gaat hij een
   *  minuut dezelfde kant op, of is hij groot, dan één gewone pijl. Onder 10 W telt niet als wisseling. */
  _netArrows(w) {
    const now = Date.now(), a = Math.abs(w), dir = a < 10 ? 0 : Math.sign(w);
    if (dir && dir !== this._netDir) {
      const turned = this._netDir || this._calmNet;      // de eerste stand na het openen is nog geen wisseling
      this._netDir = dir;
      if (turned) { this._netTurn = now; if (a < CALM_OUT) this._calmNet = true; }
    }
    const recent = this._netTurn !== undefined && now - this._netTurn < CALM_MS;
    if (!this._netDir) this._calmNet = true;             // nog geen richting gezien
    else if (a >= CALM_OUT || !recent) this._calmNet = false;
    else if (a < CALM_IN) this._calmNet = true;
  }

  _flowView() {
    const c = this._config, sun = this._st("sun.sun"), f = timeFmt(this.hass);
    const P = {
      house: c.house ? this._num(c.house) : null, net: c.net ? this._num(c.net) : null,
      sun: c.solar ? this._num(c.solar) : null, bat: c.battery ? this._num(c.battery) : null,
      soc: c.soc ? this._num(c.soc) : null, sunTimes: this._sunTimes(), solar: !!c.solar,
      night: sun ? sun.state === "below_horizon" : false, wx: null, cond: null,
      buyCt: this._ctNow(c.buy), sellCt: this._ctNow(c.sell),
      festive: c.festive ? festiveThemes(this._st(c.festive)?.state === "on", Date.now()) : [],
    };
    if (P.net !== null) this._netArrows(P.net);
    P.calm = !!this._calmNet; P.netDir = this._netDir;
    const wid = this._weatherId(), w = this._st(wid);
    if (w) {
      const isNight = (t) => { const tt = this._sunTimes(); if (!tt) return false; const h = new Date(t), r = new Date(tt.rise), st = new Date(tt.set);
        const mins = (d) => d.getHours() * 60 + d.getMinutes(); return mins(h) < mins(r) || mins(h) >= mins(st); };
      const daily = this._wx?.daily || [], today = daily[0];
      // komende 3x3 uur; kent de weerdienst geen uurverwachting, dan de komende dagen
      let hours = (this._wx?.hourly || []).filter((x) => ms(x.datetime) > Date.now()).filter((_, i) => i % 3 === 2)
        .map((x) => ({ cond: x.condition, label: f.hm(ms(x.datetime)).slice(0, 2), night: isNight(ms(x.datetime)) }));
      if (!hours.length) {
        hours = daily.filter((x) => f.day(ms(x.datetime)) > f.day(Date.now()))
          .map((x) => ({ cond: x.condition, label: f.wd(ms(x.datetime)), night: false }));
      }
      P.cond = w.state;
      P.wx = {
        cond: w.state, temp: num(w.attributes.temperature),
        hi: today ? num(today.temperature) : null, lo: today ? num(today.templow) : null,
        hours,
      };
      // feestelijk bij hitte: ligbedje met parasol als het vandaag warmer dan 30 °C wordt (of nu is)
      if (c.festive && this._st(c.festive)?.state === "on" && Math.max(P.wx.hi ?? -99, P.wx.temp ?? -99) > HOT) P.festive.push("zomer");
    }
    if (c.only_now) {      // aan de muur: het landschap vult precies het vlak, zonder weer (dat staat daar in de bovenbalk)
      const ar = (this.offsetWidth || 16) / (this.offsetHeight || 9), W = Math.round(Math.max(800, 440 * ar)), H = Math.round(W / ar), s = 1.25;
      return html`<section class="box hero flowbox">${this._flowSvg(W, H, { s, hz: H - 210, ax0: 70, ax1: W - 70, peak: Math.max(45, H - 640), hx: W / 2, hy: H - 80,
        gx: 100, bx: W - 100, moon: [W * .7, 70], clouds: [[W * .3, H * .22, 1], [W * .8, H * .3, .8], [W * .68, H * .16, .55]] }, { ...P, wx: null })}</section>`;
    }
    const wide = this._flowSvg(1000, 470, { s: 1, hz: 250, ax0: 150, ax1: 850, peak: 50, hx: 500, hy: 390, gx: 180, bx: 820,
      moon: [700, 80], clouds: [[300, 130, 1], [780, 175, .8], [690, 95, .55]], wx: 24, wy: 20, nh: 3, tx: 930, ty: 20, tpanel: 164 }, P);
    const narrow = this._flowSvg(400, 352, { s: .74, hz: 165, ax0: 40, ax1: 360, peak: 80, hx: 200, hy: 293, gx: 52, bx: 348,
      moon: [312, 74], clouds: [[80, 106, .7], [320, 128, .55]], wx: 12, wy: 12, nh: 3, tx: 336, ty: 12, tpanel: 124 }, P);
    return html`<section class="box hero flowbox"><div class="fl-w">${wide}</div><div class="fl-n">${narrow}</div>${this._switch()}</section>`;
  }

  _hero() {
    if (this._mode === 1) return this._cockpitView();
    if (this._mode === 2) return this._flowView();
    const c = this._config, tiles = [];
    const house = this._num(c.house);
    if (c.house && house !== null) tiles.push(this._tile("Huis verbruikt nu", watt(house), "W", this._bar(house, "var(--msh-house)"), "var(--msh-house)", "house"));
    const net = this._num(c.net);
    if (c.net && net !== null) {
      const buying = net >= 0;
      tiles.push(this._tile(this._netLabel(buying), watt(net), "W",
        this._bar(net, buying ? BUY : SELL, true), Math.round(net) === 0 ? ZERO : buying ? BUY : SELL_TEXT, "net"));
    }
    const sun = this._num(c.solar);
    if (c.solar && sun !== null) tiles.push(this._tile("Zon levert nu", watt(sun), "W", this._bar(sun, SUN), this.hass.themes?.darkMode ? SUN : SUN_TEXT_LIGHT, "sun"));
    const bat = this._num(c.battery), soc = this._num(c.soc);
    const socTxt = soc !== null ? html` <span class="small">(${Math.round(soc)}%)</span>` : nothing;
    if (c.battery && bat !== null) {
      const what = Math.abs(bat) < 10 ? "Batterij" : bat < 0 ? "Batterij laadt" : "Batterij ontlaadt";
      const col = bat < 0 ? BATT_CHARGE : BATT_DISCHARGE;
      tiles.push(this._tile(html`${what}${socTxt}`, watt(bat), "W", this._bar(-bat, col, true), Math.round(bat) === 0 ? ZERO : col, "bat"));   // laden rechts
    } else if (c.soc && soc !== null) {
      tiles.push(this._tile("Batterij", Math.round(soc), "%", this._bar(soc / 100 * MAX_W, BATT_DISCHARGE), BATT_DISCHARGE, "soc"));
    }
    if (!tiles.length) return nothing;
    return html`<section class="box hero" style="--n:${tiles.length}">${tiles}${this._switch()}</section>`;
  }

  // ---------- negatieve prijs ----------

  /** Alle bekende prijzen van een prijssensor als [{s, e, v}] in ct. */
  _slots(id) {
    const a = this._st(id)?.attributes || {};
    return [...(a.vandaag || []), ...(a.morgen || [])].map((p) => ({ s: ms(p.start), e: ms(p.eind), v: num(p.prijs) }))
      .filter((p) => p.s !== null && p.e !== null && p.v !== null).map((p) => ({ ...p, v: p.v * 100 }));
  }

  _neg() { return negColours(!!this.hass.themes?.darkMode, this._st(this._config.colourblind)?.state === "on"); }

  _warnings() { return negAlerts(this.hass, this._slots(this._config.sell), this._slots(this._config.buy), this._neg(), { battery: this._config.battery, solar: this._config.solar_energy || this._config.solar }); }

  // ---------- afgelopen 24 uur ----------

  _energy() {
    const c = this._config;
    if (!c.solar_energy && !c.net_import) return nothing;
    const st = this._stats, f = timeFmt(this.hass);
    if (!st) return html`<section class="box"><h2>Afgelopen 24 uur</h2><p class="sub">Laden…</p></section>`;
    const H = st.hours, W = 240, top = 4;
    // batterij erbij (vinkje op Systeem): ontladen boven de nullijn, laden eronder
    const batt = st.battery && this._st(c.show_battery_24h)?.state === "on";
    const parts = [["used", SUN, "zon", 1], ...(batt ? [["discharge", BATT_DISCHARGE, "ontladen", 1]] : []), ["buy", BUY, "inkoop", 1],
      ["sell", SELL, "verkoop", -1], ...(batt ? [["charge", BATT_CHARGE, "laden", -1]] : [])];
    const total = (h, side) => parts.reduce((a, [k, , , s]) => (s === side ? a + h[k] : a), 0);
    const up = Math.max(0.5, ...H.map((h) => total(h, 1))), down = Math.max(0, ...H.map((h) => total(h, -1)));
    // zelfde stappen als altijd, maar nooit meer dan 6 streepjes (bij veel stroom 5, 10, 20)
    const tick = [up > 4 ? 2 : up > 2 ? 1 : 0.5, 5, 10, 20, 50].find((t) => (up + down) / t <= 6) || 100;
    const ymax = Math.ceil(up / tick) * tick, ymin = down ? -Math.ceil(down / tick) * tick : 0;
    const Hh = 200, y = (v) => top + (ymax - v) / (ymax - ymin) * (Hh - top);
    const bw = 100 / H.length;
    const bars = H.map((h, i) => stapel(parts.map(([k, colour, , side]) => [side * h[k], colour]),
      { y, hoogte: Hh, links: (i + 0.12) * bw, breed: bw * 0.76, vaag: this._hover !== null && this._hover !== i }));
    const hv = this._hover !== null ? H[this._hover] : null;
    const sum = (k) => H.reduce((a, h) => a + h[k], 0);
    // in de legenda staan de paren bij elkaar; de balken houden hun eigen volgorde
    const items = ["buy", "sell", "used", "charge", "discharge"].map((n) => parts.find(([k]) => k === n)).filter(Boolean).map(([k, colour, name]) => sleutel(blokje(colour),
      html`${name} ${ruil(`${kwh(sum(k))} kWh`, hv && `${kwh(hv[k])} kWh`, langste(H.map((h) => `${kwh(h[k])} kWh`)))}`, k === "used" && batt ? "regel3" : k === "discharge" ? "kolom2" : ""));
    return html`<section class="box">
      <div class="head meet"><h2>${ruil("Afgelopen 24 uur", hv && `${f.hm(hv.t)}–${f.hm(hv.t + HOUR)}`)}</h2><div class="legend kol ${batt ? "" : "kort"}">${items}</div></div>
      ${this._plot24({ H, W, Hh, y, ymin, ymax, tick, bars, hover: "_hover", label: `Zon, inkoop${batt ? ", verkoop en batterij" : " en verkoop"} per uur, afgelopen 24 uur` })}
    </section>`;
  }

  /** Gas per uur, onder de stroom; kleur van Home Assistant zelf (--energy-gas-color). */
  _gasChart() {
    const g = this._gas, f = timeFmt(this.hass);
    if (!g) return nothing;
    const H = g.hours, W = 240, Hh = 140, top = 4;
    const kleur = this.hass.themes?.darkMode ? `color-mix(in srgb, ${GAS} 60%, #fff)` : GAS;   // donkerrood valt weg op een donkere kaart
    const up = Math.max(0.2, ...H.map((h) => h.v));
    const tick = [0.1, 0.2, 0.5, 1, 2, 5, 10, 20].find((t) => up / t <= 4) || 50;
    const ymax = Math.ceil(up / tick - 1e-9) * tick, y = (v) => top + (ymax - v) / ymax * (Hh - top - 1);
    const bw = 100 / H.length;
    const bars = H.map((h, i) => stapel([[h.v, kleur]],
      { y, hoogte: Hh, links: (i + 0.12) * bw, breed: bw * 0.76, vaag: this._gasHover !== null && this._gasHover !== i }));
    const hv = this._gasHover !== null ? H[this._gasHover] : null;
    return html`<section class="box">
      <div class="head"><h2>${ruil("Gas afgelopen 24 uur", hv && `${f.hm(hv.t)}–${f.hm(hv.t + HOUR)}`)}</h2>
        <div class="legend">${sleutel(blokje(kleur), html`gas ${ruil(`${kwh(H.reduce((a, h) => a + h.v, 0))} ${g.unit}`, hv && `${kwh(hv.v)} ${g.unit}`,
          langste(H.map((h) => `${kwh(h.v)} ${g.unit}`)))}`)}</div></div>
      ${this._plot24({ H, W, Hh, y, ymin: 0, ymax, tick, bars, hover: "_gasHover", label: "Gas per uur, afgelopen 24 uur", cls: "gas" })}
    </section>`;
  }

  /** Vlak met schaal, uren en aanwijzen; gedeeld door stroom en gas. hover = naam van de state met het gekozen uur. */
  _plot24({ H, W, Hh, y, ymin, ymax, tick, bars, hover, label, cls = "" }) {
    const f = timeFmt(this.hass), ticks = [];
    for (let v = ymin; v <= ymax + 1e-9; v += tick) ticks.push(Math.abs(v) < 1e-9 ? 0 : v);
    const pick = (e) => {
      const r = e.currentTarget.getBoundingClientRect();
      const i = Math.max(0, Math.min(H.length - 1, Math.floor((e.clientX - r.left) / r.width * H.length)));
      clearTimeout(this._tip[hover]); this[hover] = i;
    };
    const release = (e) => {
      clearTimeout(this._tip[hover]);
      if (e.pointerType === "mouse" && e.type === "pointerleave") this[hover] = null;
      else if (e.pointerType !== "mouse") this._tip[hover] = setTimeout(() => { this[hover] = null; }, 2000);
    };
    return html`<div class="plot">
        <div class="yax ${cls}">${ticks.map((v) => html`<span style="top:${y(v) / Hh * 100}%">${fx(v, tick < 1 ? 1 : 0)}</span>`)}</div>
        <div class="area">
          <div class="staven"><svg viewBox="0 0 ${W} ${Hh}" preserveAspectRatio="none" class="c24 ${cls}" role="img" aria-label=${label}
            @pointermove=${pick} @pointerdown=${pick} @pointerup=${release} @pointercancel=${release} @pointerleave=${release}>
            ${ticks.map((v) => svg`<line x1="0" x2=${W} y1=${y(v)} y2=${y(v)} stroke="var(--msh-line)"
              stroke-width=${v === 0 ? 1.5 : 1} vector-effect="non-scaling-stroke"></line>`)}
          </svg><div class="balken">${bars}<b class="nul" style="top:${y(0) / Hh * 100}%"></b></div></div>
          <div class="xax">${H.map((h, i) => f.hour(h.t) % 6 === 0
            ? html`<span style="left:${(i / H.length) * 100}%">${f.hm(h.t)}</span>` : nothing)}</div>
        </div>
      </div>`;
  }

  // ---------- stroomprijs ----------

  _price() {
    const c = this._config, buy = this._st(c.buy), sell = this._st(c.sell);
    if (!buy) return nothing;
    const f = timeFmt(this.hass), now = Date.now();
    const dark = !!this.hass.themes?.darkMode, cb = this._st(c.colourblind)?.state === "on";
    const col = levelColours(dark, cb);
    const neg = this._neg();
    // keuze "Prijs op Start": alleen inkoop, alleen verkoop of beide (dan is de strook de inkoopprijs)
    const onlySell = c.chart === "verkoop" && !!sell, showBuy = !onlySell, showSell = !!sell && c.chart !== "inkoop";
    const strip = onlySell ? sell : buy;
    // per uur (gemiddelde van de kwartieren), zodat de strook rustig blijft
    const byHour = new Map();
    for (const p of strip.attributes.vandaag || []) {
      const t = ms(p.start), v = num(p.prijs);
      if (t === null || v === null) continue;
      const h = Math.floor(t / HOUR) * HOUR, x = byHour.get(h) || { s: h, e: h + HOUR, sum: 0, n: 0 };
      x.sum += v * 100; x.n += 1; byHour.set(h, x);
    }
    const slots = [...byHour.values()].map((x) => ({ s: x.s, e: x.e, v: x.sum / x.n }));
    const avg = slots.length ? slots.reduce((a, p) => a + p.v, 0) / slots.length : 0;
    const b = num(buy.state), s = sell ? num(sell.state) : null;
    // niveau ten opzichte van het gemiddelde van ALLE bekende prijzen (vandaag en morgen), net als op Stroomprijzen
    const known = [...(buy.attributes.vandaag || []), ...(buy.attributes.morgen || [])].map((p) => num(p.prijs)).filter((v) => v !== null);
    const lvAvg = known.length ? known.reduce((a, v) => a + v * 100, 0) / known.length : 0;
    // goedkoop en duur gaan over inkoop; bij alleen verkoop geen label en een strook in de verkoopkleur
    const lv = showBuy && b !== null && known.length ? level(b * 100, lvAvg) : null;
    const lo = Math.min(0, ...slots.map((p) => p.v)), hi = Math.max(1, ...slots.map((p) => p.v));
    const blk = this._st(c.cheap3), bs = blk ? ms(blk.state) : null, be = blk ? ms(blk.attributes.eind) : null;
    const span = bs && be ? `${f.wd(bs)} ${f.hm(bs)}–${f.hm(be) === "00:00" ? "24:00" : f.hm(be)}` : null;
    return html`<section class="box price">
      <div class="head"><h2>Stroomprijs</h2>${lv ? html`<span class="pill" style="background:${col[lv]};color:${lv === "n" ? "var(--primary-text-color)" : "#fff"}">${LABEL[lv]}</span>` : nothing}</div>
      <div class="pair">
        ${showBuy ? html`<div><span class="big ${b !== null && Math.round(b * 1000) < 0 ? "negnum" : ""}" style="color:${BUY};--c:${neg.buy};--t:${neg.buyText}">${b === null ? "–" : fx(b * 100)}</span><span class="unit">ct inkoop</span></div>` : nothing}
        ${showSell ? html`<div><span class="big ${s !== null && Math.round(s * 1000) < 0 ? "negnum" : ""}" style="color:${SELL_TEXT};--c:${neg.sell};--t:${neg.sellText}">${s === null ? "–" : fx(s * 100)}</span><span class="unit">ct verkoop</span></div>` : nothing}
      </div>
      ${slots.length ? html`<div>
        <div class="strip">${slots.map((p) => html`<i class=${p.s <= now && now < p.e ? "now" : ""}
          style="height:${Math.max(6, (p.v - lo) / (hi - lo) * 44)}px;background:${onlySell ? SELL : col[level(p.v, lvAvg)]}"></i>`)}</div>
        ${negLanes(showSell ? this._slots(c.sell) : [], showBuy ? this._slots(c.buy) : [], neg, slots[0].s, slots[slots.length - 1].e)}
        <div class="head sub tiny"><span>00:00</span><span>12:00</span><span>24:00</span></div>
      </div>` : nothing}
      ${span && showBuy ? html`<div class="line"><span>Goedkoopste 3 uur</span><span class="num">${span}</span></div>` : nothing}
      ${c.prices_url ? html`<span class="link" role="link" tabindex="0" @click=${() => navigate(c.prices_url)}
        @keydown=${(e) => e.key === "Enter" && navigate(c.prices_url)}>Alle stroomprijzen ›</span>` : nothing}
    </section>`;
  }

  // ---------- zon ----------

  _sun() {
    const c = this._config;
    if (!c.solar_today && !c.forecast_today_remaining && !c.solar_above) return nothing;
    const f = timeFmt(this.hass), now = Date.now(), today = f.midnight(now), hNow = Math.floor(now / HOUR) * HOUR;
    const next = c.day === "morgen", m = next ? f.midnight(today + 26 * HOUR) : today;      // morgen: alleen in het detailscherm van de kiosk
    const done = new Map((this._stats?.hours || []).filter((h) => h.t >= m && h.t < hNow).map((h) => [h.t, h.sun]));
    // verwachting per uur van vandaag, ook voor de uren die al voorbij zijn (stippellijn bij de gemeten balk)
    const fc = new Map(((this._st(c.solar_above)?.attributes.per_uur) || [])
      .map(([t, wh]) => [ms(t), wh / 1000]).filter(([t]) => t !== null && t >= m && t < m + 24 * HOUR));
    const hours = [];
    for (let t = m; t < m + 24 * HOUR; t += HOUR) {
      const past = t < hNow, v = past ? done.get(t) ?? 0 : fc.get(t) ?? 0;
      hours.push({ t, v, past, was: past ? fc.get(t) ?? null : null });
    }
    const lit = hours.filter((h) => h.v > 0.005 || (h.was ?? 0) > 0.005);   // ook uren met alleen een verwachting
    const first = lit.length ? Math.max(0, hours.indexOf(lit[0]) - 1) : 7;
    const last = lit.length ? Math.min(23, hours.indexOf(lit[lit.length - 1]) + 1) : 17;
    const shown = hours.slice(first, last + 1), top = Math.max(0.1, ...shown.map((h) => Math.max(h.v, h.was ?? 0)));
    // y-as in kWh: ronde stappen, hoogstens 4 streepjes
    const tick = [0.1, 0.2, 0.5, 1, 2, 5].find((t) => top / t <= 4) || 10, max = Math.ceil(top / tick - 1e-9) * tick;
    const yt = []; for (let v = 0; v <= max + 1e-9; v += tick) yt.push(v);
    const big = (label, id) => {
      const v = this._num(id);
      return id ? html`<div><div class="lab">${label}</div><div class="row"><span class="mid">${v === null ? "–" : fx(v)}</span><span class="unit">kWh</span></div></div>` : nothing;
    };
    const W = shown.length * 10;
    // kop en getallen openen de geschiedenis; de grafiek zelf blijft voor het aanwijzen van een uur
    const tap = c.solar && !c.only ? "clk" : "", open = () => { if (!c.only) this._openHist("sun"); };
    const best = lit.reduce((a, h) => (h.v > (a?.v ?? 0) ? h : a), null);
    return html`<section class="box">
      ${c.only ? nothing : html`<h2 class=${tap} @click=${open}>Zon</h2>`}
      ${next ? html`<div class="three">${big("Verwacht", c.forecast_tomorrow)}${best ? html`<div><div class="lab">Meeste zon</div><div class="row"><span class="mid">${f.hm(best.t)}</span><span class="unit">tot ${f.hm(best.t + HOUR)}</span></div></div>` : nothing}</div>`
        : html`<div class="three ${tap}" @click=${open}>${big("Vandaag", c.solar_today)}${big("Nog verwacht", c.forecast_today_remaining)}${c.only ? nothing : big("Morgen", c.forecast_tomorrow)}</div>`}
      ${c.only && !lit.length ? html`<div class="hempty">Er is nog geen verwachting per uur.</div>` : nothing}
      ${lit.length ? html`<div class="plot sp">
        <div class="yax sy">${yt.map((v) => html`<span style="top:${(79 - v / max * 76) / 80 * 100}%">${fx(v, tick < 1 ? 1 : 0)}</span>`)}</div>
        <div class="area">
        <div class="staven"><svg viewBox="0 0 ${W} 80" preserveAspectRatio="none" class="sunplot" role="img" aria-label="Zonopwek per uur ${next ? "morgen" : "vandaag"}">
          ${yt.slice(1).map((v) => svg`<line x1="0" x2=${W} y1=${79 - v / max * 76} y2=${79 - v / max * 76} stroke="var(--msh-line)" vector-effect="non-scaling-stroke"></line>`)}
        </svg><div class="balken">
          ${shown.map((h, i) => {
            const hh = h.v / max * 76, b = 100 / shown.length, plek = `left:${(i + 0.1) * b}%;width:${b * 0.8}%`;
            if (!h.past) return h.v > 0.005 ? html`<i class="straks" style="${plek};top:${(79 - hh) / 80 * 100}%;height:${hh / 80 * 100}%;--c:${SUN}"></i>` : nothing;
            // voorbij: gemeten balk, met een stippellijn op de oude verwachting (geel erboven, in de tekstkleur erin)
            const wy = h.was !== null && h.was > 0.005 ? 79 - h.was / max * 76 : null;
            return html`${stapel([[h.v, SUN]], { y: (v) => 79 - v / max * 76, hoogte: 80, links: (i + 0.1) * b, breed: b * 0.8 })}
              ${wy !== null ? html`<i class="was" style="${plek};top:${wy / 80 * 100}%;--c:${wy < 79 - hh ? SUN : "var(--primary-text-color)"}"></i>` : nothing}`;
          })}
          <b class="nul" style="top:${79 / 80 * 100}%"></b></div></div>
        <div class="xax">${shown.map((h, i) => f.hour(h.t) % 3 === 0
          ? html`<span style="left:${(i + 0.5) / shown.length * 100}%">${String(f.hour(h.t)).padStart(2, "0")}</span>` : nothing)}</div>
        </div></div>
        <div class="legend" style="margin-top:22px">${next ? nothing : sleutel(blokje(SUN), "opgewekt")}
          ${sleutel(html`<svg viewBox="0 0 12 12" aria-hidden="true"><rect x=".75" y=".75" width="10.5" height="10.5" rx="1" fill="none"
            stroke=${SUN} stroke-width="1.5" stroke-dasharray="2.6 1.6"></rect></svg>`, "verwacht")}</div>` : nothing}
    </section>`;
  }

  // ---------- fases (beheer: vinkje op Systeem) ----------

  /** Vermogen van een sensor in W; de DSMR-meter geeft kW. */
  _watts(id) {
    const v = this._num(id);
    return v === null ? null : v * (this._st(id).attributes.unit_of_measurement === "kW" ? 1000 : 1);
  }

  /** Het voltage van een fase, zoals "224 Volt"; leeg als de meter het niet doorgeeft of de sensor uit staat. */
  _volt(p) {
    const v = p.volt ? this._num(p.volt) : null;
    return v === null ? "" : `${Math.round(v)} Volt`;
  }

  /** Per fase een balkje vanaf de middellijn: inkoop omhoog, verkoop omlaag. Vol = 200 W per ampère zekering:
   *  5000 W bij 25 A, 7000 W bij 35 A (87%); daarboven rood (Johan 24-12), beide kanten op, want de zekering telt ze allebei. */
  _phases() {
    const c = this._config;
    if (this._st(c.show_phases)?.state !== "on" || !c.phases?.length) return nothing;
    const full = (this._num(c.phase_fuse) || 25) * 200;
    const red = levelColours(!!this.hass.themes?.darkMode, this._st(c.colourblind)?.state === "on").d2;
    return html`<section class="box">
      <div class="head"><h2>Fases</h2><div class="legend">${sleutel(blokje(BUY), "inkoop")}${sleutel(blokje(SELL), "verkoop")}</div></div>
      <div class="phases clk" @click=${() => this._openHist("phases")}>${c.phases.map((p) => {
        const plus = this._watts(p.plus), minus = p.minus ? this._watts(p.minus) : 0;
        const v = plus === null || minus === null ? null : Math.round(plus - minus);
        const h = Math.min(1, Math.abs(v ?? 0) / full) * 50, high = Math.abs(v ?? 0) > full;
        const text = v === null ? "geen meting" : v === 0 ? "0 W" : `${v < 0 ? "verkoop" : "inkoop"} ${watt(v)} W`;
        const naam = this._volt(p) ? `${p.name} (${this._volt(p)})` : p.name;
        return html`<div class="phase" role="img" aria-label="${naam}: ${text}">
          <div class="pbar"><i class="balk ${v < 0 ? "neer" : "op"} ${high ? "vol" : ""}" style="height:${h}%;${v < 0 ? "top" : "bottom"}:calc(50% + 1px);--c:${high ? red : v < 0 ? SELL : BUY}"></i></div>
          <span class="lab">${naam}</span>
          <span class="pval" style="color:${high ? red : !v ? ZERO : v < 0 ? SELL_TEXT : BUY}">${v === null ? "–" : watt(v)}<span class="sub"> W</span></span>
        </div>`;
      })}</div>
    </section>`;
  }

  // ---------- historie (Johan 19-12: klik op een wattage) ----------

  /** Verloop van alle fases op dezelfde tijdvakken: [{t, s: [{v, hi, lo} | null per fase]}], in W, verkoop negatief.
   *  hi en lo zijn de hoogste en laagste meting in het vak: het is diagnostiek, dus een korte piek mag niet
   *  wegvallen in het gemiddelde (Johan 24-12). 1 uur: metingen in vakken van 10 s; langer: statistiek per 5 minuten. */
  async _loadPhases(range, start, end) {
    const ph = this._config.phases, ids = ph.flatMap((p) => [p.plus, p.minus]).filter(Boolean);
    const join = (a, b, two) => (!a || (two && !b) ? null
      : !two ? a : { v: a.v - b.v, hi: b.hi > 0 && a.hi <= 0 ? -b.lo : a.hi, lo: b.hi > 0 ? -b.hi : a.lo });
    const rows = (times, get, half) => times.map((t) => ({ t: t + half,
      s: ph.map((p) => join(get(p.plus, t), p.minus ? get(p.minus, t) : null, !!p.minus)) })).filter((r) => r.s.some(Boolean));
    if (range > 1) {
      try {
        const res = await this.hass.callWS({ type: "recorder/statistics_during_period", start_time: new Date(start).toISOString(),
          end_time: new Date(end).toISOString(), statistic_ids: ids, period: "5minute", types: ["mean", "min", "max"], units: { power: "W" } });
        const m = {}, times = new Set();
        for (const id of ids) {
          m[id] = new Map();
          for (const r of res[id] || []) {
            const t = typeof r.start === "number" ? r.start : Date.parse(r.start);
            if (Number.isFinite(r.mean)) { m[id].set(t, { v: r.mean, hi: r.max ?? r.mean, lo: r.min ?? r.mean }); times.add(t); }
          }
        }
        if (times.size) return rows([...times].sort((a, b) => a - b), (id, t) => m[id].get(t), 150000);
      } catch (e) { /* valt terug op de geschiedenis */ }
    }
    try {
      const res = await this.hass.callWS({ type: "history/history_during_period", start_time: new Date(start).toISOString(),
        end_time: new Date(end).toISOString(), entity_ids: ids, minimal_response: true, no_attributes: true, significant_changes_only: false });
      const size = range > 1 ? 300000 : 10000, m = {}, times = [];
      for (let t = start; t < end; t += size) times.push(t);
      for (const id of ids) {
        const k = this._st(id)?.attributes.unit_of_measurement === "kW" ? 1000 : 1;
        const ev = (res[id] || []).map((r) => ({ t: (r.lu ?? r.lc ?? 0) * 1000, v: parseFloat(r.s) * k }));
        m[id] = new Map();
        let i = 0, cur = null;     // een meting geldt tot de volgende; gemiddelde naar tijd
        for (const t of times) {
          const stop = Math.min(t + size, end);
          let at = t, sum = 0, dur = 0, hi = -Infinity, lo = Infinity;
          const add = (to) => {
            if (cur !== null && Number.isFinite(cur) && to > at) { sum += cur * (to - at); dur += to - at; hi = Math.max(hi, cur); lo = Math.min(lo, cur); }
            at = Math.max(at, to);
          };
          while (i < ev.length && ev[i].t < stop) { add(ev[i].t); cur = ev[i].v; i += 1; }
          add(stop);
          if (dur) m[id].set(t, { v: sum / dur, hi, lo });
        }
      }
      return rows(times, (id, t) => m[id].get(t), size / 2);
    } catch (e) { return []; }
  }

  /** Grafiek met alle fases: per fase een lijn (gemiddelde) en een lichte band van laagste tot hoogste meting. */
  _phaseChart(h) {
    const c = this._config, f = timeFmt(this.hass), data = h.data, dark = !!this.hass.themes?.darkMode, rng = h.drange;
    const cols = c.phases.map((p) => PHASE_COL[p.name][dark ? 1 : 0]);
    const full = (this._num(c.phase_fuse) || 25) * 200;
    const red = levelColours(dark, this._st(c.colourblind)?.state === "on").d2;
    const W = 640, H = 220, L = 46, B = 24, T = 8, t0 = h.t1 - rng * HOUR, t1 = h.t1;
    const off = h.off || [], on = (i) => !off.includes(c.phases[i].name);     // uitgezet in de legenda; de schaal volgt wat er te zien is
    const all = data.flatMap((r) => r.s.filter((x, i) => x && on(i)));
    let lo = Math.min(0, ...all.map((x) => x.lo)), hi = Math.max(0, ...all.map((x) => x.hi));
    const raw = Math.max(hi - lo, 100) / 4, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((k) => k >= raw);
    lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step; if (hi === lo) hi = lo + step;
    const X = (t) => L + (t - t0) / (t1 - t0) * (W - L), Y = (v) => T + (hi - v) / (hi - lo) * (H - B - T);
    const gap = 3 * (rng > 1 ? 300000 : 10000);     // geen meting: lijn onderbreken, niet doortrekken
    const paths = c.phases.map((p, i) => {
      const runs = [];
      let prev = null;
      for (const r of data) {
        const x = r.s[i];
        if (!x) { prev = null; continue; }
        if (prev === null || r.t - prev > gap) runs.push([]);
        runs[runs.length - 1].push({ t: r.t, ...x }); prev = r.t;
      }
      const to = (pts, k) => pts.map((q) => `${X(q.t).toFixed(1)} ${Y(q[k]).toFixed(1)}`).join("L");
      return { line: runs.map((q) => `M${to(q, "v")}`).join(""), band: runs.map((q) => `M${to(q, "hi")}L${to([...q].reverse(), "lo")}Z`).join("") };
    });
    const grid = []; for (let v = lo; v <= hi + 1e-9; v += step) grid.push(v);
    const every = rng > 6 ? 6 * HOUR : rng > 1 ? HOUR : HOUR / 4, ticks = [];
    for (let t = Math.ceil(t0 / every) * every; t <= t1; t += every) ticks.push(t);
    const tl = (v) => (Math.abs(v) >= 1000 ? `${fx(v / 1000, step < 1000 ? 1 : 0)} kW` : v ? `${fx(v, 0)} W` : "0");
    const side = (v) => (Math.abs(v) < 0.5 ? "" : v < 0 ? "verkoop" : "inkoop");
    const top = (x) => (-x.lo > x.hi ? x.lo : x.hi);     // de grootste uitschieter, inkoop of verkoop
    const hv = h.hv === null ? null : data[h.hv];
    const move = (e) => {
      const r = e.currentTarget.getBoundingClientRect(), t = t0 + ((e.clientX - r.left) / r.width * W - L) / (W - L) * (t1 - t0);
      let bi = 0; data.forEach((p, i) => { if (Math.abs(p.t - t) < Math.abs(data[bi].t - t)) bi = i; });
      if (bi !== h.hv) this._hist = { ...h, hv: bi };
    };
    const at = (t) => (rng > 1 ? f.hm(t) : `${f.hm(t)}:${String(Math.floor(t / 1000) % 60).padStart(2, "0")}`);
    const chart = html`<div class="hchart">
      <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Vermogen per fase" @pointermove=${move} @pointerdown=${move}
        @pointerleave=${(e) => { if (e.pointerType === "mouse") this._hist = { ...h, hv: null }; }}>
        ${grid.map((v) => svg`<line x1=${L} x2=${W} y1=${Y(v)} y2=${Y(v)} stroke=${Math.abs(v) < 1e-9 ? "var(--secondary-text-color)" : "var(--msh-line)"}
          stroke-width=${Math.abs(v) < 1e-9 ? 1.5 : 1} vector-effect="non-scaling-stroke"></line>`)}
        ${paths.map((p, i) => !on(i) ? nothing : svg`<path d=${p.band} fill=${cols[i]} fill-opacity=".2" stroke=${cols[i]} stroke-opacity=".35" stroke-width="1" vector-effect="non-scaling-stroke"></path>`)}
        ${paths.map((p, i) => !on(i) ? nothing : svg`<path d=${p.line} fill="none" stroke=${cols[i]} stroke-width="2" stroke-linejoin="round" vector-effect="non-scaling-stroke"></path>`)}
      </svg>
      ${grid.map((v) => html`<span class="hy" style="top:${Y(v) / H * 100}%">${tl(v)}</span>`)}
      ${ticks.map((t) => html`<span class="hx" style="left:${X(t) / W * 100}%">${f.hm(t)}</span>`)}
      ${hv && off.length < c.phases.length ? html`${hv.s.map((x, i) => (x && on(i) ? html`<i class="hdot" style="left:${X(hv.t) / W * 100}%;top:${Y(x.v) / H * 100}%;background:${cols[i]}"></i>` : nothing))}
        <div class="tip htip" style="top:0;${X(hv.t) / W > .5 ? `left:${L / W * 100}%` : "right:0"}">
          <div class="sub">${at(hv.t)}</div>
          <table class="ptab">${hv.s.map((x, i) => !on(i) ? nothing : html`<tr><td><div class="lab merk"><i style="background:${cols[i]}"></i><span>${c.phases[i].name}</span></div></td>
            <td class="r">${x ? `${watt(x.v)} W` : "–"}</td><td class="sub">${x ? side(x.v) : ""}</td>
            <td class="sub">${x && Math.abs(top(x)) - Math.abs(x.v) >= 50 ? `piek ${watt(top(x))} W${side(top(x)) !== side(x.v) ? ` ${side(top(x))}` : ""}` : ""}</td></tr>`)}</table>
        </div>` : nothing}
    </div>`;
    const facts = html`<div class="hfacts pf">${c.phases.map((p, i) => {
      const best = data.reduce((a, r) => (r.s[i] && (!a || Math.abs(top(r.s[i])) > Math.abs(top(a.x))) ? { x: r.s[i], t: r.t } : a), null);
      const v = best ? top(best.x) : null;
      const toggle = () => { this._hist = { ...this._hist, off: on(i) ? [...off, p.name] : off.filter((x) => x !== p.name) }; };
      return html`<button class="pleg ${on(i) ? "" : "off"}" aria-pressed=${on(i) ? "true" : "false"} title="${p.name} ${on(i) ? "verbergen" : "tonen"}" @click=${toggle}>
        <div class="lab merk"><i style="box-shadow:inset 0 0 0 2px ${cols[i]};background:${on(i) ? cols[i] : "transparent"}"></i><span>${p.name} piek</span></div>
        <div class="hval" style=${v !== null && Math.abs(v) > full ? `color:${red}` : ""}>${v === null ? "–" : `${watt(v)} W`}</div>
        ${v === null ? nothing : html`<div class="sub">${side(v)} ${at(best.t)}</div>`}
        ${this._volt(p) ? html`<div class="sub">Nu ${this._volt(p)}</div>` : nothing}</button>`;
    })}</div>`;
    return { chart, facts };
  }

  /** Wat er bij elk getal hoort: sensor, titel en kleuren boven en onder nul. */
  _histDef(key) {
    const c = this._config, dark = this.hass.themes?.darkMode;
    return {
      house: { id: c.house, title: "Huis verbruikt", pos: "var(--msh-house)", unit: "W" },
      net: { id: c.net, title: "Inkoop en verkoop", pos: BUY, neg: SELL, posLab: "inkoop", negLab: "verkoop", unit: "W" },
      sun: { id: c.solar, title: "Zon levert", pos: dark ? SUN : SUN_TEXT_LIGHT, fill: SUN, unit: "W" },
      bat: { id: c.battery, title: "Batterij", pos: BATT_DISCHARGE, neg: BATT_CHARGE, posLab: "ontladen", negLab: "laden", unit: "W" },
      phases: { id: c.phases?.[0]?.plus, title: "Fases", unit: "W", ranges: [[1, "1 uur"], [6, "6 uur"], [24, "24 uur"]], first: 1 },
      soc: { id: c.soc, title: "Batterij laadniveau", pos: BATT_DISCHARGE, unit: "%" },
    }[key] || null;
  }

  _openHist(key, range = this._hist?.range || this._histDef(key)?.first || 24) {
    const d = this._histDef(key);
    if (!d?.id) return;
    if (this._config.only_now) {          // op de kiosk opent de kioskkaart het, met een terugknop
      this.dispatchEvent(new CustomEvent("msh-kiosk-detail", { detail: { key }, bubbles: true, composed: true }));
      return;
    }
    // bij een andere periode blijft de oude grafiek staan tot de nieuwe binnen is, anders springt het venster
    const keep = this._hist?.key === key ? this._hist : null;
    this._hist = { key, range, data: keep?.data ?? null, drange: keep?.drange ?? range, t1: keep?.t1 ?? Date.now(), off: keep?.off, hv: null };
    this._loadHist();
  }

  /** Vijfminutengemiddelden uit de statistiek (bij 7 dagen uurgemiddelden); zonder statistiek de geschiedenis. */
  async _loadHist() {
    const h = this._hist, d = h && this._histDef(h.key);
    if (!d) return;
    const end = Date.now(), start = end - h.range * HOUR;
    if (h.key === "phases") {
      const data = await this._loadPhases(h.range, start, end);
      if (this._hist?.key === h.key && this._hist.range === h.range) this._hist = { ...this._hist, data, drange: h.range, t1: end, hv: null };
      return;
    }
    let pts = [];
    try {
      const res = await this.hass.callWS({ type: "recorder/statistics_during_period", start_time: new Date(start).toISOString(),
        end_time: new Date(end).toISOString(), statistic_ids: [d.id], period: h.range > 24 ? "hour" : "5minute", types: ["mean"] });
      pts = (res[d.id] || []).map((r) => ({ t: (typeof r.start === "number" ? r.start : Date.parse(r.start)) + (h.range > 24 ? HOUR : 300000) / 2, v: r.mean }))
        .filter((x) => Number.isFinite(x.v));
    } catch (e) { /* valt terug op de geschiedenis */ }
    if (!pts.length) {
      try {
        const res = await this.hass.callWS({ type: "history/history_during_period", start_time: new Date(start).toISOString(),
          end_time: new Date(end).toISOString(), entity_ids: [d.id], minimal_response: true, no_attributes: true, significant_changes_only: false });
        pts = (res[d.id] || []).map((r) => ({ t: (r.lu ?? r.lc ?? 0) * 1000, v: parseFloat(r.s) })).filter((x) => Number.isFinite(x.v));
      } catch (e) { /* geen gegevens */ }
    }
    const now = this._num(d.id);
    if (now !== null) pts.push({ t: end, v: now });
    if (this._hist === h) this._hist = { ...h, data: pts, drange: h.range, hv: null };
  }

  _histView() {
    const h = this._hist;
    if (!h) return nothing;
    const d = this._histDef(h.key), f = timeFmt(this.hass), data = h.data;
    const close = () => { this._hist = null; };
    const unit = d.unit, fmt = (v) => (unit === "%" ? `${Math.round(v)}%` : `${watt(Math.abs(v))} W`);
    const big = (v) => (unit === "%" ? `${Math.round(v)}%` : `${watt(v)} W`);
    const ranges = d.ranges || [[6, "6 uur"], [24, "24 uur"], [168, "7 dagen"]];
    let chart = html`<div class="hempty">${data === null ? "Even laden…" : "Nog geen gegevens."}</div>`, facts = html`<div class="hfacts"></div>`;
    if (h.key === "phases" && data && data.length > 1) ({ chart, facts } = this._phaseChart(h));
    else if (data && data.length > 1) {
      const rng = h.drange;   // periode van de getoonde gegevens
      const W = 640, H = 220, L = 46, B = 24, T = 8, t0 = Date.now() - rng * HOUR, t1 = Date.now();
      const vals = data.map((p) => p.v);
      let lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
      if (unit === "%") { lo = 0; hi = 100; }
      const span = Math.max(hi - lo, unit === "%" ? 100 : 100);
      const raw = span / 4, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((k) => k >= raw);
      lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step; if (hi === lo) hi = lo + step;
      const X = (t) => L + (t - t0) / (t1 - t0) * (W - L), Y = (v) => T + (hi - v) / (hi - lo) * (H - B - T), y0 = Y(0);
      const line = data.map((p, i) => `${i ? "L" : "M"}${X(p.t).toFixed(1)} ${Y(p.v).toFixed(1)}`).join("");
      const area = `${line}L${X(data[data.length - 1].t).toFixed(1)} ${y0}L${X(data[0].t).toFixed(1)} ${y0}Z`;
      const grid = []; for (let v = lo; v <= hi + 1e-9; v += step) grid.push(v);
      const ticks = []; const every = rng > 24 ? 24 * HOUR : rng > 6 ? 6 * HOUR : HOUR;
      for (let t = Math.ceil(t0 / every) * every; t <= t1; t += every) ticks.push(t);
      const tl = (v) => (unit === "%" ? `${v}%` : Math.abs(v) >= 1000 ? `${fx(v / 1000, step < 1000 ? 1 : 0)} kW` : v ? `${v} W` : "0");   // onder 1 kW met W erachter
      const id = `hc${h.key}`, neg = d.neg && lo < 0;
      const hv = h.hv === null ? null : data[h.hv];
      const move = (e) => {
        const r = e.currentTarget.getBoundingClientRect(), t = t0 + ((e.clientX - r.left) / r.width * W - L) / (W - L) * (t1 - t0);
        let bi = 0; data.forEach((p, i) => { if (Math.abs(p.t - t) < Math.abs(data[bi].t - t)) bi = i; });
        if (bi !== h.hv) this._hist = { ...h, hv: bi };
      };
      const colAt = (v) => (d.neg && v < 0 ? d.neg : d.pos);
      chart = html`<div class="hchart">
        <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" @pointermove=${move} @pointerdown=${move}
          @pointerleave=${(e) => { if (e.pointerType === "mouse") this._hist = { ...h, hv: null }; }}>
          <defs><clipPath id="${id}p"><rect x="0" y="0" width=${W} height=${y0}></rect></clipPath>
            <clipPath id="${id}n"><rect x="0" y=${y0} width=${W} height=${H}></rect></clipPath></defs>
          ${grid.map((v) => svg`<line x1=${L} x2=${W} y1=${Y(v)} y2=${Y(v)} stroke="var(--msh-line)" stroke-width=${v === 0 ? 1.5 : 1}
            vector-effect="non-scaling-stroke"></line>`)}
          <g clip-path="url(#${id}p)"><path d=${area} fill=${d.fill || d.pos} fill-opacity=".22"></path>
            <path d=${line} fill="none" stroke=${d.fill || d.pos} stroke-width="2" stroke-linejoin="round" vector-effect="non-scaling-stroke"></path></g>
          ${neg ? svg`<g clip-path="url(#${id}n)"><path d=${area} fill=${d.neg} fill-opacity=".22"></path>
            <path d=${line} fill="none" stroke=${d.neg} stroke-width="2" stroke-linejoin="round" vector-effect="non-scaling-stroke"></path></g>` : nothing}
        </svg>
        ${grid.map((v) => html`<span class="hy" style="top:${Y(v) / H * 100}%">${tl(v)}</span>`)}
        ${ticks.map((t) => html`<span class="hx" style="left:${X(t) / W * 100}%">${rng > 24 ? f.wd(t) : f.hm(t)}</span>`)}
        ${hv ? html`<i class="hdot" style="left:${X(hv.t) / W * 100}%;top:${Y(hv.v) / H * 100}%;background:${colAt(hv.v)}"></i>
          <div class="tip htip" style="left:${X(hv.t) / W * 100}%;top:${Y(hv.v) / H * 100}%;transform:translate(${X(hv.t) / W > .6 ? "calc(-100% - 12px)" : "12px"}, -50%)">
            <div class="sub">${rng > 24 ? `${f.wd(hv.t)} ` : ""}${f.hm(hv.t)}</div>
            <div style="color:${colAt(hv.v)};font-weight:500">${fmt(hv.v)}${d.neg && Math.abs(hv.v) >= 10 ? html` <span class="sub">${hv.v < 0 ? d.negLab : d.posLab}</span>` : nothing}</div></div>` : nothing}
      </div>`;
      // kerngetallen
      const mx = data.reduce((a, p) => (p.v > a.v ? p : a)), mn = data.reduce((a, p) => (p.v < a.v ? p : a));
      const avg = vals.reduce((a, v) => a + v, 0) / vals.length;
      const at = (p) => `${rng > 24 ? `${f.wd(p.t)} ` : ""}${f.hm(p.t)}`;
      const fact = (lab, val, col, sub) => html`<div><div class="lab">${lab}</div><div class="hval" style="color:${col}">${val}</div>${sub ? html`<div class="sub">${sub}</div>` : nothing}</div>`;
      facts = html`<div class="hfacts">
        ${d.neg ? html`${mx.v >= 10 ? fact(`Meeste ${d.posLab}`, big(mx.v), d.pos, at(mx)) : nothing}${mn.v <= -10 ? fact(`Meeste ${d.negLab}`, big(mn.v), d.neg, at(mn)) : nothing}`
          : html`${fact("Hoogste", big(mx.v), d.pos, at(mx))}${fact("Gemiddeld", big(avg), d.pos)}${unit === "%" ? fact("Laagste", big(mn.v), d.pos, at(mn)) : nothing}`}
      </div>`;
    }
    if (this._config.only) return html`<div class="only"><div class="hseg" role="group" aria-label="Periode">${ranges.map(([r, t]) => html`<button class=${r === h.range ? "on" : ""}
      @click=${() => this._openHist(h.key, r)}>${t}</button>`)}</div>${chart}${facts}</div>`;
    return html`<div class="ov" @click=${(e) => { if (e.target === e.currentTarget) close(); }}>
      <div class="sheet box" role="dialog" aria-label=${d.title}>
        <div class="head"><h2>${d.title}</h2>
          <div class="hseg" role="group" aria-label="Periode">${ranges.map(([r, t]) => html`<button class=${r === h.range ? "on" : ""}
            @click=${() => this._openHist(h.key, r)}>${t}</button>`)}</div>
          <button class="hclose" aria-label="Sluiten" @click=${close}>×</button></div>
        ${chart}${facts}
      </div></div>`;
  }

  render() {
    if (!this.hass || !this._config) return nothing;
    if (this._config.only_now) return this._hero();   // onderdeel van de kiosk: alleen Nu
    if (this._config.only) return this._config.only === "zon" ? html`<div class="only">${this._sun()}</div>` : this._histView();
    return html`<div class="page">
      ${this._hero()}
      ${this._warnings()}
      ${verbruikersVlak(this.hass, this._config.verbruikers, { huis: this._num(this._config.house), lees: (id) => this._rustig.num(id), open: (id) => { this._apparaat = id; this.requestUpdate(); } })}
      <div class="cols">
        <div class="col">${this._energy()}${this._gasChart()}</div>
        <div class="col">${this._price()}${this._sun()}${this._phases()}</div>
      </div>
      ${this._histView()}
      ${this._apparaat ? html`<msh-verbruik-detail .hass=${this.hass} .a=${this._config.verbruikers.find((a) => a.id === this._apparaat)}
        @msh-sluit=${() => { this._apparaat = null; this.requestUpdate(); }}></msh-verbruik-detail>` : nothing}
    </div>`;
  }

  static styles = [baseStyles, negStyles, verbruikersStyles, css`
    :host { --msh-house: #f57c00; }   /* huis: warm oranje, nog niet in gebruik */
    .hero { display: grid; grid-template-columns: repeat(var(--n), minmax(0, 1fr)); gap: 20px 32px; padding: 20px 24px; }
    .tile { display: flex; flex-direction: column; gap: 4px; }
    .clk { cursor: pointer; }
    .ov { position: fixed; inset: 0; z-index: 20; background: rgba(0, 0, 0, .45); display: grid; place-items: center; padding: 16px; }
    .sheet { width: min(760px, 100%); display: flex; flex-direction: column; gap: 14px; box-shadow: 0 12px 40px rgba(0, 0, 0, .35); }
    .sheet .head { flex-wrap: nowrap; gap: 8px 12px; }
    .sheet .head h2 { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }   /* kop altijd één regel */
    .hseg { flex: none; } .hclose { flex: none; }
    .hseg { display: flex; gap: 2px; padding: 3px; border-radius: 10px; background: var(--msh-field); margin-left: auto; }
    .hseg button { font: inherit; font-size: 13px; white-space: nowrap; border: 0; background: transparent; color: var(--secondary-text-color); padding: 5px 10px; border-radius: 8px; cursor: pointer; }
    .hseg button.on { background: var(--msh-card); color: var(--primary-text-color); box-shadow: 0 1px 3px rgba(0, 0, 0, .2); }
    .hclose { font: inherit; font-size: 22px; line-height: 1; width: 32px; height: 32px; border-radius: 50%; border: 0; cursor: pointer;
      background: var(--msh-field); color: var(--primary-text-color); flex: none; }
    .hchart { position: relative; height: 240px; margin: 4px 0 18px; }
    .hchart svg { width: 100%; height: 100%; display: block; touch-action: pan-y; }
    .hy { position: absolute; left: 0; transform: translateY(-50%); font-size: 11px; color: var(--secondary-text-color); }
    .hx { position: absolute; bottom: -18px; transform: translateX(-50%); font-size: 11px; color: var(--secondary-text-color); white-space: nowrap; }
    .hdot { position: absolute; width: 10px; height: 10px; border-radius: 50%; transform: translate(-50%, -50%); box-shadow: 0 0 0 2px var(--msh-card); pointer-events: none; }
    .htip { position: absolute; pointer-events: none; white-space: nowrap; background: var(--card-background-color, #2a2a2a);
      border: 1px solid var(--msh-line); border-radius: 8px; padding: 6px 10px; font-size: 13px; box-shadow: 0 4px 14px rgba(0, 0, 0, .25); }
    .hempty { height: 240px; margin: 4px 0 18px; display: grid; place-items: center; color: var(--secondary-text-color); }
    .hfacts { display: flex; flex-wrap: wrap; gap: 12px 40px; min-height: 66px; }   /* venster blijft even groot, ook zonder verkoop of gegevens */
    .ptab { border-spacing: 0; margin-top: 2px; } .ptab td { padding: 1px 8px 1px 0; } .ptab .lab { font-size: inherit; color: inherit; } .ptab .r { text-align: right; font-weight: 500; font-variant-numeric: tabular-nums; }
    .hfacts.pf { flex-wrap: nowrap; gap: 8px; }
    .pleg { font: inherit; color: inherit; text-align: left; border: 0; border-radius: 8px; padding: 8px 14px 8px 10px; background: var(--msh-field); cursor: pointer; }
    .pleg.off > * { opacity: .45; } .pleg.off .lab { text-decoration: line-through; }
    .pleg:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); outline-offset: 2px; }
    @container (max-width: 700px) { .hfacts.pf { gap: 6px; } .pleg { flex: 1; padding: 8px 6px 8px 8px; } .pleg .hval { font-size: 19px; } .pleg .sub { font-size: 11px; white-space: nowrap; } }
    .hval { font-size: 22px; font-weight: 500; font-variant-numeric: tabular-nums; }
    @media (max-width: 600px) { .ov { place-items: end center; padding: 0; } .sheet { border-radius: 16px 16px 0 0; }
      .sheet .head { flex-wrap: wrap; } .sheet .head h2 { flex: 1; } .hseg { order: 3; flex: 1 1 100%; margin: 0; } .hseg button { flex: 1; } }   /* telefoon: titel heel, periodes eronder */
    .small { font-size: 12px; }
    /* detailscherm van de kiosk: groot en met de vinger te bedienen */
    .only { display: flex; flex-direction: column; gap: 14px; } .only .box { background: none; border: 0; box-shadow: none; padding: 0; }
    .only .hchart, .only .hempty { height: 50vh; } .only .hchart { margin-bottom: 26px; } .only .hseg { margin: 0; align-self: flex-start; }
    .only .hseg button { font-size: 17px; padding: 11px 20px; } .only .lab, .only .sub, .only .htip, .only .legend { font-size: 16px; }
    .only .hy, .only .hx, .only .yax, .only .xax { font-size: 14px; } .only .hx { bottom: -24px; } .only .hval { font-size: 30px; }
    .only .mid { font-size: 38px; } .only .unit { font-size: 18px; } .only .sunplot, .only .yax.sy { height: 48vh; } .only .plot.sp { grid-template-columns: 40px 1fr; }
    .gauge svg { width: 100%; max-width: 240px; display: block; margin: 4px auto 0; overflow: visible; }
    .gauge .lab { text-align: center; }
    .gauge .gv { font-size: 30px; font-weight: 500; fill: var(--primary-text-color); font-variant-numeric: tabular-nums; }
    .gauge .gp { font-size: 17px; font-weight: 500; fill: var(--primary-text-color); stroke: var(--msh-card); stroke-width: 4; stroke-linejoin: round; paint-order: stroke; }   /* rand in de kaartkleur: leesbaar als de wijzer erachter staat */
    .gauge .gp.klein { font-size: 10px; }
    .gauge .nul { font-size: 11px; font-weight: 500; } .gauge .nul.ct { font-size: 14px; }
    .gauge .gu { font-size: 13px; font-weight: 400; fill: var(--secondary-text-color); }
    .gauge .end { font-size: 11px; fill: var(--secondary-text-color); }
    .hero.cockpit { padding: 18px 20px 12px; }
    .hero { position: relative; }
    .mode { position: absolute; top: 6px; right: 6px; width: 32px; height: 32px; border: 0; padding: 0; background: none;
      color: var(--secondary-text-color); cursor: pointer; display: grid; place-items: center; }
    .mode:hover { color: var(--primary-text-color); }
    .mode:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); border-radius: 6px; }
    .mode i { display: block; width: 12px; height: 12px; border: 2px solid currentColor; }
    .mode i.round { border-radius: 50%; }
    .mode i.square { border-radius: 2px; }
    .mode i.flow { width: 14px; height: 10px; border: 0; border-top: 2px dashed currentColor; border-bottom: 2px dashed currentColor; }
    .needle { transform-origin: 100px 100px; }
    .hero.flowbox { display: block; padding: 0; overflow: hidden; }
    .hero.flowbox svg { border-radius: inherit; }
    .hero.flowbox .mode { color: #fff; top: 8px; right: 8px; }
    .flowbox svg { width: 100%; display: block; }
    .fl-n { display: none; }
    .ft { fill: var(--secondary-text-color); }
    .fv { fill: var(--primary-text-color); font-weight: 500; }
    @container (max-width: 700px) { .fl-w { display: none; } .fl-n { display: block; } }
    /* onderdeel van de kiosk (msh-kiosk-card): vult het vlak waar hij in staat */
    :host([fit]) { height: 100%; container-type: size; }
    :host([fit]) .hero { height: 100%; border: 0; padding: 0; background: none; box-shadow: none; gap: 8px 16px; }
    :host([fit]) .hero > div, :host([fit]) .gauge { min-height: 0; }
    :host([fit]) .flowbox > div, :host([fit]) .gauge svg, :host([fit]) .flowbox svg { height: 100%; }
    :host([fit]) .gauge svg { max-width: none; margin: 0; }
    @container (max-aspect-ratio: 3/2) { :host([fit]) .cockpit { grid-template-columns: 1fr 1fr; grid-auto-rows: minmax(0, 1fr); } :host([fit]) .cockpit > :last-child:nth-child(odd) { grid-column: 1 / -1; } }
    .meter { height: 12px; border-radius: 6px; background: var(--msh-field); position: relative; overflow: hidden; margin-top: 2px; }   /* dikker, zelfde ruimte: extra hoogte gaat van de marge erboven af */
    .meter i { position: absolute; top: 0; bottom: 0; border-radius: 6px; transition: left .6s ease, width .6s ease, background-color .3s; }
    @media (prefers-reduced-motion: reduce) { .meter i { transition: none; } }
    .meter b { position: absolute; left: calc(50% - 1.5px); top: 0; bottom: 0; width: 3px; background: var(--primary-text-color); }
    .cols { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 1fr); gap: 16px; align-items: start; }
    .col { display: flex; flex-direction: column; gap: 16px; }
    .plot { display: grid; grid-template-columns: 30px 1fr; gap: 6px; margin-top: 16px; }
    .yax { position: relative; height: 250px; font-size: 11px; color: var(--secondary-text-color); }
    .yax span { position: absolute; right: 0; transform: translateY(-50%); }
    .c24 { width: 100%; height: 250px; display: block; touch-action: pan-y; cursor: crosshair; }
    .yax.gas, .c24.gas { height: 140px; }
    .xax { position: relative; height: 16px; font-size: 11px; color: var(--secondary-text-color); margin-top: 4px; }
    .xax span { position: absolute; transform: translateX(-50%); }
    .phases { display: flex; margin-top: 14px; }
    .phase { flex: 1; display: flex; flex-direction: column; align-items: center; gap: 2px; }
    .pbar { position: relative; width: 100%; height: 96px; margin-bottom: 4px; }
    .pbar::before { content: ""; position: absolute; inset: 0; left: calc(50% - 14px); width: 28px; border-radius: 4px; background: var(--msh-field); }
    .pbar::after { content: ""; position: absolute; left: 0; right: -.5px; top: calc(50% - 1px); height: 2px; background: var(--primary-text-color); }   /* middellijn loopt door over alle fases */
    .pbar i { position: absolute; left: calc(50% - 14px); width: 28px; transition: height .6s ease; }
    @media (prefers-reduced-motion: reduce) { .pbar i { transition: none; } }
    .pbar .vol::before { opacity: 1; }   /* boven de grens: vol rood, dat moet opvallen */
    .pval { font-size: 15px; font-weight: 500; font-variant-numeric: tabular-nums; white-space: nowrap; }
    .price { display: flex; flex-direction: column; gap: 12px; }
    .pair { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
    .pair > div { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 6px; white-space: nowrap; }   /* eenheid naast de prijs */
    .strip { display: flex; align-items: flex-end; gap: 2px; height: 46px; }
    .strip i { flex: 1; border-radius: 1px; }
    .strip i.now { outline: 2px solid var(--primary-text-color); outline-offset: 1px; z-index: 1; }
    .tiny { font-size: 11px; margin-top: 4px; }
    .line { display: flex; justify-content: space-between; gap: 12px; font-size: 14px; padding-top: 10px; border-top: 1px solid var(--msh-line); }
    .num { font-variant-numeric: tabular-nums; white-space: nowrap; }
    .three { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin: 12px 0 14px; }
    .sunplot { width: 100%; height: 90px; display: block; }
    .balken .straks { border: 1.2px dashed var(--c); border-bottom: 0; border-radius: 4px 4px 0 0; }
    .balken .was { border-top: 1.5px dashed var(--c); transform: translateY(-50%); }
    .yax.sy { height: 90px; white-space: nowrap; }
    .plot.sp { grid-template-columns: 30px 1fr; }
    @container (max-width: 700px) {
      .page { padding: 12px 8px; gap: 12px; }
      .hero { grid-template-columns: 1fr 1fr; padding: 18px 16px; }
      .big { font-size: 32px; }
      .box { padding: 16px; }
      .cols { grid-template-columns: 1fr; gap: 12px; }
      .col { gap: 12px; }
      .yax, .c24 { height: 170px; } .yax.gas, .c24.gas { height: 110px; }
    }
  `];
}

if (!customElements.get("msh-start-card")) {
  customElements.define("msh-start-card", MshStartCard);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: "msh-start-card", name: "Mijn Slim Huis: Start", description: "Dashboard Start van Mijn Slim Huis." });
}
