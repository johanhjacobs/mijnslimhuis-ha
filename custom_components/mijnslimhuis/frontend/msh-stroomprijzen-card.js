/* Mijn Slim Huis: kaart Stroomprijzen (custom:msh-stroomprijzen-card).
 *
 * Eén kaart voor het hele dashboard Stroomprijzen, meegeleverd door de integratie. Alles wordt hier
 * zelf getekend (SVG en HTML), zonder ApexCharts of card-mod. De integratie zet de entiteit-id's in
 * de kaartconfiguratie (zie dashboards.py, build_prijzen); de kaart leest alleen hass.states.
 *
 * Breed scherm: Nu-strook, blokken, grafieken Vandaag en Morgen, cijfers en prijsopbouw.
 * Smal scherm (< 600 px): een eenvoudiger indeling met één grafiek en een schakelaar Vandaag/Morgen.
 */
import { LitElement, html, svg, css, nothing } from "./lit.js";
import { energyStatIds, hourlyKwh, negAlerts, negColours, negLanes, negPeriods, negStyles } from "./msh-common.js";

const H = 200;                       // hoogte van de grafiek in SVG-eenheden
const SW = 10;                       // breedte van één tijdblok in SVG-eenheden
const BUY = "#488fc2", SELL = "#9a6fd0", SELL_TEXT = "#b48ee6";
const LEVELS = ["g2", "g1", "n", "d1", "d2"];
const LABEL = { g2: "goedkoop", g1: "laag", n: "gemiddeld", d1: "hoog", d2: "duur" };
const COLOURS = {
  normal: { g2: "#4fae7f", g1: "#3a7559", d1: "#9c7342", d2: "#cf5c43" },
  colourblind: { g2: "#3d8fd1", g1: "#2c6690", d1: "#b9801f", d2: "#e0661a" },   // Okabe-Ito-achtig
};
// Licht thema: alle niveaus fel (Johan 18-12).
const COLOURS_LIGHT = {
  normal: { g2: "#16a34a", g1: "#4ade80", d1: "#f59e0b", d2: "#dc2626" },
  colourblind: { g2: "#0072b2", g1: "#56b4e9", d1: "#e69f00", d2: "#d55e00" },  // Okabe-Ito
};
const NOW_COLOURBLIND = "#CC79A7";
const SOLAR_LOW = "#8a8a8a", SOLAR_HIGH = "#e3b341";
const SUN_BAR = SOLAR_HIGH;   // gekozen zonperiodes in de prijsgrafiek
const BATTERY_LOSS = 0.2;       // deel van de stroom dat een thuisbatterij verliest, voor het rendement bij de blokken

const num = (v) => { const x = parseFloat(v); return Number.isFinite(x) ? x : null; };
const ms = (v) => { const t = Date.parse(v); return Number.isNaN(t) ? null : t; };
/** ct met een komma, minteken als echt minteken. */
const f1 = (v) => {
  const r = Math.round(v * 10) / 10;
  return (r === 0 ? "0,0" : r.toFixed(1).replace(".", ",").replace("-", "−"));
};
/** kWh met drie cijfers: onder 10 twee decimalen (0,42), anders één (12,3). */
const f2 = (v) => (v < 10 ? (Math.round(v * 100) / 100).toFixed(2) : (Math.round(v * 10) / 10).toFixed(1)).replace(".", ",");
const pct = (r) => {
  const p = Math.round(r * 100);
  return p === 0 ? "±0%" : (p > 0 ? "+" : "−") + Math.abs(p) + "%";
};
/** Prijsniveau ten opzichte van het gemiddelde van de dag (bij een gemiddelde rond nul minstens 10 ct). */
const level = (v, avg) => {
  const r = (v - avg) / Math.max(Math.abs(avg), 10);
  return r <= -0.12 ? "g2" : r <= -0.05 ? "g1" : r < 0.05 ? "n" : r < 0.12 ? "d1" : "d2";
};
const chevron = (open) => svg`<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"
  style="transform:rotate(${open ? 90 : 0}deg);transition:transform .15s"><path d="M6 3l5 5-5 5" fill="none"
  stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"></path></svg>`;

class MshStroomprijzenCard extends LitElement {
  static properties = {
    hass: { attribute: false },
    _config: { state: true },
    _hover: { state: true },     // {day, i}
    _sunHover: { state: true },  // {day, t}: aangewezen zonbalkje
    _sunSel: { state: true },    // true: zonperiodes gekozen (grafiek geel in die uren)
    _sel: { state: true },       // {hours, kinds: ["cheap"|"dear"], at, all}: één blok (at = begin) of alle blokken van één duur
    _askReset: { state: true },  // reload-icoontje wacht op "Zeker?"
    _day: { state: true },       // smal scherm: 0 vandaag, 1 morgen
    _open: { state: true },      // uitgeklapte delen van de prijsopbouw
    _mid: { state: true },       // tablet: smaller dan 900 px, dan minder in de blokkenkaart
    _narrow: { state: true },
    _hours: { state: true },     // smal scherm: gekozen blokduur
  };

  constructor() {
    super();
    this._hover = null; this._sel = null; this._sunSel = false; this._askReset = false; this._day = 0; this._open = {}; this._narrow = false; this._mid = false; this._hours = 3; this._tipTimer = null;
    this._memo = { key: null, data: null };
    this._done = new Map(); this._doneAt = 0;   // gemeten zonopwek per afgelopen uur (kWh), uit de statistiek
  }

  updated() {
    if (this.hass && this._config?.solar_energy && Date.now() - this._doneAt > 5 * 60000) {
      this._doneAt = Date.now(); this._loadDone();
    }
  }

  /** Gemeten opwek per heel uur, uit de zonnestatistieken van het Energiedashboard (alle omvormers
   * opgeteld), zodat de zonstrook hetzelfde toont als het Energiedashboard. Zonder zon in het
   * Energiedashboard: onze eigen sensor uit de kaartconfiguratie. */
  async _loadDone() {
    const H = 3600000, now = Date.now();
    const start = Math.floor(now / H) * H - 26 * H;
    try {
      const e = await energyStatIds(this.hass);
      const ids = e?.solar?.length ? e.solar : this._config.solar_energy ? [this._config.solar_energy] : [];
      const m = await hourlyKwh(this.hass, ids, start, now);
      for (const t of [...m.keys()]) if (t + H > now) m.delete(t);   // alleen afgeronde uren
      this._done = m; this._memo = { key: null, data: null }; this.requestUpdate();
    } catch (err) { /* zonder statistiek blijft het bij de verwachting */ }
  }

  setConfig(config) {
    if (!config || !config.buy) throw new Error("Geen prijssensor (buy) in de kaartconfiguratie");
    this._config = config;
  }

  getCardSize() { return 14; }

  connectedCallback() {
    super.connectedCallback();
    this._ro = new ResizeObserver(([e]) => {
      const narrow = e.contentRect.width < 600, mid = e.contentRect.width < 900;
      if (mid !== this._mid) requestAnimationFrame(() => { this._mid = mid; });
      if (narrow !== this._narrow) requestAnimationFrame(() => { this._narrow = narrow; });
    });
    this._ro.observe(this);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this._ro?.disconnect();
  }

  // ---------- tijd in de tijdzone van Home Assistant ----------

  _fmt() {
    const tz = this.hass?.config?.time_zone;
    if (this._fmtTz === tz && this._f) return this._f;
    const o = tz ? { timeZone: tz } : {};
    const time = new Intl.DateTimeFormat("nl-NL", { ...o, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
    const wd = new Intl.DateTimeFormat("nl-NL", { ...o, weekday: "short" });
    const long = new Intl.DateTimeFormat("nl-NL", { ...o, weekday: "long", day: "numeric", month: "long" });
    const key = new Intl.DateTimeFormat("en-CA", { ...o, year: "numeric", month: "2-digit", day: "2-digit" });
    const parts = new Intl.DateTimeFormat("en-GB", { ...o, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
    this._fmtTz = tz;
    this._f = {
      hm: (t) => time.format(t),
      wd: (t) => wd.format(t).replace(".", ""),
      long: (t) => long.format(t),
      day: (t) => key.format(t),
      hour: (t) => { const p = parts.formatToParts(t); return +p.find((x) => x.type === "hour").value; },
      minute: (t) => { const p = parts.formatToParts(t); return +p.find((x) => x.type === "minute").value; },
    };
    return this._f;
  }

  /** "vr 03:00–06:00", over middernacht "vr 23:00 – za 05:00", eindigt om middernacht "vr 18:00–24:00". */
  _span(s, e) {
    const f = this._fmt();
    if (f.day(s) === f.day(e)) return `${f.wd(s)} ${f.hm(s)}–${f.hm(e)}`;
    if (f.hm(e) === "00:00" && f.day(s) === f.day(e - 1)) return `${f.wd(s)} ${f.hm(s)}–24:00`;
    return `${f.wd(s)} ${f.hm(s)} – ${f.wd(e)} ${f.hm(e)}`;
  }

  // ---------- gegevens ----------

  _st(id) { return id ? this.hass.states[id] : undefined; }

  _data() {
    const c = this._config;
    const ids = [c.buy, c.sell, c.solar, c.solar_today, c.forecast_today_remaining, c.forecast_tomorrow,
      c.colourblind, c.second_choice, ...(c.blocks || []).flatMap((b) => [b.cheap, b.dear])];
    const now = Date.now();
    const key = ids.map((i) => this._st(i)?.last_updated ?? "").join("|") + "|" + Math.floor(now / 60000)
      + "|" + (this.hass.themes?.darkMode ? 1 : 0);
    if (this._memo.key !== key) this._memo = { key, data: this._compute(now) };
    return this._memo.data;
  }

  _compute(now) {
    const c = this._config, f = this._fmt();
    const buy = this._st(c.buy), sell = this._st(c.sell);
    if (!buy) return null;
    const cb = this._st(c.colourblind)?.state === "on";
    const dark = !!this.hass.themes?.darkMode;
    const pal = dark ? COLOURS : COLOURS_LIGHT;
    const col = { ...(cb ? pal.colourblind : pal.normal), n: dark ? "#3b4450" : "#c3ccd5",
      grey: dark ? "#5f6368" : "#d5d8dc" };
    const neg = negColours(dark, cb);
    const nowCol = cb ? NOW_COLOURBLIND : "var(--primary-text-color)";

    // tijdblokken van vandaag en morgen (EUR/kWh naar ct/kWh)
    const list = (st, k) => (st?.attributes?.[k] || []).map((x) => ({ s: ms(x.start), e: ms(x.eind), v: num(x.prijs) }))
      .filter((x) => x.s !== null && x.e !== null && x.v !== null).map((x) => ({ ...x, v: x.v * 100 }));
    const days = ["vandaag", "morgen"].map((k, d) => {
      const b = list(buy, k), sv = list(sell, k);
      const sellAt = new Map(sv.map((x) => [x.s, x.v]));
      const slots = b.map((x) => ({ ...x, sv: sellAt.has(x.s) ? sellAt.get(x.s) : null }));
      const avg = slots.length ? slots.reduce((a, x) => a + x.v, 0) / slots.length : 0;
      return { key: k, d, title: d ? "Morgen" : "Vandaag", slots, avg,
        sub: slots.length ? f.long(slots[0].s) : "" };
    });

    // prijsniveaus (kleuren en woorden) ten opzichte van het gemiddelde van ALLE bekende prijzen (vandaag en morgen)
    const known = days.flatMap((d) => d.slots);
    const lvAvg = known.length ? known.reduce((a, x) => a + x.v, 0) / known.length : 0;

    // één y-as voor beide dagen, ook voor de verkoopprijs
    const all = days.flatMap((d) => d.slots.flatMap((x) => (x.sv === null ? [x.v] : [x.v, x.sv])));
    const hi = Math.max(0, ...all), lo = Math.min(0, ...all);
    const range = hi - lo || 10;
    const step = range > 80 ? 20 : range > 30 ? 10 : 5;
    const ymax = Math.max(step, Math.ceil(hi / step) * step), ymin = Math.floor(lo / step) * step;
    const y = (v) => H * (ymax - v) / (ymax - ymin);
    const grid = [];
    for (let v = ymin; v <= ymax + 1e-9; v += step) grid.push({ v, top: (1 - (v - ymin) / (ymax - ymin)) * 100 });

    // zonverwachting per uur (Wh), één schaal voor beide dagen
    const solar = this._st(c.solar);
    const perUur = (solar?.attributes?.per_uur || []).map(([t, wh]) => [ms(t), num(wh)]).filter(([t, w]) => t !== null && w !== null);
    const drempel = num(solar?.attributes?.drempel) ?? 0;
    const done = this._done;
    // schaal: gemeten afgeronde uren en de verwachting van uren die nog komen; een oude, verkeerde
    // verwachting van een voorbij uur mag de schaal niet bepalen (Johan 19-12)
    // en alleen uren die in een getoonde grafiek staan: niet gisteren, en niet morgen zolang die prijzen er nog niet
    // zijn (na middernacht bleven de balken anders laag door gisteren of een zonnige morgen)
    const curHour = Math.floor(Date.now() / 3600000) * 3600000;
    const shown = days.filter((d) => d.slots.length).map((d) => [d.slots[0].s, d.slots[d.slots.length - 1].e]);
    const inShown = (t) => shown.some(([a, b]) => t >= a && t < b);
    const maxWh = Math.max(0, ...perUur.filter(([t]) => t >= curHour && !done.has(t) && inShown(t)).map(([, w]) => w),
      ...[...done.entries()].filter(([t]) => inShown(t)).map(([, k]) => k * 1000));
    const kwh = (id) => num(this._st(id)?.state);

    // blokken: van het vroegste lopende blok (of een uur terug) tot de laatst bekende prijs
    // per duur en kleur: alle lopende en komende blokken op volgorde (1e keus, 2e keus en wat nog niet vastligt);
    // cheap en dear zijn het eerste blok waar het om gaat: vast en 1e keus, anders verwacht, anders 2e keus
    const main = (l) => l.find((x) => x.keus === 1 && !x.exp) ?? l.find((x) => x.exp) ?? l[0] ?? null;
    // 2e keus alleen als dat op Systeem aan staat
    const second = this._st(c.second_choice)?.state === "on";
    const blocks = (c.blocks || []).map((b) => {
      const list = (id) => (this._st(id)?.attributes?.blokken || []).map((x) => {
        const avg = num(x.gemiddelde_prijs);
        return { s: ms(x.begin), e: ms(x.eind), avg: avg === null ? null : avg * 100, keus: x.keus, exp: !!x.verwacht };
      }).filter((x) => x.s !== null && x.e !== null && x.e > now && (second || x.keus !== 2));
      const all = { cheap: list(b.cheap), dear: list(b.dear) };
      return { hours: b.hours, all, cheap: main(all.cheap), dear: main(all.dear) };
    });
    const allSlots = days.flatMap((d) => d.slots);
    let first = Math.floor(now / 3600000) * 3600000 - 3600000;
    for (const b of blocks) for (const x of [...b.all.cheap, ...b.all.dear]) first = Math.min(first, x.s);
    const last = allSlots.length ? allSlots[allSlots.length - 1].e : first + 6 * 3600000;
    const inWin = allSlots.filter((x) => x.s >= first && x.s < last);
    const wAvg = inWin.length ? inWin.reduce((a, x) => a + x.v, 0) / inWin.length : null;

    return { buy, sell, col, neg, nowCol, days, ymin, ymax, y, grid, perUur, done, drempel, maxWh, kwh, blocks, first, last, wAvg, lvAvg, now };
  }

  // ---------- onderdelen ----------

  render() {
    if (!this._config || !this.hass) return nothing;
    const D = this._data();
    if (!D) return html`<div class="box">De dynamische stroomprijzen zijn (nog) niet beschikbaar.</div>`;
    return this._narrow ? this._renderNarrow(D) : this._renderWide(D);
  }

  _renderWide(D) {
    return html`
      <div class="page">
        ${this._negAlerts(D)}
        ${this._hero(D)}
        ${this._blocksCard(D)}
        <div class="cols">
          <div class="main">${D.days.map((d) => this._chartCard(D, d))}</div>
          <div class="side">${this._statsCard(D)}${this._buildCard(D)}</div>
        </div>
        ${this._link()}
      </div>`;
  }

  _renderNarrow(D) {
    // zonder prijzen van morgen is Morgen niet te kiezen (en valt een gekozen Morgen terug op Vandaag)
    const has = (i) => i === 0 || D.days[i].slots.length > 0;
    const d = has(this._day) ? D.days[this._day] : D.days[0];
    const seg = (on) => (on ? "seg on" : "seg");
    return html`
      <div class="page narrow">
        ${this._negAlerts(D)}
        ${this._heroNarrow(D)}
        ${this._blocksNarrow(D)}
        <section class="box">
          <div class="segs two" role="group" aria-label="Dag">
            ${D.days.map((x, i) => html`<button class=${seg(d === x)} aria-pressed=${d === x ? "true" : "false"}
              ?disabled=${!has(i)} @click=${() => { this._day = i; this._hover = null; }}>${has(i) ? x.title : `${x.title} na 13:00`}</button>`)}
          </div>
          ${this._chart(D, d, true)}
          ${this._statsLine(D, d)}
        </section>
        ${this._buildNarrow(D)}
        ${this._link()}
      </div>`;
  }

  _nowInfo(D) {
    const b = num(D.buy.state), s = D.sell ? num(D.sell.state) : null;
    const t = D.days[0].slots.find((x) => x.s <= D.now && D.now < x.e);
    const avg = D.days[0].avg;
    const lv = b === null ? "n" : level(b * 100, D.lvAvg);
    return { b: b === null ? null : b * 100, s: s === null ? null : s * 100, t, avg, lv,
      lvText: LABEL[lv][0].toUpperCase() + LABEL[lv].slice(1), lvBg: D.col[lv] };
  }

  /** Verkoop- en inkoopprijzen van vandaag en morgen als [{s, e, v}]. */
  _negSlots(D) {
    const all = D.days.flatMap((d) => d.slots);
    return { sell: all.map((x) => ({ s: x.s, e: x.e, v: x.sv })), buy: all };
  }

  _negAlerts(D) {
    const p = this._negSlots(D);
    return negAlerts(this.hass, p.sell, p.buy, D.neg);
  }

  /** Stijl voor een prijs onder nul: gevuld vlak in de waarschuwingskleur. */
  _negStyle(D, kind, v) { return v !== null && Math.round(v * 10) < 0 ? `--c:${D.neg[kind]};--t:${D.neg[`${kind}Text`]}` : ""; }

  _cheap3(D) {
    const b = D.blocks.find((x) => x.hours === 3)?.cheap;
    if (!b || b.keus !== 1 || b.exp) return null;             // alleen als het vastligt
    const f = this._fmt();
    const day = f.day(b.s) === f.day(D.now) ? "Vandaag" : "Morgen";
    const time = f.day(b.s) === f.day(b.e) || f.hm(b.e) === "00:00" ? `${f.hm(b.s)}–${f.hm(b.e) === "00:00" ? "24:00" : f.hm(b.e)}`
      : `${f.hm(b.s)} – ${f.wd(b.e)} ${f.hm(b.e)}`;
    return { day, time, p: b.avg !== null && D.wAvg ? `${f1(Math.abs(D.wAvg - b.avg))} ct ${b.avg <= D.wAvg ? "onder" : "boven"} gemiddeld` : null };
  }

  _hero(D) {
    const n = this._nowInfo(D), f = this._fmt();
    const m = D.days[1].slots.length ? D.days[1].avg : null;
    const c3 = this._cheap3(D);
    return html`
      <section class="box hero">
        <div class="stat">
          <span class="lab">Nu${n.t ? ` · ${f.hm(n.t.s)}–${f.hm(n.t.e)}` : ""}</span>
          <div class="row"><span class="big buy ${this._negStyle(D, "buy", n.b) ? "negnum" : ""}" style=${this._negStyle(D, "buy", n.b)}>${n.b === null ? "–" : f1(n.b)}</span><span class="unit">ct inkoop</span></div>
          <div class="row wrap">
            ${n.s !== null ? html`<span class="sell ${this._negStyle(D, "sell", n.s) ? "negnum" : ""}" style=${this._negStyle(D, "sell", n.s)}>${f1(n.s)} ct verkoop</span>` : nothing}
            <span class="pill" style="background:${n.lvBg}">${n.lvText}</span>
          </div>
        </div>
        <div class="stat">
          <span class="lab">Gemiddeld vandaag</span>
          <div class="row"><span class="mid">${D.days[0].slots.length ? f1(n.avg) : "–"}</span><span class="unit">ct</span></div>
          ${n.b !== null && D.days[0].slots.length ? html`<span class="sub">Nu ${pct((n.b - n.avg) / Math.max(Math.abs(n.avg), 10))} ten opzichte van gemiddeld</span>` : nothing}
        </div>
        <div class="stat">
          <span class="lab">Gemiddeld morgen</span>
          ${m === null ? html`<span class="sub">De prijzen voor morgen komen rond 13:00.</span>` : html`
            <div class="row"><span class="mid">${f1(m)}</span><span class="unit">ct</span></div>
            <span class="sub">${pct((m - n.avg) / Math.max(Math.abs(n.avg), 10))} ten opzichte van vandaag</span>`}
        </div>
        ${c3 ? html`<div class="stat">
          <span class="lab">Goedkoopste 3 uur</span>
          <div class="mid">${c3.time}</div>
          <span class="sub">${c3.day}${c3.p ? ` · ${c3.p}` : ""}</span>
        </div>` : nothing}
      </section>`;
  }

  _heroNarrow(D) {
    const n = this._nowInfo(D), f = this._fmt();
    const m = D.days[1].slots.length ? D.days[1].avg : null;
    return html`
      <section class="box">
        <div class="row between"><span class="lab">Nu${n.t ? ` · ${f.hm(n.t.s)}–${f.hm(n.t.e)}` : ""}</span>
          <span class="pill" style="background:${n.lvBg}">${n.lvText}</span></div>
        <div class="pair">
          <div><span class="big buy ${this._negStyle(D, "buy", n.b) ? "negnum" : ""}" style=${this._negStyle(D, "buy", n.b)}>${n.b === null ? "–" : f1(n.b)}</span><span class="unit ctu">ct</span><div class="unit">inkoop</div></div>
          ${n.s !== null ? html`<div><span class="big selltxt ${this._negStyle(D, "sell", n.s) ? "negnum" : ""}" style=${this._negStyle(D, "sell", n.s)}>${f1(n.s)}</span><span class="unit ctu">ct</span><div class="unit">verkoop</div></div>` : nothing}
        </div>
        <div class="sub divided">${m === null ? "De prijzen voor morgen komen rond 13:00."
          : `Morgen gemiddeld ${f1(m)} ct, ${pct((m - n.avg) / Math.max(Math.abs(n.avg), 10))} ten opzichte van vandaag`}</div>
      </section>`;
  }

  // ---------- grafiek ----------

  _chartCard(D, d) {
    return html`
      <section class="box">
        <div class="head">
          <div class="row"><h2>${d.title}</h2><span class="sub">${d.sub}</span></div>
          ${d.slots.length ? html`<div class="legend">
            <span class="row">goedkoop<span class="sw">${LEVELS.map((l) => html`<i style="background:${D.col[l]}"></i>`)}</span>duur</span>
            <span class="row"><i class="line buyl"></i>inkoop</span>
            ${D.sell ? html`<span class="row"><i class="line"></i>verkoop</span>` : nothing}
          </div>` : nothing}
        </div>
        ${this._chart(D, d, false)}
      </section>`;
  }

  _chart(D, d, narrow) {
    if (!d.slots.length) {
      return html`<div class="sub empty">${d.d ? "De prijzen voor morgen komen rond 13:00." : "Nog geen prijzen voor vandaag."}</div>`;
    }
    const f = this._fmt(), n = d.slots.length, W = n * SW, y0 = D.y(0);
    // balken per prijsniveau, één pad per kleur; met een gekozen blok alles grijs behalve dat blok
    const sunSel = this._sunSel ? (this._sunPeriods(D) || []).map((p) => ({ s: p.a, e: p.b, kind: "sun" })) : [];
    const sbs = sunSel.length ? sunSel : this._selBlocks(D), sb = sbs.length || this._sunSel ? sbs : null;
    const paths = Object.fromEntries([...LEVELS, "grey", "cheap", "dear", "sun"].map((l) => [l, ""]));
    d.slots.forEach((x, i) => {
      const yv = D.y(x.v), top = Math.min(yv, y0), h = Math.max(Math.abs(y0 - yv), 0.5);
      const hit = sb && sbs.find((b) => x.s < b.e && x.e > b.s);
      const key = !sb ? level(x.v, D.lvAvg) : hit ? hit.kind : "grey";
      paths[key] += `M${i * SW + 1} ${top.toFixed(1)}h${SW - 2}v${h.toFixed(1)}h-${SW - 2}Z`;
    });
    const fills = sb ? [["grey", D.col.grey], ["cheap", D.col.g2], ["dear", D.col.d2], ["sun", SUN_BAR]] : LEVELS.map((l) => [l, D.col[l]]);
    const pts = (k) => d.slots.map((x, i) => (x[k] === null ? null : `${i * SW + SW / 2},${D.y(x[k]).toFixed(1)}`))
      .filter(Boolean).join(" ");
    const buyLine = pts("v"), line = D.sell ? pts("sv") : "";
    // zon
    const ds = d.slots[0].s, de = d.slots[n - 1].e;
    let sunLow = "", sunHigh = "", high = 0;
    const sunHours = [];   // [begin, Wh, x, breedte, gemeten?, verwacht Wh] per uur met zon, voor het aanwijzen
    if (D.maxWh > 0) {
      // afgeronde uren: gemeten opwek; daarna de verwachting
      const fc = new Map(D.perUur);
      const hrs = [...new Set([...fc.keys(), ...D.done.keys()])].sort((a, b) => a - b);
      for (const t of hrs) {
        const meas = D.done.has(t), wh = meas ? D.done.get(t) * 1000 : fc.get(t);
        if (t < ds || t >= de || !(wh > 0)) continue;
        const x = (t - ds) / (de - ds) * W, w = 3600000 / (de - ds) * W;
        const hAll = Math.min(wh / D.maxWh, 1) * 23, hLow = Math.min(Math.min(wh, D.drempel) / D.maxWh * 23, hAll);
        const x0 = (x + w * 0.125).toFixed(1), bw = (w * 0.75).toFixed(1);
        sunHours.push([t, wh, x, w, meas, fc.get(t) ?? null]);
        sunLow += `M${x0} 24h${bw}v-${hLow.toFixed(1)}h-${bw}Z`;
        if (wh > D.drempel) { sunHigh += `M${x0} ${(24 - hLow).toFixed(1)}h${bw}v-${(hAll - hLow).toFixed(1)}h-${bw}Z`; high += wh - D.drempel; }
      }
    }
    const c = this._config;
    const tot = d.d ? D.kwh(c.forecast_tomorrow)
      : (D.kwh(c.solar_today) !== null && D.kwh(c.forecast_today_remaining) !== null
        ? D.kwh(c.solar_today) + D.kwh(c.forecast_today_remaining) : null);
    const sunText = [tot !== null ? `Zon ≈ ${f1(tot)} kWh` : "Zon",
      high > 0 ? `boven ${Math.round(D.drempel)} W ≈ ${f1(high / 1000)} kWh` : `geen zon boven ${Math.round(D.drempel)} W`].join(" · ");
    // tijdas: ronde uren, om de 3 uur (smal: om de 6 uur)
    const ticks = [];
    d.slots.forEach((x, i) => {
      if (f.minute(x.s) !== 0) return;
      const h = f.hour(x.s);
      if (h % (narrow ? 6 : 3)) return;
      ticks.push({ left: i / n * 100, text: f.hm(x.s) });
    });
    // nu
    const ni = d.d ? -1 : d.slots.findIndex((x) => x.s <= D.now && D.now < x.e);
    const nowLeft = ni < 0 ? null : (ni + (D.now - d.slots[ni].s) / (d.slots[ni].e - d.slots[ni].s)) / n * 100;
    // aanwijzen
    const hv = this._hover && this._hover.day === d.d ? this._hover.i : null;
    const tt = hv === null ? null : (() => {
      const x = d.slots[hv], lp = (hv + 0.5) / n * 100;
      return { x, lp, lv: LABEL[level(x.v, D.lvAvg)],
        shift: lp > 50 ? "calc(-100% - 12px)" : "12px", top: Math.min(D.y(x.v), y0), h: Math.abs(y0 - D.y(x.v)) };
    })();
    const move = (e) => {
      clearTimeout(this._tipTimer);
      const r = e.currentTarget.getBoundingClientRect();
      const i = Math.min(n - 1, Math.max(0, Math.floor((e.clientX - r.left) / r.width * n)));
      const yv = D.y(d.slots[i].v);
      const top = Math.min(yv, y0) / H * r.height, bottom = Math.max(yv, y0) / H * r.height;
      const py = e.clientY - r.top;
      if (py >= top - 3 && py <= bottom + 3) {
        if (!this._hover || this._hover.day !== d.d || this._hover.i !== i) this._hover = { day: d.d, i };
      } else if (this._hover) this._hover = null;
    };
    const leave = (e) => { if (e.pointerType === "mouse") { clearTimeout(this._tipTimer); this._hover = null; } };
    // na loslaten (tik of klik) verdwijnt de popup na 2 seconden
    const up = () => { clearTimeout(this._tipTimer); this._tipTimer = setTimeout(() => { this._hover = null; }, 2000); };
    // zonbalkje aanwijzen: uur en verwachte kWh
    const sh = this._sunHover && this._sunHover.day === d.d ? sunHours.find(([t]) => t === this._sunHover.t) : null;
    const sunMove = (e) => {
      clearTimeout(this._tipTimer);
      const r = e.currentTarget.getBoundingClientRect(), px = (e.clientX - r.left) / r.width * W;
      const hit = sunHours.find(([, , x, w]) => px >= x && px < x + w);
      if (hit && (!this._sunHover || this._sunHover.day !== d.d || this._sunHover.t !== hit[0])) this._sunHover = { day: d.d, t: hit[0] };
      else if (!hit && this._sunHover) this._sunHover = null;
    };
    const sunLeave = (e) => { if (e.pointerType === "mouse") { clearTimeout(this._tipTimer); this._sunHover = null; } };
    const sunUp = () => { clearTimeout(this._tipTimer); this._tipTimer = setTimeout(() => { this._sunHover = null; }, 2000); };
    const sunTip = sh ? (() => {
      const lp = (sh[2] + sh[3] / 2) / W * 100;
      return html`<div class="tip stip" style="left:${lp}%;transform:translateX(${lp > 50 ? "calc(-100% - 12px)" : "12px"})">
        <div class="sub">${f.hm(sh[0])}–${f.hm(sh[0] + 3600000)} · zon ${sh[4] ? "gemeten" : "verwacht"}</div>
        <div class="tr" style="color:${this.hass.themes?.darkMode ? "#e3b341" : "#b8860b"}"><span>Opwek</span><span>${f2(sh[1] / 1000)} kWh</span></div>
        ${sh[4] && sh[5] !== null ? html`<div class="tr" style="color:var(--secondary-text-color)"><span>Verwacht</span><span>${f2(sh[5] / 1000)} kWh</span></div>` : nothing}</div>`;
    })() : nothing;
    const gut = narrow ? 26 : 30;
    return html`
      ${D.maxWh > 0 ? html`
        <div class="sunlab" style="margin-left:${gut}px">${sunText}</div>
        <div class="sun" style="margin-left:${gut}px">
          <svg viewBox="0 0 ${W} 24" preserveAspectRatio="none" aria-hidden="true">
            <path d=${sunLow || "M0 0"} fill=${SOLAR_LOW}></path><path d=${sunHigh || "M0 0"} fill=${SOLAR_HIGH}></path>
            ${sh ? svg`<rect x=${sh[2] + sh[3] * 0.125} y="0" width=${sh[3] * 0.75} height="24" fill="var(--primary-text-color)" opacity="0.12"></rect>` : nothing}
          </svg>
          <div class="hit" @pointermove=${sunMove} @pointerdown=${sunMove} @pointerup=${sunUp} @pointercancel=${sunUp} @pointerleave=${sunLeave}></div>
          ${sunTip}
        </div>` : nothing}
      <div class="plot" style="margin-left:${gut}px;height:${narrow ? 180 : 210}px">
        ${negPeriods(d.slots.map((x) => ({ s: x.s, e: x.e, v: x.sv }))).map((p) => html`<div class="nband" style="left:${(p.s - ds) / (de - ds) * 100}%;width:${(p.e - p.s) / (de - ds) * 100}%;--c:${D.neg.sell}"></div>`)}
        ${D.grid.map((g) => html`<div class="gl" style="top:${g.top}%"><span style="left:-${gut}px;width:${gut - 6}px">${Math.round(g.v)}</span></div>`)}
        <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img"
          aria-label="${d.title}: inkoopprijs per tijdblok van ${f1(Math.min(...d.slots.map((x) => x.v)))} tot ${f1(Math.max(...d.slots.map((x) => x.v)))} ct">
          ${fills.map(([k, c]) => svg`<path d=${paths[k] || "M0 0"} fill=${c}></path>`)}
          ${tt ? svg`<rect x=${hv * SW + 1} y=${tt.top} width=${SW - 2} height=${Math.max(tt.h, 0.5)} fill="#ffffff" opacity="0.25"></rect>` : nothing}
          ${[[buyLine, BUY], [line, SELL]].filter(([p]) => p).map(([p, c]) => svg`
            <polyline points=${p} fill="none" stroke=${this.hass.themes?.darkMode ? "var(--msh-card)" : "rgba(255,255,255,.85)"} stroke-width="5" stroke-linejoin="round" vector-effect="non-scaling-stroke"></polyline>
            <polyline points=${p} fill="none" stroke=${c} stroke-width="2.4" stroke-linejoin="round" vector-effect="non-scaling-stroke"></polyline>`)}
        </svg>
        ${nowLeft !== null ? html`<div class="now" style="left:${nowLeft}%;border-color:${D.nowCol};top:${D.maxWh > 0 ? -30 : 0}px">
          <span style="color:${D.nowCol}">Nu</span></div>` : nothing}
        <div class="hit" @pointermove=${move} @pointerdown=${move} @pointerup=${up} @pointercancel=${up} @pointerleave=${leave}></div>
        ${tt ? html`
          <div class="tip" style="left:${tt.lp}%;transform:translateX(${tt.shift})">
            <div class="sub">${f.hm(tt.x.s)}–${f.hm(tt.x.e)} · ${tt.lv}</div>
            <div class="tr"><span>Inkoop</span><span>${f1(tt.x.v)} ct</span></div>
            ${tt.x.sv !== null ? html`<div class="tr sv"><span>Verkoop</span><span>${f1(tt.x.sv)} ct</span></div>
              ${Math.round(tt.x.sv * 10) < 0 ? html`<div style="color:${D.neg.sell};font-weight:700">verkopen kost geld</div>` : nothing}` : nothing}
          </div>` : nothing}
      </div>
      <div style="margin-left:${gut}px">${negLanes(d.slots.map((x) => ({ s: x.s, e: x.e, v: x.sv })), d.slots, D.neg, ds, de)}</div>
      <div class="xax" style="margin-left:${gut}px">
        ${ticks.map((t) => html`<span style="left:${t.left}%">${t.text}</span>`)}
      </div>`;
  }

  // ---------- blokken ----------

  /** De gekozen blokken, met hun soort: één blok, of met `all` alle blokken van een duur (ook 2e keus en verwacht). */
  _selBlocks(D) {
    const b = this._sel && D.blocks.find((x) => x.hours === this._sel.hours);
    if (!b) return [];
    return this._sel.kinds.flatMap((kind) => b.all[kind].filter((x) => this._isSel(b, kind, x)).map((x) => ({ ...x, kind })));
  }

  /** Tik op de duur: alle goedkoopste en duurste blokken samen aan, of alles uit. */
  _pickAll(hours) {
    this._sel = this._sel?.all && this._sel.hours === hours ? null : { hours, kinds: ["cheap", "dear"], all: true };
    this._sunSel = false;
    this._hours = hours;
  }

  /** Telefoon: ligt wat je kiest helemaal in vandaag of morgen, dan toont de grafiek die dag. */
  _follow(D, s, e) {
    const i = [0, 1].find((k) => { const sl = D.days[k].slots; return sl.length && s >= sl[0].s && e <= sl[sl.length - 1].e; });
    if (i !== undefined) { this._day = i; this._hover = null; }
  }

  /** Is blok x van duur b gekozen? Zonder all en at gaat het om het eerste blok van die soort (zie main in _data). */
  _isSel(b, kind, x) {
    const sel = this._sel;
    if (!sel || sel.hours !== b.hours || !sel.kinds.includes(kind)) return false;
    return !!sel.all || (sel.at ? sel.at === x.s : x === b[kind]);
  }

  _pick(b, kind, x) {
    // tikken kiest alleen dit blok (de rest gaat uit); nog eens tikken zet het uit.
    // Alles van één duur: op de pc tik op de duur, op de telefoon dubbeltik op de duur.
    const only = !this._sel?.all && this._isSel(b, kind, x);
    this._sel = only ? null : { hours: b.hours, kinds: [kind], at: x.s };
    this._sunSel = false;
    this._hours = b.hours;
  }

  _blockRows(D) {
    const span = D.last - D.first;
    const pos = (x) => ({ l: Math.max(0, (x.s - D.first) / span * 100), w: Math.max(0.4, (Math.min(x.e, D.last) - Math.max(x.s, D.first)) / span * 100) });
    // De twee blokken van een duur staan op tijd (eerste eerst), daarachter het rendement alsof je een thuisbatterij
    // in groen laadt en in rood gebruikt, ná verlies, per ingekochte kWh: 0,8 x duur - goedkoop (Johan 24-12).
    // Voor iedereen gelijk, ook zonder batterij. Komt rood eerst, dan is er geen rendement en blijft het leeg.
    // Bij een groene prijs van 1 ct of lager zegt een percentage niets meer: dan alleen de ct.
    const yieldOf = (b, order) => {
      if (order.length !== 2 || order[0].kind !== "cheap" || order.some((x) => x.keus !== 1 || x.exp || x.avg === null)) return null;
      const d = b.dear.avg * (1 - BATTERY_LOSS) - b.cheap.avg;
      return { ct: `${d >= 0.05 ? "+" : ""}${f1(Math.abs(d) < 0.05 ? 0 : d)} ct`, p: b.cheap.avg > 1 ? pct(d / b.cheap.avg) : "" };
    };
    return D.blocks.map((b) => {
      const one = (kind, x) => {
        if (!x) return null;
        const sel = this._isSel(b, kind, x);
        return { ...x, ...pos(x), kind, sel, text: this._span(x.s, x.e), now: x.s <= D.now && D.now < x.e,
          colour: kind === "cheap" ? D.col.g2 : D.col.d2, name: kind === "cheap" ? "Goedkoopste" : "Duurste",
          ct: x.avg === null ? null : `${f1(x.avg)} ct`, p: x.exp ? "verwacht" : x.keus === 2 ? "2e keus" : "", pick: () => { this._pick(b, kind, x); if (this._sel) this._follow(D, x.s, x.e); } };
      };
      const cheap = one("cheap", b.cheap), dear = one("dear", b.dear);
      const track = ["cheap", "dear"].flatMap((k) => b.all[k].map((x) => one(k, x))).sort((a, z) => a.s - z.s);
      const order = [cheap, dear].filter(Boolean).sort((a, z) => a.s - z.s);
      // telefoon: onder de 1e keus ook de andere blokken die nog komen
      const list = [...order, ...track.filter((x) => x.e > D.now && !order.some((o) => o.kind === x.kind && o.s === x.s))].sort((a, z) => a.s - z.s);
      return { hours: b.hours, cheap, dear, order, track, list, y: yieldOf(b, order) };
    });
  }

  _axis(D, narrow) {
    const f = this._fmt(), span = D.last - D.first, out = [], mids = [];
    const hrs = span / 3600000;
    const step = hrs <= 12 ? 3 : narrow ? (hrs <= 24 ? 6 : 12) : 6;
    for (let t = Math.ceil(D.first / 3600000) * 3600000; t <= D.last; t += 3600000) {
      const h = f.hour(t), left = (t - D.first) / span * 100;
      if (h === 0 && t > D.first && t < D.last) mids.push(left);
      if (h % step) continue;
      const text = t === D.last && h === 0 ? `${f.wd(t - 1)} 24:00` : `${f.wd(t)} ${f.hm(t)}`;
      out.push({ left, text, shift: left < 6 ? "0" : left > 94 ? "-100%" : "-50%" });
    }
    return { ticks: out, mids };
  }

  _sunPeriods(D) {
    const st = this._st(this._config.solar);
    if (!st) return null;
    const span = D.last - D.first;
    return (st.attributes?.periodes || []).map(([a, b]) => [ms(a), ms(b)])
      .filter(([a, b]) => a !== null && b !== null && b > D.first && a < D.last)
      .map(([a, b]) => ({ a, b, l: (Math.max(a, D.first) - D.first) / span * 100, w: (Math.min(b, D.last) - Math.max(a, D.first)) / span * 100 }));
  }

  /** Daggrenzen, voor elke strook (inkoop, blokken en zon). De Nu-streep loopt er in één keer doorheen (_nowLine). */
  _guides(ax) { return ax.mids.map((m) => html`<div class="mid" style="left:${m}%"></div>`); }

  /** Eén lange Nu-streep over alle stroken. */
  _nowLine(D) {
    const left = (D.now - D.first) / (D.last - D.first) * 100;
    return left >= 0 && left <= 100 ? html`<div class="nl" style="left:${left}%;border-color:${D.nowCol}"><span style=${left > 90 ? "right:5px" : "left:5px"}>Nu</span></div>` : nothing;
  }

  _track(D, r, ax, small) {
    const anySel = !!this._sel || this._sunSel;
    // 1e keus vol, 2e keus lichter, verwacht (ligt nog niet vast) alleen een stippelrand
    const blk = (x) => {
      const c = anySel && !x.sel ? D.col.grey : x.colour;
      const look = x.exp ? `background:transparent;border:2px dashed ${c}` : x.keus !== 2 || c === D.col.grey ? `background:${c}`
        : x.sel ? `background:color-mix(in srgb, ${c} 45%, var(--msh-card))` : `background:${c};opacity:.45`;   // gekozen: rand wel vol
      return html`<button class="tb" style="left:${x.l}%;width:${x.w}%;${look};z-index:${x.sel ? 2 : 1};${x.sel ? "box-shadow:0 0 0 2px var(--msh-card),0 0 0 4px var(--primary-text-color)" : ""}"
        aria-label="${x.name} blok van ${r.hours} uur, ${x.text}${x.exp ? ", verwacht" : ""}${x.keus === 2 ? ", 2e keus" : ""}" aria-pressed=${x.sel ? "true" : "false"} @click=${x.pick}></button>`;
    };
    const clear = (e) => { if (e.target === e.currentTarget) { this._sel = null; this._sunSel = false; } };
    return html`<div class="track ${small ? "small" : ""}" @click=${clear}>
      ${this._guides(ax)}
      ${r.track.map(blk)}
    </div>`;
  }

  /** Gemiddelde prijs van de gekozen blokken, voor in de kop. */
  _selText(D) {
    const sel = this._selBlocks(D).sort((a, b) => a.s - b.s), name = { cheap: "Goedkoopste", dear: "Duurste" };
    const ct = (x) => (x.avg === null ? "–" : f1(x.avg));
    if (sel.length === 1) {
      const [x] = sel;
      // de tijd van een 2e keus staat niet in de lijst rechts, dus hier
      return `${name[x.kind]}${x.exp ? ", verwacht" : ""}${x.keus === 2 ? `, 2e keus, ${this._span(x.s, x.e)}` : ""}${x.exp || x.keus === 2 ? "," : ""} gemiddeld ${ct(x)} ct`;
    }
    return [...new Set(sel.map((x) => x.kind))].map((k) => `${name[k]} gemiddeld ${sel.filter((x) => x.kind === k).map(ct).join(" en ")} ct`).join(" · ");
  }

  _blockText(D, x, colour = x?.colour) {
    if (!x) return html`<span></span>`;
    return html`<button class="bb" style="${x.sel ? "background:rgba(127,127,127,.16)" : ""}" aria-pressed=${x.sel ? "true" : "false"} @click=${x.pick}>
      <i class="sq" style="background:${colour}"></i>${x.text} <span class="muted">${x.p}</span>
      ${x.now ? html`<span class="chip" style="border-color:${D.nowCol};color:${D.nowCol}">nu</span>` : nothing}
    </button>`;
  }

  /** Reload-icoontje: blokken opnieuw plannen (zelfde knop als op Systeem), alleen voor beheer. */
  _resetButton() {
    const c = this._config, id = c.blocks_reset;
    const admin = (c.admin_id && this.hass.user?.id === c.admin_id) || this._st(c.show_admin)?.state === "on";
    if (!id || !this._st(id) || !admin) return nothing;
    const press = () => { this._askReset = false; this._sel = null; this.hass.callService("button", "press", { entity_id: id }); };
    if (this._askReset) {
      return html`<span class="ask">Zeker?<button class="ab go" @click=${press}>Ja</button><button class="ab"
        @click=${() => { this._askReset = false; }}>Nee</button></span>`;
    }
    return html`<button class="rb" title="Herschik blokken" aria-label="Herschik blokken" @click=${() => { this._askReset = true; }}>
      <svg viewBox="0 0 24 24"><path fill="currentColor" d="M17.65 6.35A7.96 7.96 0 0 0 12 4a8 8 0 1 0 7.73 10h-2.08A6 6 0 1 1 12 6c1.66 0 3.14.69 4.22 1.78L13 11h7V4z"/></svg></button>`;
  }

  /** Klein verloop van de inkoopprijs op de tijdlijn van de blokken, zonder getallen: zo zie je welk dal of welke
   *  piek bij een blok hoort. Gekozen blokken staan als band achter de lijn. */
  _spark(D, ax) {
    const span = D.last - D.first, H = 40, x = (t) => (t - D.first) / span * 100;
    const sl = D.days.flatMap((d) => d.slots).filter((p) => p.e > D.first && p.s < D.last);
    if (sl.length < 2) return nothing;
    const lo = Math.min(...sl.map((p) => p.v)), hi = Math.max(...sl.map((p) => p.v));
    const y = (v) => 3 + (H - 6) * (hi - v) / Math.max(hi - lo, 1);
    const pts = sl.map((p) => `${x((p.s + p.e) / 2).toFixed(2)},${y(p.v).toFixed(1)}`).join(" ");
    return html`<div class="spark">
      ${this._selBlocks(D).map((b) => { const l = Math.max(0, x(b.s)); return html`<i style="left:${l}%;width:${Math.min(100, x(b.e)) - l}%;background:${b.kind === "cheap" ? D.col.g2 : D.col.d2}"></i>`; })}
      ${lo < 0 && hi > 0 ? html`<div class="zl" style="top:${y(0) / H * 100}%"></div>` : nothing}
      <svg viewBox="0 0 100 ${H}" preserveAspectRatio="none" aria-hidden="true">${svg`<polyline points=${pts} fill="none" stroke=${BUY} stroke-width="2" stroke-linejoin="round" vector-effect="non-scaling-stroke"></polyline>`}</svg>
      ${this._guides(ax)}
    </div>`;
  }

  _blocksCard(D) {
    const rows = this._blockRows(D);
    if (!rows.length) return nothing;
    const ax = this._axis(D, this._mid), sun = this._sunPeriods(D);
    const drempel = Math.round(num(this._st(this._config.solar)?.attributes?.drempel) ?? 0);
    const pickSun = () => { this._sunSel = !this._sunSel; if (this._sunSel) this._sel = null; };
    const nowDear = rows.length && rows.every((r) => r.dear?.now), nowCheap = rows.length && rows.every((r) => r.cheap?.now);
    return html`
      <section class="box ${this._mid ? "tablet" : ""}">
        <div class="head"><h2>Goedkoopste en duurste blokken</h2>
          <span class="sub">${this._selText(D) || (nowDear ? "Nu in het duurste blok, voor elke duur" : nowCheap ? "Nu in het goedkoopste blok, voor elke duur" : "Tik op een blok, of op de duur voor alles")}${this._resetButton()}</span></div>
        <div class="rows"><div class="brow nowrow"><span></span><div class="rel">${this._nowLine(D)}</div><span></span><span></span><span></span></div>
        <div class="brow"><span class="buy" style="line-height:15px">Inkoop<br>prijs</span>${this._spark(D, ax)}<span></span><span></span><span class="yh">${rows.some((x) => x.y) ? html`Rendement<br>batterij` : ""}</span></div>
        ${rows.map((r) => html`<div class="brow">
          <button class="bb muted" aria-label="Alle blokken van ${r.hours} uur samen" @click=${() => this._pickAll(r.hours)}>${r.hours} uur</button>
          ${this._track(D, r, ax, false)}
          ${this._blockText(D, r.order[0])}
          ${this._blockText(D, r.order[1])}
          <span class="yv">${r.y ? (this._mid ? r.y.p || r.y.ct : html`${r.y.ct}${r.y.p ? html` <span class="muted">· ${r.y.p}</span>` : nothing}`) : nothing}</span>
        </div>`)}
        ${sun ? html`<div class="brow">
          <button class="bb muted" ?disabled=${!sun.length} aria-pressed=${this._sunSel ? "true" : "false"}
            style="${this._sunSel ? "background:rgba(127,127,127,.16)" : ""}" @click=${pickSun}>Zon</button>
          <div class="track" @click=${(e) => { if (e.target === e.currentTarget) { this._sunSel = false; } }}>
            ${this._guides(ax)}
            ${sun.map((p) => html`<button class="tb sunp" aria-label="Zon boven ${drempel} W" aria-pressed=${this._sunSel ? "true" : "false"} @click=${pickSun}
              style="left:${p.l}%;width:${p.w}%;background:${this._sel ? D.col.grey : SUN_BAR};${this._sunSel ? "box-shadow:0 0 0 2px var(--msh-card),0 0 0 4px var(--primary-text-color)" : ""}"></button>`)}
            ${sun.length ? nothing : html`<span class="tnote">geen zon boven ${drempel} W</span>`}
          </div><span></span><span></span><span></span>
        </div>` : nothing}</div>
        <div class="brow axis"><span></span>
          <div class="bax">${ax.ticks.map((t) => html`<span style="left:${t.left}%;transform:translateX(${t.shift})">${t.text}</span>`)}</div>
          <span></span><span></span><span></span></div>
      </section>`;
  }

  _blocksNarrow(D) {
    const rows = this._blockRows(D);
    if (!rows.length) return nothing;
    const hours = this._hours;
    const r = rows.find((x) => x.hours === hours) ?? rows[0];
    const kinds = this._sel?.kinds ?? null;
    const ax = this._axis(D, true), sun = this._sunPeriods(D), f = this._fmt();
    const drempel = Math.round(num(this._st(this._config.solar)?.attributes?.drempel) ?? 0);
    const pickSun = () => {
      this._sunSel = !this._sunSel;
      if (this._sunSel) { this._sel = null; if (sun?.length) this._follow(D, Math.min(...sun.map((p) => p.a)), Math.max(...sun.map((p) => p.b))); }
    };
    const followSel = () => { const m = D.blocks.find((x) => x.hours === this._sel?.hours), b = (this._sel?.kinds ?? []).map((k) => m?.[k]).filter(Boolean); if (b.length) this._follow(D, Math.min(...b.map((x) => x.s)), Math.max(...b.map((x) => x.e))); };
    const pickHours = (h) => {
      // dubbeltik op dezelfde duur: alle blokken samen
      const now = Date.now(), dbl = this._lastTap && this._lastTap.h === h && now - this._lastTap.t < 400;
      this._lastTap = dbl ? null : { h, t: now };
      if (dbl) { this._pickAll(h); followSel(); return; }
      this._hours = h; if (kinds) { this._sel = { hours: h, kinds, all: this._sel.all }; followSel(); }
    };
    const big = (x, colour, name) => x ? html`<button class="bigb" style="${x.sel ? "background:rgba(127,127,127,.16)" : ""}" aria-pressed=${x.sel ? "true" : "false"} @click=${x.pick}>
      <i class="sq" style="background:${colour}"></i>
      <span class="lab">${name}</span><span class="val">${x.text}</span>
      <span class="col end"><span class="muted">${x.p}</span>${x.now ? html`<span class="chip" style="border-color:${D.nowCol};color:${D.nowCol}">nu</span>` : nothing}</span>
    </button>` : nothing;
    return html`
      <section class="box">
        <div class="head"><h2>Blokken</h2><span class="sub">${this._selBlocks(D).length ? `gemiddeld ${this._selBlocks(D).sort((a, z) => a.s - z.s).map((x) => (x.avg === null ? "–" : f1(x.avg))).join(" · ")} ct` : "tik op een blok"}${this._resetButton()}</span></div>
        <div class="segs four" role="group" aria-label="Duur">
          ${rows.map((x) => html`<button class=${x.hours === r.hours ? "seg on" : "seg"} aria-pressed=${x.hours === r.hours ? "true" : "false"}
            @click=${() => pickHours(x.hours)}>${x.hours} u</button>`)}
        </div>
        <div class="rows" style="margin-top:8px">${this._nowLine(D)}
        <div>${this._spark(D, ax)}</div>
        <div style="margin-top:6px">${this._track(D, r, ax, true)}</div>
        ${sun ? html`<div class="track small" style="margin-top:6px" @click=${(e) => { if (e.target === e.currentTarget) this._sunSel = false; }}>
          ${this._guides(ax)}
          ${sun.map((p) => html`<button class="tb sunp" aria-label="Zon boven ${drempel} W" aria-pressed=${this._sunSel ? "true" : "false"} @click=${pickSun}
            style="left:${p.l}%;width:${p.w}%;background:${this._sel ? D.col.grey : SUN_BAR};${this._sunSel ? "box-shadow:0 0 0 2px var(--msh-card),0 0 0 4px var(--primary-text-color)" : ""}"></button>`)}
        </div>` : nothing}</div>
        <div class="bax" style="margin-top:4px">${ax.ticks.map((t) => html`<span style="left:${t.left}%;transform:translateX(${t.shift})">${t.text}</span>`)}</div>
        ${r.list.map((x) => big(x, x.colour, x.name))}
        ${r.y ? html`<div class="bigb" style="cursor:default;background:none"><i class="sq"></i><span class="lab">Rendement</span><span class="val">${r.y.ct}${r.y.p ? html` <span class="muted">· ${r.y.p}</span>` : nothing}</span></div>` : nothing}
        ${sun ? html`<button class="bigb" ?disabled=${!sun.length} style="${this._sunSel ? "background:rgba(127,127,127,.16)" : ""}" aria-pressed=${this._sunSel ? "true" : "false"} @click=${pickSun}>
          <i class="sq" style="background:${SUN_BAR}"></i>
          <span class="lab">Zon</span><span class="val">${sun.length ? sun.map((p) => this._span(p.a, p.b)).join(", ") : "geen"}</span>
        </button>` : nothing}
      </section>`;
  }

  // ---------- cijfers ----------

  _stats(st, day) {
    const a = st?.attributes || {}, f = this._fmt();
    const c = (k) => (num(a[`${k}_${day}`]) === null ? "–" : f1(num(a[`${k}_${day}`]) * 100));
    const hr = (k) => {
      const t = ms(a[`${k}_${day}`]);
      if (t === null) return "–";
      const e = f.hm(t + 3600000);
      return `${f.hm(t)}–${e === "00:00" ? "24:00" : e}`;
    };
    return { min: c("laagste"), avg: c("gemiddelde"), max: c("hoogste"), cheap: hr("goedkoopste_uur"), dear: hr("duurste_uur") };
  }

  _statsCard(D) {
    const table = (day) => {
      const b = this._stats(D.buy, day), s = D.sell ? this._stats(D.sell, day) : null;
      const row = (name, k) => html`<tr><th scope="row">${name}</th><td>${b[k]}</td>${s ? html`<td>${s[k]}</td>` : nothing}</tr>`;
      return html`<table class="t">
        <thead><tr><th scope="col" style="width:44%"></th><th scope="col" class="buy">Inkoop</th>${s ? html`<th scope="col" class="selltxt">Verkoop</th>` : nothing}</tr></thead>
        <tbody>${row("Laagste", "min")}${row("Gemiddeld", "avg")}${row("Hoogste", "max")}${row("Goedkoopste uur", "cheap")}${row("Duurste uur", "dear")}</tbody>
      </table>`;
    };
    const tomorrow = D.buy.attributes?.morgen_bekend;
    return html`
      <section class="box">
        <h2>Vandaag</h2>${table("vandaag")}
        <h2 style="margin-top:22px">Morgen</h2>
        ${tomorrow ? table("morgen") : html`<div class="sub">De prijzen voor morgen komen rond 13:00.</div>`}
        <p class="note">Alle bedragen in ct/kWh</p>
      </section>`;
  }

  _statsLine(D, d) {
    const s = this._stats(D.buy, d.key);
    if (!d.slots.length) return nothing;
    return html`<div class="statline"><span>Laagste <b>${s.min}</b></span><span>Gem. <b>${s.avg}</b></span><span>Hoogste <b>${s.max}</b></span></div>`;
  }

  // ---------- prijsopbouw ----------

  _build(D) {
    const a = D.buy.attributes || {}, s = D.sell?.attributes || {};
    const beurs = num(a.beursprijs);
    if (beurs === null) return null;
    const lev = a.leverancier || "";
        const B = beurs * 100;
    const buyParts = [{ name: "Beursprijs", v: B }, { name: `Btw ${String(num(a.btw) ?? 0).replace(".", ",")}%`, v: B * (num(a.btw) ?? 0) / 100 },
      { name: "Opslag", v: (num(a.opslag) ?? 0) * 100 }, { name: "Energiebelasting", v: (num(a.energiebelasting) ?? 0) * 100 }];
    const groups = [{ name: "Inkoop", col: BUY, text: BUY, parts: buyParts }];
    if (D.sell) {
      const parts = [{ name: "Beursprijs", v: B }];
      if (num(s.btw)) parts.push({ name: `Btw ${String(num(s.btw)).replace(".", ",")}%`, v: B * num(s.btw) / 100 });
      parts.push({ name: "Opslag", v: (num(s.opslag) ?? 0) * 100 });
      groups.push({ name: "Verkoop", col: SELL, text: SELL_TEXT, parts });
    }
    // watervaltrap: elk deel begint waar het vorige eindigde; één schaal voor inkoop en verkoop
    const ends = [0];
    for (const g of groups) {
      let t = 0;
      for (const p of g.parts) { p.a = t; t += p.v; p.b = t; ends.push(p.a, p.b); }
      g.tot = t;
    }
    const lo = Math.min(...ends), hi = Math.max(...ends), rg = hi - lo || 1;
    const X = (v) => (v - lo) / rg * 100;
    for (const g of groups) {
      for (const p of g.parts) { p.l = X(Math.min(p.a, p.b)); p.w = Math.max(0.6, Math.abs(X(p.b) - X(p.a))); }
      g.l = X(Math.min(0, g.tot)); g.w = Math.abs(X(g.tot) - X(0));
    }
    return { groups, zero: X(0), lev, afr: a.afrekening };
  }

  _toggle(name) { this._open = { ...this._open, [name]: !this._open[name] }; }

  _buildCard(D) {
    const P = this._build(D);
    if (!P) return nothing;
    const hatch = (c) => `repeating-linear-gradient(135deg,${c} 0 3px,transparent 3px 6px)`;
    return html`
      <section class="box build">
        <h2>Zo is de prijs van nu opgebouwd</h2>
        ${P.lev ? html`<span class="sub">Leverancier: ${P.lev}${P.afr ? `, afrekening ${P.afr}` : ""}</span>` : nothing}
        ${P.groups.map((g) => {
          const open = !!this._open[g.name];
          return html`<div class="grp">
            <button class="wrow tot" style="color:${g.text}" aria-expanded=${open ? "true" : "false"} @click=${() => this._toggle(g.name)}>
              <span class="chev">${chevron(open)}</span><span>${g.name}</span>
              <div class="wt big"><div class="zero" style="left:${P.zero}%"></div><div class="wb" style="left:${g.l}%;width:${g.w}%;background:${g.col}"></div></div>
              <span class="num">${f1(g.tot)}</span>
            </button>
            ${open ? g.parts.map((p) => html`<div class="wrow part">
              <span></span><span class="muted ell">${p.name}</span>
              <div class="wt"><div class="zero" style="left:${P.zero}%"></div>
                <div class="wb" style="left:${p.l}%;width:${p.w}%;background:${p.v < 0 ? hatch(g.col) : g.col};${p.v < 0 ? `box-shadow:inset 0 0 0 1px ${g.col}` : ""}"></div></div>
              <span class="num muted">${f1(p.v)}</span>
            </div>`) : nothing}
            ${g.name === "Verkoop" && g.tot < 0 ? html`<div class="warn" style="padding-left:26px">Verkopen kost nu geld.</div>` : nothing}
          </div>`;
        })}
        <p class="note">Bedragen in ct/kWh. Klap Inkoop of Verkoop uit voor de opbouw; gearceerd gaat eraf.
          De beursprijs is de day-ahead-prijs van Nord Pool, zonder btw. Vaste kosten (netbeheer, vastrecht)
          en de vermindering energiebelasting zitten er niet in.</p>
      </section>`;
  }

  _buildNarrow(D) {
    const P = this._build(D);
    if (!P) return nothing;
    const open = !!this._open.mobiel;
    return html`
      <section class="box tight">
        <button class="fold" aria-expanded=${open ? "true" : "false"} @click=${() => this._toggle("mobiel")}>
          <span>Zo is de prijs opgebouwd</span>${chevron(open)}</button>
        ${open ? html`<div class="foldbody">
          ${P.groups.map((g) => html`
            <div class="row between" style="color:${g.text};font-weight:500;padding-top:6px"><span>${g.name}</span><span class="num">${f1(g.tot)} ct</span></div>
            ${g.parts.map((p) => html`<div class="row between muted small" style="padding-left:12px"><span>${p.name}</span><span class="num">${f1(p.v)}</span></div>`)}
            ${g.name === "Verkoop" && g.tot < 0 ? html`<div class="warn">Verkopen kost nu geld.</div>` : nothing}`)}
          ${P.lev ? html`<div class="note">Leverancier: ${P.lev}${P.afr ? `, afrekening ${P.afr}` : ""}</div>` : nothing}
        </div>` : nothing}
      </section>`;
  }

  _link() {
    const url = this._config.link;
    return url ? html`<div class="link"><a href=${url} target="_blank" rel="noreferrer">Alle stroomtarieven op mijnslimhuis.nl ↗</a></div>` : nothing;
  }

  static styles = [negStyles, css`
    .nband { position: absolute; top: 0; bottom: -4px; background: color-mix(in srgb, var(--c) 13%, transparent);
      border: solid var(--c); border-width: 0 1.5px; }
    .rb { display: inline-grid; place-items: center; width: 26px; height: 26px; margin-left: 10px; padding: 0; vertical-align: middle;
      border: 0; border-radius: 6px; cursor: pointer; background: transparent; color: var(--secondary-text-color); }
    .rb:hover { background: var(--secondary-background-color, rgba(127,127,127,.15)); color: var(--primary-text-color); }
    .rb svg { width: 18px; height: 18px; }
    .ask { display: inline-flex; align-items: center; gap: 6px; margin-left: 10px; color: var(--primary-text-color); }
    .ab { font: inherit; font-size: 12px; font-weight: 500; padding: 3px 10px; border: 0; border-radius: 6px; cursor: pointer;
      background: var(--secondary-background-color, rgba(127,127,127,.15)); color: var(--primary-text-color); }
    .segs button[disabled] { opacity: .55; cursor: default; }
    .segs button { touch-action: manipulation; }   /* dubbeltik kiest beide, niet inzoomen */
    .ab.go { background: var(--primary-color, #03a9f4); color: #fff; }
    .rb:focus-visible { outline: 2px solid var(--primary-text-color); outline-offset: 2px; }
    :host { display: block; --msh-card: var(--ha-card-background, var(--card-background-color, #1c1c1c));
      --msh-line: var(--divider-color, rgba(127, 127, 127, .2)); color: var(--primary-text-color);
      font-family: var(--paper-font-body1_-_font-family, Roboto, system-ui, sans-serif); }
    * { box-sizing: border-box; min-width: 0; }
    .page { max-width: 1240px; margin: 0 auto; padding: 16px; display: flex; flex-direction: column; gap: 16px; }
    .page.narrow { padding: 12px 8px; gap: 12px; }
    .box { background: var(--msh-card); border-radius: var(--ha-card-border-radius, 12px);
      border: var(--ha-card-border-width, 1px) solid var(--ha-card-border-color, var(--msh-line));
      padding: 18px 20px; box-shadow: var(--ha-card-box-shadow, none); }
    .narrow .box { padding: 16px; }
    .box.tight { padding: 4px 16px; }
    h2 { margin: 0 0 10px; font-size: 16px; font-weight: 500; }
    .head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: 8px 16px; margin-bottom: 14px; }
    .head h2 { margin: 0; }
    .row { display: flex; align-items: baseline; gap: 6px 10px; }
    .row.wrap { flex-wrap: wrap; align-items: center; }
    .row.between { justify-content: space-between; align-items: center; }
    .lab { font-size: 13px; color: var(--secondary-text-color); }
    .sub { font-size: 13px; color: var(--secondary-text-color); }
    .sub.divided { margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--msh-line); }
    .sub.empty { padding: 24px 0; }
    .muted { color: var(--secondary-text-color); }
    .small { font-size: 13px; }
    .note { margin: 10px 0 0; font-size: 12px; line-height: 1.5; color: var(--secondary-text-color); }
    .num { font-variant-numeric: tabular-nums; text-align: right; }
    .warn { font-size: 13px; color: #e08a76; margin-top: 4px; }
    .hero { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 20px 32px; padding: 20px 24px; }
    .stat { display: flex; flex-direction: column; gap: 4px; }
    .big { font-size: 44px; line-height: 1.05; font-weight: 500; font-variant-numeric: tabular-nums; }
    .mid { font-size: 30px; line-height: 1.05; font-weight: 500; font-variant-numeric: tabular-nums; }
    .unit { font-size: 15px; color: var(--secondary-text-color); }
    .buy { color: #488fc2; }
    .sell, .selltxt { color: #b48ee6; }
    .pair { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 6px; }
    .sell { font-size: 15px; font-variant-numeric: tabular-nums; }
    .pill { font-size: 12px; padding: 2px 8px; border-radius: 10px; color: #f0f0f0; }
    .legend { display: flex; flex-wrap: wrap; align-items: center; gap: 14px; font-size: 12px; color: var(--secondary-text-color); }
    .legend .row { align-items: center; }
    .sw { display: flex; gap: 2px; } .sw i { width: 10px; height: 10px; display: block; }
    .ctu { margin-left: 6px; }
    i.line { width: 19px; height: 5px; background: #9a6fd0; display: block; }   /* zelfde maat als met de oude witte rand */
    i.line.buyl { background: #488fc2; }
    .cols { display: flex; flex-wrap: wrap; gap: 16px; align-items: flex-start; }
    .main { flex: 999 1 620px; display: flex; flex-direction: column; gap: 16px; }
    .side { flex: 1 1 320px; display: flex; flex-direction: column; gap: 16px; }
    .sunlab { font-size: 11px; color: var(--secondary-text-color); margin-bottom: 2px; }
    .sun { position: relative; height: 24px; margin-bottom: 6px; border-bottom: 1px solid var(--msh-line); }
    .sun svg, .plot svg { position: absolute; inset: 0; width: 100%; height: 100%; }
    .plot svg { overflow: visible; }
    .plot { position: relative; }
    .gl { position: absolute; left: 0; right: 0; border-top: 1px solid var(--msh-line); }
    .gl span { position: absolute; top: -8px; text-align: right; font-size: 11px; color: var(--secondary-text-color); }
    .now { position: absolute; bottom: 0; border-left: 1.5px solid; pointer-events: none; }
    .now span { position: absolute; top: 0; left: 4px; font-size: 11px; font-weight: 500; }
    .hit { position: absolute; inset: 0; touch-action: pan-y; }
    .tip { position: absolute; top: 4px; background: var(--card-background-color, #2a2a2a); border: 1px solid var(--msh-line);
      border-radius: 8px; padding: 8px 10px; font-size: 13px; line-height: 1.5; white-space: nowrap; pointer-events: none;
      box-shadow: 0 4px 14px rgba(0, 0, 0, .35); z-index: 2; }
    .tr { display: flex; justify-content: space-between; gap: 16px; color: #488fc2; font-variant-numeric: tabular-nums; }
    .tr.sv { color: #b48ee6; }
    .stip { top: 28px; z-index: 3; }
    .xax, .bax { position: relative; height: 18px; margin-top: 6px; }
    .xax span, .bax span { position: absolute; font-size: 11px; color: var(--secondary-text-color); white-space: nowrap; }
    .xax span { transform: translateX(-50%); }
    .brow { display: grid; grid-template-columns: 52px minmax(0, 1fr) 172px 172px 112px; gap: 4px 12px; align-items: center;
      padding: 5px 0; border-top: 1px solid var(--msh-line); font-size: 13px; }
    .brow.bhead { border-top: 0; font-size: 12px; padding: 0 0 6px; }
    .brow.axis { border-top: 0; padding: 0; }
    .track { position: relative; height: 20px; background: rgba(127, 127, 127, .1); border-radius: 3px; }
    .track.small { height: 16px; }
    .spark { position: relative; height: 40px; }
    .spark svg { position: absolute; inset: 0; width: 100%; height: 100%; }
    .spark i { position: absolute; top: 0; bottom: 0; opacity: .25; border-radius: 2px; }
    .spark .zl { position: absolute; left: 0; right: 0; border-top: 1px dashed rgba(127, 127, 127, .6); }
    .spark .mid { position: absolute; top: 0; bottom: 0; border-left: 1px solid rgba(127, 127, 127, .35); pointer-events: none; }
    .track .mid { position: absolute; top: 0; bottom: 0; border-left: 1px solid rgba(127, 127, 127, .35);  pointer-events: none; }
    .tb { position: absolute; top: 3px; bottom: 3px; min-width: 6px; border: 0; padding: 0; border-radius: 2px; cursor: pointer; }
    .tb::before { content: ""; position: absolute; inset: -8px -6px; }   /* groter tikvlak */
    .rows { position: relative; padding-top: 18px; }   /* ruimte voor het woord Nu */
    .rows .nowrow { position: absolute; inset: 0; border: 0; padding: 0; align-items: stretch; pointer-events: none; z-index: 3; }
    .rel { position: relative; }
    .nl { position: absolute; top: 0; bottom: 0; border-left: 1.5px solid; pointer-events: none; z-index: 3; }
    .nl span { position: absolute; top: 0; font-size: 11px; font-weight: 500; line-height: 14px; }
    .sunp { position: absolute; top: 3px; bottom: 3px; background: #e3b341; border-radius: 2px; }
    .tnote { font-size: 11px; color: var(--secondary-text-color); line-height: 20px; padding-left: 8px; }
    .bb { font: inherit; font-size: 13px; color: inherit; background: transparent; border: 0; border-radius: 6px; padding: 6px 8px;
      margin: -2px -8px; text-align: left; cursor: pointer; font-variant-numeric: tabular-nums; min-height: 34px; }
    .yh { align-self: end; text-align: right; line-height: 15px; white-space: nowrap; color: var(--secondary-text-color); font-size: 12px; padding-bottom: 2px; }
    .yv { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
    /* pc: regels dicht op elkaar; het tikvlak loopt tot halverwege de volgende regel */
    .rows .brow { padding: 1px 0; }
    .rows .brow.nowrow { padding: 0; }
    .rows .brow .bb { padding: 0 8px; min-height: 24px; white-space: nowrap; }   /* "verwacht" mag in de lege kolom ernaast */
    .rows .brow .track { height: 16px; }
    .rows .brow .tb { top: 2px; bottom: 2px; }
    .rows .brow .tb::before { inset: -5px -6px; }
    .rows .brow .tnote { line-height: 16px; }
    .rows .brow .spark { height: 32px; }
    @media (pointer: coarse) { .rows .brow .bb { min-height: 34px; } .rows .brow .tb::before { inset: -9px -6px; } }   /* tablet: met de vinger */
    .bb:hover, .bigb:hover { background: rgba(127, 127, 127, .1); }
    button:focus-visible { outline: 2px solid #488fc2; outline-offset: 2px; }
    i.sq { display: inline-block; width: 8px; height: 8px; border-radius: 2px; margin-right: 6px; flex: none; }
    .chip { margin-left: 6px; font-size: 11px; padding: 1px 6px; border-radius: 8px; border: 1px solid; }
    .segs { display: grid; gap: 4px; background: rgba(127, 127, 127, .12); border-radius: 8px; padding: 3px; }
    .segs.two { grid-template-columns: repeat(2, minmax(0, 1fr)); margin-bottom: 12px; }
    .segs.four { grid-template-columns: repeat(4, minmax(0, 1fr)); }
    .seg { font: inherit; font-size: 14px; color: var(--secondary-text-color); background: transparent; border: 0; border-radius: 6px;
      min-height: 40px; cursor: pointer; }
    .seg.on { color: var(--primary-text-color); background: var(--msh-card); box-shadow: 0 1px 2px rgba(0, 0, 0, .2); }
    .bigb { display: flex; width: 100%; align-items: center; gap: 10px; font: inherit; color: inherit; text-align: left;
      background: transparent; border: 0; border-radius: 8px; padding: 6px 10px; margin-top: 2px; min-height: 40px; cursor: pointer; }
    .bigb .lab { flex: none; width: 86px; color: var(--secondary-text-color); font-size: 14px; }
    .bigb .val { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .bigb .col.end { flex: none; display: flex; align-items: center; gap: 8px; white-space: nowrap; }
    .bigb .val { font-size: 15px; font-variant-numeric: tabular-nums; }
    .bigb i.sq { width: 10px; height: 10px; margin: 0; }
    .t { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 14px; }
    .t th, .t td { padding: 7px 0; border-bottom: 1px solid var(--msh-line); font-weight: 400; }
    .t thead th { font-size: 12px; padding-top: 0; text-align: right; }
    .t tbody tr:last-child th, .t tbody tr:last-child td { border-bottom: 0; }
    .t td { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; padding-left: 12px; }
    .t th[scope="row"] { text-align: left; color: var(--secondary-text-color); }
    .statline { display: flex; justify-content: space-between; font-size: 13px; margin-top: 10px; padding-top: 10px;
      border-top: 1px solid var(--msh-line); color: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
    .statline b { font-weight: 400; color: var(--primary-text-color); }
    .build { display: flex; flex-direction: column; gap: 10px; }
    .build h2 { margin: 0; }
    .grp { display: flex; flex-direction: column; gap: 2px; border-top: 1px solid var(--msh-line); padding-top: 6px; }
    .wrow { display: grid; grid-template-columns: 16px 108px minmax(0, 1fr) 44px; gap: 10px; align-items: center; font-size: 13px; padding: 3px 0; }
    .wrow.tot { font: inherit; font-size: 14px; font-weight: 500; background: transparent; border: 0; padding: 6px 0; min-height: 36px;
      cursor: pointer; text-align: left; width: 100%; }
    .chev { color: var(--secondary-text-color); display: flex; }
    .wt { position: relative; height: 10px; }
    .wt.big { height: 14px; }
    .zero { position: absolute; top: -5px; bottom: -5px; border-left: 1px solid rgba(127, 127, 127, .6); }
    .wb { position: absolute; top: 0; bottom: 0; border-radius: 2px; }
    .ell { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .fold { display: flex; width: 100%; align-items: center; justify-content: space-between; font: inherit; font-size: 15px;
      color: var(--primary-text-color); background: transparent; border: 0; padding: 12px 0; min-height: 48px; cursor: pointer; }
    .foldbody { display: flex; flex-direction: column; gap: 6px; padding-bottom: 14px; }
    .link { display: flex; justify-content: flex-end; font-size: 14px; }
    .narrow .link { justify-content: center; }
    a { color: var(--primary-color, #488fc2); }
    .tablet .brow { grid-template-columns: 48px minmax(0, 1fr) 164px 164px 68px; column-gap: 8px; }
    @media (prefers-reduced-motion: reduce) { * { transition: none !important; } }
  `];
}

if (!customElements.get("msh-stroomprijzen-card")) {
  customElements.define("msh-stroomprijzen-card", MshStroomprijzenCard);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: "msh-stroomprijzen-card", name: "Mijn Slim Huis: Stroomprijzen",
    description: "Stroomprijzen van vandaag en morgen, blokken en prijsopbouw" });
}
