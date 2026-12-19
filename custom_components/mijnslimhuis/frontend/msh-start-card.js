// Mijn Slim Huis: dashboard Start als één kaart (Nu, waarschuwing, afgelopen 24 uur, stroomprijs, zon).
// Wordt door de integratie meegeleverd en geladen; de entiteit-id's komen uit de kaartconfiguratie.
import { LitElement, html, svg, nothing, css } from "./lit.js";
import {
  BUY, SELL, SELL_TEXT, SUN, BATT_CHARGE, BATT_DISCHARGE, num, ms, fx, watt, LEVELS, LABEL, levelColours, level,
  timeFmt, navigate, baseStyles,
} from "./msh-common.js";

const HOUR = 3600000;
const MAX_W = 5000;                       // volle meter
const STATS_EVERY = 5 * 60000;
/** kWh in de legenda: drie cijfers, dus onder 10 twee decimalen (0,40), vanaf 10 één (19,3). */
const kwh = (v) => fx(v, Math.abs(v) < 9.995 ? 2 : 1);
const SUN_TEXT_LIGHT = "#b8860b";   // zongeel is te licht als tekst op wit; donkerder goudgeel voor het getal
const MODE_KEY = "mijnslimhuis_cockpit";   // 0 getallen, 1 wijzers, 2 energiestroom (per apparaat)
const MODES = ["Getallen", "Wijzers", "Energiestroom"];           // uurstatistieken elke 10 minuten opnieuw ophalen

class MshStartCard extends LitElement {
  static properties = {
    hass: { attribute: false },
    _config: { state: true },
    _stats: { state: true },              // {start, hours: [{t, sun, buy, sell}]} afgelopen 24 uur
    _hover: { state: true },              // index in _stats.hours
    _mode: { state: true },               // Nu-strook: 0 getallen, 1 wijzers, 2 energiestroom; per apparaat (localStorage)
  };

  constructor() {
    super();
    this._stats = null; this._hover = null; this._tip = null; this._fetched = 0;
    try { this._mode = Math.min(2, Math.max(0, parseInt(localStorage.getItem(MODE_KEY) || "0", 10) || 0)); } catch (e) { this._mode = 0; }
  }

  setConfig(config) { this._config = config || {}; }
  getCardSize() { return 12; }

  _st(id) { return id ? this.hass?.states[id] : undefined; }
  _num(id) { const s = this._st(id); return s ? num(s.state) : null; }

  updated() {
    if (this.hass && Date.now() - this._fetched > STATS_EVERY) { this._fetched = Date.now(); this._loadStats(); }
  }

  /** Cockpit aan/uit per apparaat: iedereen logt in als familie, dus niet per gebruiker. */
  _nextMode() {
    this._mode = (this._mode + 1) % 3;
    try { localStorage.setItem(MODE_KEY, String(this._mode)); } catch (e) { /* privévenster */ }
  }

  _switch() {
    const next = MODES[(this._mode + 1) % 3];
    return html`<button class="mode" @click=${() => this._nextMode()}
      title="${MODES[this._mode]} (tik voor ${next.toLowerCase()})" aria-label="${next} tonen">
      <i class=${["square", "round", "flow"][this._mode]}></i></button>`;
  }

  /** Energie per uur uit de statistieken van Home Assistant (zelfde bron als het Energiedashboard). */
  async _loadStats() {
    const c = this._config;
    const ids = [c.solar_energy, c.net_import, c.net_export].filter(Boolean);
    if (!ids.length) return;
    const end = Math.floor(Date.now() / HOUR) * HOUR + HOUR;
    const start = end - 24 * HOUR;
    try {
      const res = await this.hass.callWS({
        type: "recorder/statistics_during_period", start_time: new Date(start).toISOString(),
        end_time: new Date(end).toISOString(), statistic_ids: ids, period: "hour", types: ["change"],
      });
      // het lopende uur staat nog niet in de uurstatistiek: optellen uit de 5-minutenstatistiek,
      // zodat er echt 24 balken staan (de laatste groeit nog)
      const cur = end - HOUR;
      let short = {};
      try {
        short = await this.hass.callWS({
          type: "recorder/statistics_during_period", start_time: new Date(cur).toISOString(),
          end_time: new Date(end).toISOString(), statistic_ids: ids, period: "5minute", types: ["change"],
        });
      } catch (e) { /* zonder 5-minutenstatistiek blijft het lopende uur leeg */ }
      const per = (id) => {
        const m = new Map();
        for (const r of (id && res[id]) || []) m.set(typeof r.start === "number" ? r.start : Date.parse(r.start), Math.max(0, r.change || 0));
        const now = (id && short[id]) || [];
        if (!m.has(cur) && now.length) m.set(cur, now.reduce((a, r) => a + Math.max(0, r.change || 0), 0));
        return m;
      };
      const S = per(c.solar_energy), I = per(c.net_import), E = per(c.net_export);
      const hours = [];
      for (let t = start; t < end; t += HOUR) {
        const sun = S.get(t) ?? 0, sell = E.get(t) ?? 0;
        hours.push({ t, used: Math.max(0, sun - sell), buy: I.get(t) ?? 0, sell, sun, known: S.has(t) || I.has(t) || E.has(t) });
      }
      this._stats = { start, hours };
    } catch (e) {
      console.warn("Mijn Slim Huis: statistieken niet op te halen", e);
    }
  }

  // ---------- Nu ----------

  _tile(label, value, unit, meter, colour) {
    return html`<div class="tile">
      <span class="lab">${label}</span>
      <div class="row"><span class="big" style=${colour ? `color:${colour}` : ""}>${value}</span><span class="unit">${unit}</span></div>
      <div class="meter">${meter}</div>
    </div>`;
  }

  /** Meter van 0 naar rechts, of vanuit het midden (net, batterij). */
  _bar(v, colour, centred = false) {
    const p = Math.min(1, Math.abs(v) / MAX_W) * (centred ? 50 : 100);
    if (!centred) return html`<i style="left:0;width:${p}%;background:${colour}"></i>`;
    return html`<i style="left:${v < 0 ? 50 - p : 50}%;width:${p}%;background:${colour}"></i><b></b>`;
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

  /** Wijzer van min tot max; de boog kleurt van `zero` tot de waarde in `colour`. */
  _gauge(label, v, min, max, colour, unit = "W", text = null, ends = ["0", "5 kW"]) {
    const T = (x) => Math.min(1, Math.max(0, (x - min) / (max - min)));
    const t = T(v), tz = T(Math.min(max, Math.max(min, 0)));
    const ticks = [];
    for (let i = 0; i <= 20; i++) {
      const major = i % 5 === 0, [x0, y0] = this._pt(i / 20, major ? 54 : 59), [x1, y1] = this._pt(i / 20, 65);
      ticks.push(svg`<line x1=${x0} y1=${y0} x2=${x1} y2=${y1} stroke="var(--secondary-text-color)"
        stroke-width=${major ? 1.6 : 0.9} opacity=${major ? 0.9 : 0.5}></line>`);
    }
    // robuuste wijzer: driehoek van 11 breed bij de as naar een punt, getekend naar rechts en dan gedraaid.
    // De balk staat direct op de waarde; de wijzer draait er in een halve seconde achteraan (CSS-transition).
    const deg = 150 + 240 * t;
    const [lx, ly] = this._pt(0, 50), [rx, ry] = this._pt(1, 50);
    // bij een wijzer vanuit het midden krijgt het woord aan de actieve kant de kleur van die kant
    const endCol = (active) => (min < 0 && active && Math.abs(v) >= 10 ? `fill:${colour};font-weight:500` : "");
    return html`<div class="tile gauge">
      <span class="lab">${label}</span>
      <svg viewBox="0 0 200 162" role="img" aria-label="${typeof label === "string" ? label : "Batterij"}: ${text ?? watt(v)} ${unit}">
        <path d=${this._arc(0, 1, 79)} fill="none" stroke="var(--msh-field)" stroke-width="22"></path>
        ${Math.abs(t - tz) > 0.002 ? svg`<path d=${this._arc(Math.min(t, tz), Math.max(t, tz), 79)} fill="none" stroke=${colour}
          stroke-width="22"></path>` : nothing}
        ${ticks}
        <text x=${lx - 4} y="160" class="end" text-anchor="middle" style=${endCol(v < 0)}>${ends[0]}</text>
        <text x=${rx + 4} y="160" class="end" text-anchor="middle" style=${endCol(v > 0)}>${ends[1]}</text>
        <polygon class="needle" points="162,100 90,94.5 90,105.5" fill="var(--primary-text-color)"
          style="transform: rotate(${deg.toFixed(2)}deg)"></polygon>
        <circle cx="100" cy="100" r="9" fill="var(--primary-text-color)"></circle>
        <circle cx="100" cy="100" r="3.5" fill="var(--msh-card)"></circle>
        <text x="100" y="140" text-anchor="middle" class="gv" style=${colour ? `fill:${colour === SUN && !this.hass.themes?.darkMode ? SUN_TEXT_LIGHT : colour}` : ""}>${text ?? watt(v)}<tspan class="gu" dx="4">${unit}</tspan></text>
      </svg>
    </div>`;
  }

  _cockpitView() {
    const c = this._config, tiles = [];
    const house = this._num(c.house);
    if (c.house && house !== null) tiles.push(this._gauge("Huis verbruikt nu", house, 0, MAX_W, "var(--msh-house)"));
    const net = this._num(c.net);
    if (c.net && net !== null) {
      tiles.push(this._gauge(net >= 0 ? "Inkoop nu" : "Verkoop nu", net, -MAX_W, MAX_W, net >= 0 ? BUY : SELL_TEXT,
        "W", null, ["verkoop", "inkoop"]));
    }
    const sun = this._num(c.solar);
    if (c.solar && sun !== null) tiles.push(this._gauge("Zon levert nu", sun, 0, MAX_W, SUN));
    const bat = this._num(c.battery), soc = this._num(c.soc);
    const socTxt = soc !== null ? html` <span class="small">(${Math.round(soc)}%)</span>` : nothing;
    if (c.battery && bat !== null) {
      const what = Math.abs(bat) < 10 ? "Batterij" : bat < 0 ? "Batterij laadt" : "Batterij ontlaadt";
      tiles.push(this._gauge(html`${what}${socTxt}`, -bat, -MAX_W, MAX_W, bat < 0 ? BATT_CHARGE : BATT_DISCHARGE,
        "W", null, ["ontladen", "laden"]));                                   // laden rechts
    } else if (c.soc && soc !== null) {
      tiles.push(this._gauge("Batterij", soc, 0, 100, BATT_DISCHARGE, "%", String(Math.round(soc)), ["0", "100"]));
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

  _flowSvg(W, H, m, P) {
    const s = m.s, cx = m.hx ?? W / 2, cy = m.hy, { ax0, ax1, ay, peak, bx, gx, hw, hh } = m;
    const f = timeFmt(this.hass), out = [];
    const width = (w) => (2 + 12 * Math.sqrt(Math.min(Math.abs(w), 5000) / 5000)) * s;
    const fx1 = (v) => v.toFixed(1);
    const id = `f${W}`;
    /** Dichte lijn d, dan recht in een pijlpunt op end in richting dir. */
    const dash = (d, col, w, end, dir) => {
      const sw = width(w), [ex, ey] = end, [dx, dy] = dir;
      const L = Math.max(16 * s, sw * 1.9), stub = 10 * s, half = Math.max(7 * s, sw * 1.25);
      const bx_ = ex - dx * L, by_ = ey - dy * L, sx_ = bx_ - dx * stub, sy_ = by_ - dy * stub;
      const tri = `${fx1(ex)},${fx1(ey)} ${fx1(bx_ + dy * half)},${fx1(by_ - dx * half)} ${fx1(bx_ - dy * half)},${fx1(by_ + dx * half)}`;
      return svg`<path d="${d} L${fx1(sx_)} ${fx1(sy_)}" fill="none" stroke=${col} stroke-width=${sw}></path>
        <line x1=${sx_} y1=${sy_} x2=${bx_ + dx} y2=${by_ + dy} stroke=${col} stroke-width=${sw}></line>
        <polygon points=${tri} fill=${col}></polygon>`;
    };
    const pill = (x, y, text, col, tint) => {
      const pw = (text.length * 9.6 + 26) * s;   // breedte naar de tekst, zodat hij op de telefoon tussen batterij en huis past
      return svg`<rect x=${x - pw / 2} y=${y - 17 * s} width=${pw} height=${34 * s} rx=${17 * s}
        fill=${tint} stroke=${col} stroke-opacity=".6"></rect>
      <text x=${x} y=${y + 6 * s} text-anchor="middle" font-size=${17 * s} font-weight="500" fill=${col}>${text}</text>`;
    };
    // zon
    if (P.sunTimes) {
      const qx = W / 2, qy = 2 * peak - ay, { rise, set } = P.sunTimes, now = Date.now();
      const up = now > rise && now < set, t = Math.min(1, Math.max(0, (now - rise) / (set - rise)));
      const sx = (1 - t) ** 2 * ax0 + 2 * (1 - t) * t * qx + t * t * ax1, sy = (1 - t) ** 2 * ay + 2 * (1 - t) * t * qy + t * t * ay;
      const q0x = (1 - t) * ax0 + t * qx, q0y = (1 - t) * ay + t * qy;
      out.push(svg`<path d="M${ax0} ${ay} Q${qx} ${qy} ${ax1} ${ay} Z" fill="url(#${id}sky)"></path>
        <path d="M${ax0} ${ay} Q${qx} ${qy} ${ax1} ${ay}" fill="none" stroke="var(--msh-field)" stroke-width=${2 * s}></path>
        <line x1=${ax0 - 20 * s} x2=${ax1 + 20 * s} y1=${ay} y2=${ay} stroke="var(--msh-line)" stroke-dasharray="${3 * s} ${5 * s}"></line>`);
      if (up) out.push(svg`<path d="M${ax0} ${ay} Q${fx1(q0x)} ${fx1(q0y)} ${fx1(sx)} ${fx1(sy)}" fill="none" stroke=${SUN} stroke-width=${2.5 * s} opacity=".8"></path>`);
      for (const [x, tm] of [[ax0, rise], [ax1, set]]) {
        out.push(svg`<circle cx=${x} cy=${ay} r=${4 * s} fill="#a08850"></circle>
          <text x=${x} y=${ay + 20 * s} text-anchor="middle" font-size=${12 * s} class="ft">${f.hm(tm)}</text>`);
      }
      if (up) {
        out.push(svg`<circle cx=${sx} cy=${sy} r=${34 * s} fill="url(#${id}glow)"></circle>
          <circle cx=${sx} cy=${sy} r=${9 * s} fill=${SUN} stroke="#fff3c4" stroke-width=${2 * s}></circle>`);
        if (P.sun !== null) {
          const px = sx > cx ? sx - 72 * s : sx + 72 * s;
          out.push(pill(px, sy, `${watt(P.sun)} W`, SUN, "rgba(227,179,65,.15)"));
          if (P.sun >= 10) {
            const top = cy - hh / 2 - 6 * s, stopy = top - 40 * s;
            out.push(dash(`M${fx1(sx)} ${fx1(sy + 12 * s)} C${fx1(sx)} ${fx1((sy + stopy) / 2 + 20 * s)} ${cx} ${fx1((sy + stopy) / 2 - 10 * s)} ${cx} ${fx1(stopy)}`,
              SUN, P.sun, [cx, top], [0, 1]));
          }
        }
      }
    }
    // batterij
    if (P.bat !== null) {
      const charging = P.bat < -10, dis = P.bat > 10, col = charging ? BATT_CHARGE : BATT_DISCHARGE;
      const mid = (bx + 30 * s + cx - hw / 2) / 2;
      if (charging) out.push(dash(`M${cx - hw / 2} ${cy}`, col, P.bat, [bx + 36 * s, cy], [-1, 0]));
      if (dis) out.push(dash(`M${bx + 40 * s} ${cy}`, col, P.bat, [cx - hw / 2 - 4 * s, cy], [1, 0]));
      if (charging || dis) {
        out.push(pill(mid, cy - 29 * s, `${watt(P.bat)} W`, col, charging ? "rgba(240,98,146,.15)" : "rgba(77,182,172,.15)"));
        out.push(svg`<text x=${mid} y=${cy + 26 * s} text-anchor="middle" font-size=${12 * s} class="ft">${charging ? "laden" : "ontladen"}</text>`);
      }
      const soc = P.soc === null ? 0 : Math.max(0, Math.min(100, P.soc)) / 100;
      out.push(svg`<g transform="translate(${bx} ${cy}) scale(${s})">
          <rect x="-10" y="-58" width="20" height="8" rx="2" fill="var(--secondary-text-color)" opacity=".7"></rect>
          <rect x="-26" y="-48" width="52" height="96" rx="8" fill="var(--msh-field)" stroke="var(--secondary-text-color)" stroke-width="2"></rect>
          <g clip-path="url(#${id}bat)"><rect x="-26" y=${48 - 96 * soc} width="52" height=${96 * soc} fill=${charging ? BATT_CHARGE : BATT_DISCHARGE} opacity=".85"></rect></g>
          ${charging ? svg`<path d="M3 -22 L-9 4 H1 L-3 24 L10 -4 H0 Z" fill="#fff" opacity=".9"></path>` : nothing}
        </g>
        <text x=${bx} y=${cy + 76 * s} text-anchor="middle" font-size=${16 * s} class="fv">${P.soc === null ? "" : `${Math.round(P.soc)}%`}</text>
        <text x=${bx} y=${cy + 94 * s} text-anchor="middle" font-size=${12 * s} class="ft">batterij</text>`);
    }
    // net
    if (P.net !== null) {
      const buying = P.net > 10, selling = P.net < -10, col = buying ? BUY : SELL;
      const mid = (cx + hw / 2 + gx - 30 * s) / 2;
      if (buying) out.push(dash(`M${gx - 46 * s} ${cy}`, col, P.net, [cx + hw / 2 + 4 * s, cy], [-1, 0]));
      if (selling) out.push(dash(`M${cx + hw / 2} ${cy}`, col, P.net, [gx - 42 * s, cy], [1, 0]));
      if (buying || selling) {
        out.push(pill(mid, cy - 29 * s, `${watt(P.net)} W`, buying ? BUY : SELL_TEXT, buying ? "rgba(72,143,194,.15)" : "rgba(154,111,208,.15)"));
        out.push(svg`<text x=${mid} y=${cy + 26 * s} text-anchor="middle" font-size=${12 * s} class="ft">${buying ? "inkoop" : "verkoop"}</text>`);
      }
      out.push(svg`<g transform="translate(${gx} ${cy}) scale(${s})" fill="none" stroke="var(--secondary-text-color)" stroke-width="2" stroke-linejoin="round">
          <path d="M-26 50 L-6 -50 H6 L26 50 M-14 10 H14 M-20 30 H20 M-10 -10 H10 M-26 -30 H26 M-18 -18 H18 M-14 10 L20 30 M14 10 L-20 30 M-10 -10 L14 10 M10 -10 L-14 10"></path>
          <path d="M-26 -30 v8 M26 -30 v8 M-18 -18 v8 M18 -18 v8" stroke-width="2.5"></path></g>
        <text x=${gx} y=${cy + 76 * s} text-anchor="middle" font-size=${16 * s} class="fv">net</text>`);
    }
    // huis
    const hy0 = cy - hh / 2 + 30 * s;
    out.push(svg`<rect x=${cx - hw / 2} y=${cy - hh / 2} width=${hw} height=${hh} rx=${18 * s} fill="var(--msh-card)"
        stroke="var(--msh-house)" stroke-width=${2 * s}></rect>
      <path d="M${cx - 22 * s} ${hy0 + 8 * s} L${cx} ${hy0 - 12 * s} L${cx + 22 * s} ${hy0 + 8 * s} M${cx - 16 * s} ${hy0 + 3 * s} V${hy0 + 24 * s} H${cx + 16 * s} V${hy0 + 3 * s}"
        fill="none" stroke="var(--msh-house)" stroke-width=${2.4 * s} stroke-linejoin="round" stroke-linecap="round"></path>
      <rect x=${cx - 4 * s} y=${hy0 + 12 * s} width=${8 * s} height=${12 * s} fill="var(--msh-house)"></rect>
      <text x=${cx} y=${cy + 22 * s} text-anchor="middle" font-size=${30 * s} class="fv">${P.house === null ? "–" : watt(P.house)}<tspan
        font-size=${14 * s} class="ft" dx=${4 * s}>W</tspan></text>
      <text x=${cx} y=${cy + 44 * s} text-anchor="middle" font-size=${12.5 * s} class="ft">huis verbruikt nu</text>`);
    return html`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Energiestroom nu">
      <defs>
        <radialGradient id="${id}glow"><stop offset="0" stop-color=${SUN} stop-opacity=".55"></stop><stop offset="1" stop-color=${SUN} stop-opacity="0"></stop></radialGradient>
        <linearGradient id="${id}sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#488fc2" stop-opacity=".16"></stop><stop offset="1" stop-color="#488fc2" stop-opacity="0"></stop></linearGradient>
        <clipPath id="${id}bat"><rect x="-26" y="-48" width="52" height="96" rx="8"></rect></clipPath>
      </defs>${out}</svg>`;
  }

  _flowView() {
    const c = this._config;
    const P = {
      house: c.house ? this._num(c.house) : null, net: c.net ? this._num(c.net) : null,
      sun: c.solar ? this._num(c.solar) : null, bat: c.battery ? this._num(c.battery) : null,
      soc: c.soc ? this._num(c.soc) : null, sunTimes: c.solar ? this._sunTimes() : null,
    };
    if (P.bat === null && P.soc !== null) P.bat = 0;
    // zonder batterij schuiven huis en net uit elkaar onder de zonneboog
    const solo = P.bat === null;
    const wide = this._flowSvg(1000, 400, { hy: 262, ax0: 170, ax1: 830, ay: 140, peak: 40, s: 1, bx: 150, hw: 190, hh: 150,
      ...(solo ? { hx: 330, gx: 760 } : { gx: 850 }) }, P);
    const narrow = this._flowSvg(400, 420, { hy: 290, ax0: 50, ax1: 350, ay: 140, peak: 60, s: 0.78, bx: 52, hw: 124, hh: 124,
      ...(solo ? { hx: 120, gx: 320 } : { gx: 348 }) }, P);
    return html`<section class="box hero flowbox"><div class="fl-w">${wide}</div><div class="fl-n">${narrow}</div>${this._switch()}</section>`;
  }

  _hero() {
    if (this._mode === 1) return this._cockpitView();
    if (this._mode === 2) return this._flowView();
    const c = this._config, tiles = [];
    const house = this._num(c.house);
    if (c.house && house !== null) tiles.push(this._tile("Huis verbruikt nu", watt(house), "W", this._bar(house, "var(--msh-house)")));
    const net = this._num(c.net);
    if (c.net && net !== null) {
      const buying = net >= 0;
      tiles.push(this._tile(buying ? "Inkoop nu" : "Verkoop nu", watt(net), "W",
        this._bar(net, buying ? BUY : SELL, true), buying ? BUY : SELL_TEXT));
    }
    const sun = this._num(c.solar);
    if (c.solar && sun !== null) tiles.push(this._tile("Zon levert nu", watt(sun), "W", this._bar(sun, SUN)));
    const bat = this._num(c.battery), soc = this._num(c.soc);
    const socTxt = soc !== null ? html` <span class="small">(${Math.round(soc)}%)</span>` : nothing;
    if (c.battery && bat !== null) {
      const what = Math.abs(bat) < 10 ? "Batterij" : bat < 0 ? "Batterij laadt" : "Batterij ontlaadt";
      const col = bat < 0 ? BATT_CHARGE : BATT_DISCHARGE;
      tiles.push(this._tile(html`${what}${socTxt}`, watt(bat), "W", this._bar(-bat, col, true)));   // laden rechts
    } else if (c.soc && soc !== null) {
      tiles.push(this._tile("Batterij", Math.round(soc), "%", this._bar(soc / 100 * MAX_W, BATT_DISCHARGE)));
    }
    if (!tiles.length) return nothing;
    return html`<section class="box hero" style="--n:${tiles.length}">${tiles}${this._switch()}</section>`;
  }

  // ---------- negatieve prijs ----------

  /** Tot wanneer de prijs van `id` onder nul blijft (einde van de aaneengesloten negatieve tijdblokken). */
  _negUntil(st) {
    const now = Date.now();
    const slots = [...(st.attributes.vandaag || []), ...(st.attributes.morgen || [])]
      .map((p) => ({ s: ms(p.start), e: ms(p.eind), v: num(p.prijs) })).filter((p) => p.s !== null);
    let i = slots.findIndex((p) => p.s <= now && now < p.e);
    if (i < 0) return null;
    while (i + 1 < slots.length && slots[i + 1].v < 0 && slots[i + 1].s === slots[i].e) i++;
    return slots[i].e;
  }

  _warnings() {
    const c = this._config, f = timeFmt(this.hass), out = [];
    for (const [id, cls, title, text] of [
      [c.sell, "sell", "Verkopen kost nu geld.", "De verkoopprijs is negatief"],
      [c.buy, "sell", "Stroom gebruiken levert nu geld op.", "De inkoopprijs is negatief"],
    ]) {
      const st = this._st(id), v = st ? num(st.state) : null;
      if (v === null || v >= 0) continue;
      const until = this._negUntil(st);
      out.push(html`<div class="alert ${cls}"><ha-icon icon="mdi:alert-outline"></ha-icon>
        <span><b>${title}</b> ${text} (${fx(v * 100)} ct)${until ? ` tot ${f.hm(until)}` : ""}.</span></div>`);
    }
    return out;
  }

  // ---------- afgelopen 24 uur ----------

  _energy() {
    const c = this._config;
    if (!c.solar_energy && !c.net_import) return nothing;
    const st = this._stats, f = timeFmt(this.hass);
    if (!st) return html`<section class="box"><h2>Afgelopen 24 uur</h2><p class="sub">Laden…</p></section>`;
    const H = st.hours, W = 240, top = 4;
    const up = Math.max(0.5, ...H.map((h) => h.used + h.buy)), down = Math.max(0, ...H.map((h) => h.sell));
    const tick = up > 4 ? 2 : up > 2 ? 1 : 0.5;
    const ymax = Math.ceil(up / tick) * tick, ymin = down ? -Math.ceil(down / tick) * tick : 0;
    const Hh = 200, y = (v) => top + (ymax - v) / (ymax - ymin) * (Hh - top);
    const bw = W / H.length;
    const bars = H.map((h, i) => {
      const x = i * bw + bw * 0.12, w = bw * 0.76, dim = this._hover !== null && this._hover !== i ? 0.45 : 1;
      return svg`<g opacity=${dim}>
        ${h.used > 0 ? svg`<rect x=${x} y=${y(h.used)} width=${w} height=${y(0) - y(h.used)} fill=${SUN}></rect>` : nothing}
        ${h.buy > 0 ? svg`<rect x=${x} y=${y(h.used + h.buy)} width=${w} height=${y(h.used) - y(h.used + h.buy)} fill=${BUY}></rect>` : nothing}
        ${h.sell > 0 ? svg`<rect x=${x} y=${y(0)} width=${w} height=${y(-h.sell) - y(0)} fill=${SELL}></rect>` : nothing}
      </g>`;
    });
    const ticks = [];
    for (let v = ymin; v <= ymax + 1e-9; v += tick) ticks.push(v);
    const hv = this._hover !== null ? H[this._hover] : null;
    const sum = (k) => H.reduce((a, h) => a + h[k], 0);
    const legend = hv
      ? html`<span class="tipline"><span><i style="background:${SUN}"></i>zon ${kwh(hv.used)} kWh</span>
          <span><i style="background:${BUY}"></i>inkoop ${kwh(hv.buy)} kWh</span>
          <span><i style="background:${SELL}"></i>verkoop ${kwh(hv.sell)} kWh</span></span>`
      : html`<span><i style="background:${SUN}"></i>zon ${kwh(sum("used"))} kWh</span>
          <span><i style="background:${BUY}"></i>inkoop ${kwh(sum("buy"))} kWh</span>
          <span><i style="background:${SELL}"></i>verkoop ${kwh(sum("sell"))} kWh</span>`;
    const pick = (e) => {
      const r = e.currentTarget.getBoundingClientRect();
      const i = Math.max(0, Math.min(H.length - 1, Math.floor((e.clientX - r.left) / r.width * H.length)));
      clearTimeout(this._tip); this._hover = i;
    };
    const release = (e) => {
      clearTimeout(this._tip);
      if (e.pointerType === "mouse" && e.type === "pointerleave") this._hover = null;
      else if (e.pointerType !== "mouse") this._tip = setTimeout(() => { this._hover = null; }, 2000);
    };
    return html`<section class="box">
      <div class="head"><h2>Afgelopen 24 uur${hv ? html`<span class="tiptime">${f.hm(hv.t)}–${f.hm(hv.t + HOUR)}</span>` : nothing}</h2><div class="legend">${legend}</div></div>
      <div class="plot">
        <div class="yax">${ticks.map((v) => html`<span style="top:${y(v) / Hh * 100}%">${fx(v, tick < 1 ? 1 : 0)}</span>`)}</div>
        <div class="area">
          <svg viewBox="0 0 ${W} ${Hh}" preserveAspectRatio="none" class="c24" role="img"
            aria-label="Zon, inkoop en verkoop per uur, afgelopen 24 uur"
            @pointermove=${pick} @pointerdown=${pick} @pointerup=${release} @pointercancel=${release} @pointerleave=${release}>
            ${ticks.map((v) => svg`<line x1="0" x2=${W} y1=${y(v)} y2=${y(v)} stroke="var(--msh-line)"
              stroke-width=${v === 0 ? 1.5 : 1} vector-effect="non-scaling-stroke"></line>`)}
            ${bars}
          </svg>
          <div class="xax">${H.map((h, i) => f.hour(h.t) % 6 === 0
            ? html`<span style="left:${(i / H.length) * 100}%">${f.hm(h.t)}</span>` : nothing)}</div>
        </div>
      </div>
    </section>`;
  }

  // ---------- stroomprijs ----------

  _price() {
    const c = this._config, buy = this._st(c.buy), sell = this._st(c.sell);
    if (!buy) return nothing;
    const f = timeFmt(this.hass), now = Date.now();
    const dark = !!this.hass.themes?.darkMode, cb = this._st(c.colourblind)?.state === "on";
    const col = levelColours(dark, cb);
    const strip = c.chart === "verkoop" && sell ? sell : buy;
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
    const lv = b !== null && known.length ? level(b * 100, lvAvg) : null;
    const lo = Math.min(0, ...slots.map((p) => p.v)), hi = Math.max(1, ...slots.map((p) => p.v));
    const blk = this._st(c.cheap3), bs = blk ? ms(blk.state) : null, be = blk ? ms(blk.attributes.eind) : null;
    const span = bs && be ? `${f.wd(bs)} ${f.hm(bs)}–${f.hm(be) === "00:00" ? "24:00" : f.hm(be)}` : null;
    return html`<section class="box price">
      <div class="head"><h2>Stroomprijs</h2>${lv ? html`<span class="pill" style="background:${col[lv]};color:${lv === "n" ? "var(--primary-text-color)" : "#fff"}">${LABEL[lv]}</span>` : nothing}</div>
      <div class="pair">
        <div><span class="big" style="color:${BUY}">${b === null ? "–" : fx(b * 100)}</span><span class="unit">ct inkoop</span></div>
        ${sell ? html`<div><span class="big" style="color:${SELL_TEXT}">${s === null ? "–" : fx(s * 100)}</span><span class="unit">ct verkoop</span></div>` : nothing}
      </div>
      ${slots.length ? html`<div>
        <div class="strip">${slots.map((p) => html`<i class=${p.s <= now && now < p.e ? "now" : ""}
          style="height:${Math.max(6, (p.v - lo) / (hi - lo) * 44)}px;background:${col[level(p.v, lvAvg)]}"></i>`)}</div>
        <div class="head sub tiny"><span>00:00</span><span>12:00</span><span>24:00</span></div>
      </div>` : nothing}
      ${span ? html`<div class="line"><span>Goedkoopste 3 uur</span><span class="num">${span}</span></div>` : nothing}
      ${c.prices_url ? html`<span class="link" role="link" tabindex="0" @click=${() => navigate(c.prices_url)}
        @keydown=${(e) => e.key === "Enter" && navigate(c.prices_url)}>Alle stroomprijzen ›</span>` : nothing}
    </section>`;
  }

  // ---------- zon ----------

  _sun() {
    const c = this._config;
    if (!c.solar_today && !c.forecast_today_remaining && !c.solar_above) return nothing;
    const f = timeFmt(this.hass), now = Date.now(), m = f.midnight(now), hNow = Math.floor(now / HOUR) * HOUR;
    const done = new Map((this._stats?.hours || []).filter((h) => h.t >= m && h.t < hNow).map((h) => [h.t, h.sun]));
    const fc = new Map(((this._st(c.solar_above)?.attributes.per_uur) || [])
      .map(([t, wh]) => [ms(t), wh / 1000]).filter(([t]) => t !== null && t >= hNow && t < m + 24 * HOUR));
    const hours = [];
    for (let t = m; t < m + 24 * HOUR; t += HOUR) {
      const past = t < hNow, v = past ? done.get(t) ?? 0 : fc.get(t) ?? 0;
      hours.push({ t, v, past });
    }
    const lit = hours.filter((h) => h.v > 0.005);
    const first = lit.length ? Math.max(0, hours.indexOf(lit[0]) - 1) : 7;
    const last = lit.length ? Math.min(23, hours.indexOf(lit[lit.length - 1]) + 1) : 17;
    const shown = hours.slice(first, last + 1), max = Math.max(0.1, ...shown.map((h) => h.v));
    const big = (label, id) => {
      const v = this._num(id);
      return id ? html`<div><div class="lab">${label}</div><div class="row"><span class="mid">${v === null ? "–" : fx(v)}</span><span class="unit">kWh</span></div></div>` : nothing;
    };
    const W = shown.length * 10;
    return html`<section class="box">
      <h2>Zon</h2>
      <div class="three">${big("Vandaag", c.solar_today)}${big("Nog verwacht", c.forecast_today_remaining)}${big("Morgen", c.forecast_tomorrow)}</div>
      ${lit.length ? html`
        <svg viewBox="0 0 ${W} 80" preserveAspectRatio="none" class="sunplot" role="img" aria-label="Zonopwek per uur vandaag">
          ${shown.map((h, i) => {
            const hh = h.v / max * 76;
            return h.past
              ? svg`<rect x=${i * 10 + 1} y=${79 - hh} width="8" height=${hh} fill=${SUN}></rect>`
              : svg`<rect x=${i * 10 + 1.5} y=${79.5 - hh} width="7" height=${Math.max(0, hh - 1)} fill="none" stroke=${SUN}
                  stroke-width="1.2" stroke-dasharray="2.5 2" vector-effect="non-scaling-stroke"></rect>`;
          })}
          <line x1="0" x2=${W} y1="79.5" y2="79.5" stroke="var(--msh-line)" vector-effect="non-scaling-stroke"></line>
        </svg>
        <div class="xax">${shown.map((h, i) => f.hour(h.t) % 3 === 0
          ? html`<span style="left:${(i + 0.5) / shown.length * 100}%">${String(f.hour(h.t)).padStart(2, "0")}</span>` : nothing)}</div>
        <div class="legend" style="margin-top:22px"><span><i style="background:${SUN}"></i>opgewekt</span>
          <span><i style="border:1.5px dashed ${SUN};width:7px;height:7px"></i>verwacht</span></div>` : nothing}
    </section>`;
  }

  render() {
    if (!this.hass || !this._config) return nothing;
    return html`<div class="page">
      ${this._hero()}
      ${this._warnings()}
      <div class="cols">
        <div class="col">${this._energy()}</div>
        <div class="col">${this._price()}${this._sun()}</div>
      </div>
    </div>`;
  }

  static styles = [baseStyles, css`
    :host { --msh-house: #f57c00; }   /* huis: warm oranje, nog niet in gebruik */
    .hero { display: grid; grid-template-columns: repeat(var(--n), minmax(0, 1fr)); gap: 20px 32px; padding: 20px 24px; }
    .tile { display: flex; flex-direction: column; gap: 4px; }
    .small { font-size: 12px; }
    .gauge svg { width: 100%; max-width: 240px; display: block; margin: 4px auto 0; overflow: visible; }
    .gauge .lab { text-align: center; }
    .gauge .gv { font-size: 30px; font-weight: 500; fill: var(--primary-text-color); font-variant-numeric: tabular-nums; }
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
    .needle { transform-origin: 100px 100px; transition: transform .5s ease-out; }
    .hero.flowbox { display: block; padding: 10px 16px 6px; }
    .flowbox svg { width: 100%; display: block; }
    .fl-n { display: none; }
    .ft { fill: var(--secondary-text-color); }
    .fv { fill: var(--primary-text-color); font-weight: 500; }
    @container (max-width: 700px) { .fl-w { display: none; } .fl-n { display: block; } .hero.flowbox { padding: 8px 6px 4px; } }
    .meter { height: 6px; border-radius: 3px; background: var(--msh-field); position: relative; overflow: hidden; margin-top: 8px; }
    .meter i { position: absolute; top: 0; bottom: 0; border-radius: 3px; }
    .meter b { position: absolute; left: 50%; top: 0; bottom: 0; width: 1px; background: var(--secondary-text-color); }
    .cols { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 1fr); gap: 16px; align-items: start; }
    .col { display: flex; flex-direction: column; gap: 16px; }
    .plot { display: grid; grid-template-columns: 30px 1fr; gap: 6px; margin-top: 16px; }
    .yax { position: relative; height: 250px; font-size: 11px; color: var(--secondary-text-color); }
    .yax span { position: absolute; right: 0; transform: translateY(-50%); }
    .c24 { width: 100%; height: 250px; display: block; touch-action: pan-y; cursor: crosshair; }
    .xax { position: relative; height: 16px; font-size: 11px; color: var(--secondary-text-color); margin-top: 4px; }
    .xax span { position: absolute; transform: translateX(-50%); }
    .tipline { display: flex; gap: 6px 14px; flex-wrap: wrap; color: var(--primary-text-color); }
    .tiptime { margin-left: 10px; font-size: .8em; font-weight: 500; color: var(--secondary-text-color); white-space: nowrap; }
    .price { display: flex; flex-direction: column; gap: 12px; }
    .pair { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
    .pair > div { display: flex; align-items: baseline; gap: 6px; white-space: nowrap; }   /* eenheid naast de prijs */
    .strip { display: flex; align-items: flex-end; gap: 2px; height: 46px; }
    .strip i { flex: 1; border-radius: 1px; }
    .strip i.now { outline: 2px solid var(--primary-text-color); outline-offset: 1px; z-index: 1; }
    .tiny { font-size: 11px; margin-top: 4px; }
    .line { display: flex; justify-content: space-between; gap: 12px; font-size: 14px; padding-top: 10px; border-top: 1px solid var(--msh-line); }
    .num { font-variant-numeric: tabular-nums; white-space: nowrap; }
    .three { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin: 12px 0 14px; }
    .sunplot { width: 100%; height: 90px; display: block; }
    @container (max-width: 700px) {
      .page { padding: 12px 8px; gap: 12px; }
      .hero { grid-template-columns: 1fr 1fr; padding: 18px 16px; }
      .big { font-size: 32px; }
      .box { padding: 16px; }
      .cols { grid-template-columns: 1fr; gap: 12px; }
      .col { gap: 12px; }
      .yax, .c24 { height: 170px; }
    }
  `];
}

if (!customElements.get("msh-start-card")) {
  customElements.define("msh-start-card", MshStartCard);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: "msh-start-card", name: "Mijn Slim Huis: Start", description: "Dashboard Start van Mijn Slim Huis." });
}
