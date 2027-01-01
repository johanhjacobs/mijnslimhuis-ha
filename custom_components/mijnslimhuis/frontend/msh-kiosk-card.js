// Mijn Slim Huis: het scherm aan de muur. Vult precies het scherm (nooit scrollen), van een afstand te lezen.
// Prijsvlak naar het idee van de Franse Tempo-dagen (één kleur voor nu, met wat er daarna komt), Nu, de slimme
// regels met tijden en het prijsverloop. Welke vlakken er staan en hoe groot de cijfers zijn, kiest de beheerder op
// de beheerpagina Kiosk. Cijfers groeien met de schuif tot ze het vlak vullen. Moet werken in Safari van iPadOS 16.
import { LitElement, html, nothing, css } from "./lit.js";
import { BUY, SELL, SELL_TEXT, SUN, BATT_CHARGE, BATT_DISCHARGE, num, ms, fx, watt, LABEL, level, negColours,
  timeFmt, hoofd, baseStyles, followConfig } from "./msh-common.js";
import { MAX_W } from "./msh-start-card.js";
import "./msh-stroomprijzen-card.js";
import { weerIcoon } from "./msh-weer.js";
import { verbruikersVlak } from "./msh-verbruikers.js";
import { Top } from "./msh-top.js";
import { Rustig } from "./msh-rustig.js";

const HOUR = 3600000, MARK = 26;
const DETAIL_FOR = 60000;         // zo lang niet aangeraakt: detailscherm dicht
const OFF = ["unknown", "unavailable", ""];
const SUN_TEXT_LIGHT = "#b8860b", HOUSE = "#f57c00";
const VIEWS = ["getallen", "wijzers", "energiestroom"];
const RULE_ICONS = { boiler: "mdi:water-boiler", auto: "mdi:car-electric", vaatwasser: "mdi:dishwasher", warmte: "mdi:heat-wave",
  zon: "mdi:solar-power-variant", batterij: "mdi:home-battery", seintje: "mdi:cellphone-message", apparaat: "mdi:power-plug" };
// vijf duidelijk verschillende kleuren voor de vijf prijsniveaus, in licht en donker gelijk (Johan 25-12): [vlak, tekst].
// Gewoon (buiten de groene en rode blokken) is geen niveau en blijft grijs.
const LEVELS = { g2: ["#15803d", "#fff"], g1: ["#84cc16", "#212121"], n: ["#facc15", "#212121"], d1: ["#f97316", "#212121"], d2: ["#dc2626", "#fff"] };
const LEVELS_CB = { g2: ["#0072b2", "#fff"], g1: ["#56b4e9", "#212121"], n: ["#f0e442", "#212121"], d1: ["#e69f00", "#212121"], d2: ["#c04a00", "#fff"] };
const MAX_REGELS = 6;             // meer slimme regels naast elkaar op het scherm zijn van een afstand niet te lezen
const NOT_READY = ["remote_uit", "remote_opnieuw", "deur_open", "niet_klaargezet"];

/** Aaneengesloten stukken met dezelfde `k` samenvoegen: [{s, e, k}]. */
const merge = (list) => {
  const out = [];
  for (const x of [...list].sort((a, b) => a.s - b.s)) {
    const p = out[out.length - 1];
    if (p && p.k === x.k && p.maybe === x.maybe && x.s <= p.e) p.e = Math.max(p.e, x.e); else out.push({ ...x });
  }
  return out;
};

class MshKioskCard extends LitElement {
  static properties = {
    hass: { attribute: false }, options: { attribute: false },   // options: alleen in het voorbeeld op de beheerpagina
    _config: { state: true }, _wide: { state: true },
    _detail: { state: true },   // {what, title}: scherm na een tik, zie _open
    _ask: { state: true }, _busyWith: { state: true }, _said: { state: true },   // ingrijpen: wacht op bevestiging, bezig, uitkomst
  };

  constructor() { super(); this._was = new Map(); this._rustig = new Rustig(this); this._groot = new Top(); }
  setConfig(config) { this._config = config || {}; }
  getCardSize() { return 12; }

  connectedCallback() {
    super.connectedCallback();
    this._again = () => this.requestUpdate();
    const tick = () => { this._again(); this._clock = setTimeout(tick, 60000 - Date.now() % 60000 + 20); };   // op de hele minuut
    this._clock = setTimeout(tick, 60000 - Date.now() % 60000 + 20);
    window.addEventListener("msh-kiosk-options", this._again);
    window.addEventListener("msh-kiosk-home", this._close);
  }
  disconnectedCallback() {
    super.disconnectedCallback();
    this._rustig.stop();
    clearInterval(this._clock);
    window.removeEventListener("msh-kiosk-options", this._again);
    window.removeEventListener("msh-kiosk-home", this._close); clearTimeout(this._detailTimer);
  }
  updated() {
    if (!this.options) window.mshKioskCourse = () => this.renderRoot.querySelector(".course")?.getBoundingClientRect();   // plek voor een bericht
    if (!this.options) followConfig(this, "slimhuis-kiosk");
    this._watch();
    this._wide = this.renderRoot.querySelector(".bars")?.clientWidth || this._wide;   // voor de rondjes boven de balken
  }

  get _o() { return this.options || window.mshKioskOptions || this._config.options; }
  _st(id) { return id ? this.hass?.states[id] : undefined; }
  _num(id) { const s = this._st(id); return s ? num(s.state) : null; }
  willUpdate() { this._rustig.voed(this.hass, this._o?.calm || 0); }
  get _levels() { return this._st(this._config.colourblind)?.state === "on" ? LEVELS_CB : LEVELS; }
  get _dark() {
    const t = this._o.theme;
    return t === "donker" || (t === "auto" && (this._st("sun.sun")?.state === "below_horizon" || !!this.hass.themes?.darkMode));
  }

  /** "16:00", "morgen 04:00" of "zo 04:00"; een blok tot middernacht eindigt om 24:00. */
  _when(t, end = false) {
    const f = timeFmt(this.hass), now = Date.now(), day = f.day(end ? t - 1 : t);
    const hm = end && f.hm(t) === "00:00" ? "24:00" : f.hm(t);
    return day === f.day(now) ? hm : `${day === f.day(now + 24 * HOUR) ? "morgen" : f.wd(end ? t - 1 : t)} ${hm}`;
  }
  /** Begintijd van een stap: "23:45", "00:15 (morgen)" of "21:00 (morgen, verwacht)". */
  _from({ s, maybe }) {
    const f = timeFmt(this.hass), now = Date.now(), day = f.day(s);
    const extra = [day === f.day(now) ? "" : day === f.day(now + 24 * HOUR) ? "morgen" : f.wd(s), maybe ? "verwacht" : ""].filter(Boolean).join(", ");
    return `${f.hm(s)}${extra ? ` (${extra})` : ""}`;
  }
  /** "over 20 min" of "over 2 u 10". Telt vanaf de minuut die de klok toont, zodat klok en aftelling samen de begintijd geven. */
  _in(t) {
    const m = Math.max(1, Math.floor(t / 60000) - Math.floor(Date.now() / 60000));
    return m < 60 ? `over ${m} min` : `over ${Math.floor(m / 60)} u${m % 60 ? ` ${String(m % 60).padStart(2, "0")}` : ""}`;
  }

  // ---------- prijs ----------

  /** Alle bekende prijzen in ct: [{s, e, v}]. */
  _slots(id) {
    const a = this._st(id)?.attributes || {};
    return [...(a.vandaag || []), ...(a.morgen || [])].map((p) => ({ s: ms(p.start), e: ms(p.eind), v: num(p.prijs) }))
      .filter((p) => p.s !== null && p.e !== null && p.v !== null).map((p) => ({ ...p, v: p.v * 100 }));
  }

  /** De tijd in kleuren: prijsniveaus, of alleen de groene (cheap) en rode (dear) blokken: [{s, e, k, maybe}]. */
  _parts(buy) {
    if (this._o.price_by === "prijs") {
      const avg = buy.reduce((a, p) => a + p.v, 0) / buy.length;
      return merge(buy.map((p) => ({ s: p.s, e: p.e, k: level(p.v, avg) })));
    }
    const ids = this._config.blocks?.[String(this._o.hours)] || {};
    return merge(["cheap", "dear"].flatMap((k) => (this._st(ids[k])?.attributes.blokken || [])
      .map((b) => ({ s: ms(b.begin), e: ms(b.eind), k, maybe: !!b.verwacht }))));
  }

  /** Wat het prijsvlak laat zien: {word, bg, fg, until, next: [{word, bg, fg, s, e, maybe}]}. */
  _moment() {
    const c = this._config, o = this._o, now = Date.now(), dark = this._dark, cb = this._st(c.colourblind)?.state === "on";
    const L = this._levels, neg = negColours(dark, cb), buy = this._slots(c.buy);
    if (!buy.length) return null;
    const look = (k) => {
      if (k === "plain") return { word: "Gewoon", bg: dark ? "#3d4452" : "#c5ccd6", fg: dark ? "#e6e8ea" : "#212121" };
      const [bg, fg] = L[{ cheap: "g2", dear: "d2" }[k] || k];
      return { word: { cheap: "Goedkoop", dear: "Duur" }[k] || LABEL[k], bg, fg };
    };
    const parts = this._parts(buy);
    const cur = parts.find((p) => p.s <= now && now < p.e && !p.maybe);
    // stappen vooruit: na een blok is het weer gewoon, tot het volgende blok
    const steps = parts.flatMap((p, i) => (parts[i + 1]?.s <= p.e ? [p] : [p, { s: p.e, e: parts[i + 1]?.s ?? null, k: "plain", maybe: p.maybe }]));
    const next = (o.price_by === "prijs" ? parts : steps).filter((p) => p.s > now).slice(0, 2).map((p) => ({ ...look(p.k), ...p }));
    const m = { ...look(cur?.k || (o.price_by === "prijs" ? "n" : "plain")), until: cur?.e ?? null, next };
    // onder nul gaat voor: dat is belangrijker dan het blok
    const at = (id) => this._slots(id).find((p) => p.s <= now && now < p.e);
    const under = (p) => p && Math.round(p.v * 10) < 0;
    if (under(at(c.buy))) Object.assign(m, { word: "Stroom levert geld op", bg: neg.buy, fg: neg.buyText, until: null });
    else if (under(at(c.sell))) Object.assign(m, { word: "Verkopen kost geld", bg: neg.sell, fg: neg.sellText, until: null });
    return m;
  }

  _price(m) {
    if (!m) return nothing;
    const c = this._config, buy = this._num(c.buy), sell = this._num(c.sell);
    const long = Math.max(...m.word.split(" ").map((w) => w.length), 6), lines = m.word.includes(" ") ? 2 : 1;
    const big = this._o.size >= 180, next = m.next;   // grote cijfers: alleen wat er echt toe doet
    return html`<section class="t price ${big ? "big" : ""}" style="background:${m.bg};color:${m.fg}" @click=${() => this._open("prijzen")}><div class="in">
      <b class="word" style="--c:${long};--l:${lines}">${m.word}</b>
      <span class="m">${m.until && !(big && next.length) ? html`<span class="tot">Tot ${this._when(m.until, true)}</span>` : nothing}${this._o.ct && buy !== null
        ? html`<span class="ct">${fx(buy * 100)} ct${sell !== null ? html`<span class="s"> · verkoop ${fx(sell * 100)}</span>` : nothing}</span>` : nothing}</span>
      <span class="rek"></span>
      ${next.length ? html`<div class="next" style="--w:${Math.max(...next.map((n) => n.word.length))}">${next.map((n) => html`<span class="s ${n.maybe ? "maybe" : ""}" style="background:${n.bg};color:${n.fg}">
        <b>${n.word}</b>vanaf ${this._from(n)}</span>`)}</div>` : nothing}
    </div></section>`;
  }

  // ---------- nu ----------

  _now(hass) {
    const c = this._config, o = this._o;
    if (o.view !== "getallen") {
      this._startCfg = this._startCfg?.src === c ? this._startCfg : { ...c, only_now: true, src: c };
      return html`<section class="t now ${o.view}" @msh-kiosk-detail=${(e) => this._open(e.detail.key)}><msh-start-card fit .hass=${hass} ._config=${this._startCfg} ._mode=${VIEWS.indexOf(o.view)} .calm=${o.calm || 0}></msh-start-card></section>`;
    }
    const cells = [], add = (key, label, w, text, bar, mid = false) => cells.push({ key, label, v: watt(w), col: text, unit: "Watt", bar: this._bar(w, bar, mid) });
    const [house, net, sun, bat, soc] = [c.house, c.net, c.solar, c.battery, c.soc].map((id) => this._rustig.num(id));
    if (house !== null) add("house", "Huis", house, HOUSE, HOUSE);
    if (net !== null) add("net", net >= 0 ? "Inkoop" : "Verkoop", net, Math.round(net) === 0 ? "" : net >= 0 ? BUY : this._dark ? SELL_TEXT : SELL, net >= 0 ? BUY : SELL, true);
    if (sun !== null) add("sun", "Zon", sun, this._dark ? SUN : SUN_TEXT_LIGHT, SUN);
    if (bat !== null) {      // laden naar rechts, net als op Start
      const col = bat < 0 ? BATT_CHARGE : BATT_DISCHARGE;
      add("bat", `${Math.abs(bat) < 10 ? "Batterij" : bat < 0 ? "Laadt" : "Ontlaadt"}${soc !== null ? ` · ${Math.round(soc)}%` : ""}`, -bat, Math.abs(bat) < 1 ? "" : col, col, true);
    } else if (soc !== null) cells.push({ key: "soc", label: "Batterij", v: String(Math.round(soc)), col: BATT_DISCHARGE, unit: "%", bar: this._bar(soc / 100 * MAX_W, BATT_DISCHARGE) });
    return this._cells("now", cells);
  }

  /** Balkje zoals op Start: de hele breedte is 5000 W; met `mid` vanuit het midden, 2500 W per kant. */
  _bar(v, colour, mid = false) {
    const p = Math.min(mid ? 50 : 100, Math.abs(v) / MAX_W * 100);
    return html`<div class="bar"><i style="left:${!mid ? 0 : v < 0 ? 50 - p : 50}%;width:${p}%;background:${colour}"></i>${mid ? html`<b></b>` : nothing}</div>`;
  }

  /** Vakjes met een getal. Alle getallen in één vlak even groot: het langste bepaalt hoe groot dat kan. */
  _cells(cls, cells) {
    if (!cells.length) return nothing;
    const long = Math.max(3, ...cells.map((x) => String(x.v).length)), unit = Math.max(...cells.map((x) => x.unit.length));
    return html`<section class="t cells ${cls} n${cells.length}">${cells.map((x) => html`<div class="cell" @click=${() => x.key && this._open(x.key)}><div class="in">
      <span class="s">${x.label}</span>
      <span class="val" style="--c:${long};--u:${unit * 0.6 + 0.4};${x.col ? `color:${x.col}` : ""}">${x.v}<small>${x.unit}</small></span>${x.bar || nothing}</div></div>`)}</section>`;
  }

  _solar() {
    const c = this._config, kwh = (id) => { const v = this._rustig.num(id); return v === null ? null : fx(v, 1); };
    const col = this._dark ? SUN : SUN_TEXT_LIGHT;
    return this._cells("solar", [["Zon vandaag", c.solar_today, "vandaag"], ["Nog verwacht", c.forecast_today_remaining, "vandaag"], ["Zon morgen", c.forecast_tomorrow, "morgen"]]
      .map(([label, id, key]) => ({ key, label, v: kwh(id), unit: "kWh", col })).filter((x) => x.v !== null));
  }

  _sensors() {
    return this._cells("own", this._o.sensors.map((id) => this._st(id)).filter(Boolean).map((st) => {
      const v = num(st.state), whole = v !== null && String(st.state).trim() === String(Number(st.state)) || /^-?\d+(\.\d+)?$/.test(st.state);
      return { label: st.attributes.friendly_name || st.entity_id, unit: whole ? st.attributes.unit_of_measurement || "" : "",
        v: OFF.includes(st.state) ? "–" : whole ? fx(this._rustig.num(st.entity_id), Number.isInteger(v) || Math.abs(v) >= 100 ? 0 : 1) : this.hass.formatEntityState?.(st) ?? st.state };
    }));
  }

  // ---------- slimme regels ----------

  /** Is het apparaat nu aan het werk door een slimme regel? null = weten we niet. */
  _busy(st) {
    if (!st || OFF.includes(st.state)) return null;
    return st.attributes.soort === "vaatwasser" ? st.attributes.reden === "bezig" : ["aan", "hoger", "laden"].includes(st.state);
  }

  /** Per apparaat: wat het nu doet en wanneer dat verandert. */
  _rules() {
    const c = this._config;
    if (this._st(c.rules_on)?.state === "off") return [];
    const L = this._levels;
    return (c.apparaten || []).map((a) => {
      const st = this._st(a.status), d = st?.attributes || {}, stand = st?.state;
      if (!st || stand === "staat_uit") return null;                       // niet slim: niets te melden
      const x = { ...a, icon: RULE_ICONS[a.soort] || RULE_ICONS.apparaat, watching: this._st(a.meekijken)?.state === "on",
        col: "", when: "", in: "", start: null };
      if (OFF.includes(stand)) return { ...x, what: "Niet bekend" };
      const t = ms(d.tot), later = t !== null && t > Date.now(), at = later ? this._when(t) : "";
      const maybe = /waarschijnlijk/.test(d.tekst || "") ? "waarschijnlijk " : "";
      const set = (what, when = "", colour = "", starts = false) => Object.assign(x, { what, when: hoofd(when), col: colour,
        in: starts && later ? this._in(t) : "", start: starts && later ? t : null });
      const good = L.g2[0], bad = L.d2[0];
      x.t = later ? t : null;
      if (a.soort === "vaatwasser") {
        if (d.reden === "bezig") set("Bezig", "", good);
        else if (stand === "aan") set("Start nu", "", good);
        else if (NOT_READY.includes(d.reden)) set("Niet klaargezet");
        else if (d.reden === "doe_deur_dicht") set("Klaargezet", "doe de deur dicht");
        else if (d.reden === "remote_moet_aan") set("Klaargezet", "zet Start op afstand aan");
        else if (d.reden === "wacht") set("Klaargezet", later ? `start ${maybe}${at}` : "wacht op goedkope stroom", "", true);
        else if (d.reden === "overgeslagen") set("Deze keer niet", "start niet vanzelf");
        else if (d.reden === "onbekend") set("Niet bereikbaar");
        else set("Wacht op prijzen");
      } else if (a.soort === "warmte") {
        // een verschil met de thermostaat (koppelen.py, is_afwijking) in plaats van een temperatuur: +0,5 °C, en bij nul niets
        const g = num(d.doel), diff = g !== null && Math.abs(g) <= 10;
        const deg = g === null || (diff && !g) ? "" : ` ${diff && g > 0 ? "+" : ""}${String(g).replace(".", ",").replace("-", "−")} °C`;
        const up = (d.verloop || []).find((v) => ms(v[0]) === t)?.[2];
        if (stand === "hoger" && /warme water gaat/.test(d.tekst || "")) set("Wacht even", "warm water gaat voor");
        else if (stand === "hoger") set(`Extra warm${deg}`, later ? `tot ${this._when(t, true)}` : "", good);
        else if (stand === "lager") set(`Zuinig${deg}`, later ? `tot ${this._when(t, true)}` : "", bad);
        else set(`Gewoon${deg}`, later && up ? `${up === "hoger" ? "extra warm" : "zuinig"} ${at}` : "", "", up === "hoger");
      } else if (a.soort === "seintje") set(stand === "aan" ? "Goed moment" : "Wacht", later ? (stand === "aan" ? `tot ${this._when(t, true)}` : at) : "", stand === "aan" ? good : "");
      else if (stand === "beperkt") set("Verkoopt niet", later ? `tot ${this._when(t, true)}` : "");
      else if (stand === "laden") set("Laadt", later ? `tot ${this._when(t, true)}` : "", good);
      else if (stand === "aan") set("Aan", later ? (d.reden === "gewoon" ? `uit ${at}` : `tot ${this._when(t, true)}`) : "", d.reden === "gewoon" ? "" : good);
      else if (stand === "uit") set(d.reden === "rood" ? "Uit" : "Wacht", later ? `aan ${maybe}${at}` : "", d.reden === "rood" ? bad : "", true);
      else set("Gewoon");
      x.now = x.col === good && !!good;
      return x;
    }).filter(Boolean).sort((a, b) => this._rank(a) - this._rank(b) || (a.now ? 0 : (a.t ?? 0) - (b.t ?? 0)));   // gelijk: vaste volgorde
  }
  /** Volgorde (Johan 28-12): wat nu bezig is, dan op tijd van de volgende verandering, dan wat op een tik wacht, dan de rest. */
  _rank(x) { return x.now ? 0 : x.t ? 1 : this._klaarKeuze(x) ? 2 : 3; }

  /** Elke begintijd een nummer, op volgorde van tijd; wat tegelijk begint, krijgt hetzelfde. Staat ook boven de prijsbalken. */
  _number(rules, on) {
    const last = Math.max(0, ...this._slots(this._config.buy).map((p) => p.e)), minute = (r) => Math.floor(r.start / 60000);
    const list = on ? rules.filter((r) => r.start !== null && r.start < last) : [];
    const times = [...new Set(list.map(minute))].sort((a, b) => a - b);
    for (const r of list) r.nr = times.indexOf(minute(r)) + 1;
    return rules;
  }

  _rulesTile(all, full = false) {
    if (!all.length) return nothing;
    const list = full || all.length <= MAX_REGELS ? all : all.slice(0, MAX_REGELS - 1), rest = all.slice(list.length);
    // naam en stand samen op één regel: de langste bepaalt hoe groot de letters in dit vlak kunnen zijn
    const long = Math.max(24, ...list.map((x) => (this._klaarKeuze(x) ? x.naam.length + 14 : Math.max(x.naam.length, 0.8 * (x.in || "").length) + Math.max((x.what || "").length, 0.8 * (x.when || "").length))));
    return html`<section class="t rules" style="--n:${list.length};--c:${long}">${list.map((x) => html`<div class="rule" @click=${() => this._open(`regel:${x.id}`)}><div class="in">
      <span class="rond" style=${x.col ? `background:${x.col};color:#fff` : ""}><ha-icon icon=${x.icon}></ha-icon>${x.nr ? html`<i class="nr">${x.nr}</i>` : nothing}</span>
      <span class="nm"><span class="n1">${x.naam}</span><span class="n2">${x.watching ? "Kijkt alleen mee" : this._klaarKeuze(x) ? "Zit het blokje erin?" : hoofd(x.in)}</span></span>
      ${this._zetKlaar(x) || html`<span class="wt"><b>${x.what}</b><span class="n2">${x.when}</span></span>`}</div></div>`)}${
      !rest.length ? nothing : html`<div class="rule" @click=${() => this._open("regels")}><div class="in"><span class="rond"><ha-icon icon="mdi:dots-horizontal"></ha-icon></span>
        <span class="nm"><span class="n1">Nog ${rest.length} andere</span><span class="n2">${rest.map((x) => x.naam).join(", ")}</span></span></div></div>`}</section>`;
  }

  _klaarKeuze(x) { return this._o.control !== false && (this._st(x.status)?.attributes.keuzes || []).find((q) => q.wat === "klaar"); }
  /** Vaatwasser klaarzetten met één tik, zonder eerst een scherm te openen. Begint hij dan meteen, dan vragen we het eerst. */
  _zetKlaar(x) {
    const k = this._klaarKeuze(x);
    return !k ? null : html`<button class="klaar" ?disabled=${this._busyWith === k.wat} @click=${async (e) => {
      e.stopPropagation();
      if (this.options) return;                                  // voorbeeld op de beheerpagina
      if (k.zeker) { this._open(`regel:${x.id}`); this._ask = k.wat; return; }
      await this._do(x, k);
      if (!this._said?.ok) { const said = this._said; this._open(`regel:${x.id}`); this._said = said; } else this._said = null;
    }}><ha-icon icon=${k.icoon}></ha-icon>${k.naam}</button>`;
  }

  /** Een apparaat begint: groot bericht. */
  _watch() {
    if (!this.hass || !this._config || this.options) return;
    for (const a of this._config.apparaten || []) {
      const busy = this._busy(this._st(a.status)), was = this._was.get(a.id);
      if (busy === null) continue;
      this._was.set(a.id, busy);
      if (a.soort === "vaatwasser" && this._o.notes) continue;            // daarvan komt al een bericht met de tekst (msh-kiosk.js)
      if (!this._o.alert || was !== false || !busy || this._st(a.meekijken)?.state === "on") continue;
      window.dispatchEvent(new CustomEvent("msh-kiosk-alert", { detail: { icon: RULE_ICONS[a.soort] || RULE_ICONS.apparaat, title: `${a.naam} gaat nu aan` } }));   // msh-kiosk.js
    }
  }

  // ---------- verloop ----------

  /** Prijs per kwartier (of per uur, als de prijzen zo komen), van het begin van dit uur tot het einde van wat bekend is
   *  (Johan 28-12). Een driehoekje wijst aan waar het nu is, een genummerd rondje waar er iets begint. */
  _course(rules) {
    const f = timeFmt(this.hass), now = Date.now(), all = this._slots(this._config.buy), H = all.filter((x) => x.e > now - now % HOUR).sort((a, b) => a.s - b.s);
    if (H.length < 2) return nothing;
    const from = H[0].s, to = H[H.length - 1].e, wide = this._wide || 600, at = (t) => (t - from) / (to - from);
    const parts = this._parts(all), lo = Math.min(0, ...H.map((x) => x.v)), hi = Math.max(1, ...H.map((x) => x.v));
    const L = this._levels, y = (v) => (v - lo) / (hi - lo) * 100;
    // zelfde kleuren als het prijsvlak: buiten de blokken gewoon grijs
    const paint = ({ s, e }) => { const m = (s + e) / 2, k = parts.find((p) => p.s <= m && m < p.e)?.k; return L[{ cheap: "g2", dear: "d2" }[k] || k]?.[0] || "rgba(127, 127, 127, .45)"; };
    // Eén rondje met een nummer per begintijd, op die tijd boven de balken. Vlak na elkaar: iets naar rechts, nooit over elkaar.
    const marks = [];
    const nu = Math.min(1, Math.max(0, at(now))) * wide, PIJL = 9;      // halve breedte van het driehoekje; rondjes blijven ernaast
    for (const [n, start] of new Map(rules.filter((r) => r.nr).map((r) => [r.nr, r.start]))) {
      if (start >= from && start < to) marks.push({ n, x: at(start) * wide });
    }
    marks.sort((p, q) => p.x - q.x).forEach((m, k) => { m.x = Math.max(MARK / 2, nu + PIJL + 2 + MARK / 2, m.x, k ? marks[k - 1].x + MARK + 2 : 0); });
    for (let k = marks.length - 1, max = wide - MARK / 2; k >= 0; k -= 1) { marks[k].x = Math.min(marks[k].x, max); max = marks[k].x - MARK - 2; }
    const top = (x) => Math.max(0, ...H.filter((h) => at(h.e) * wide > x - MARK / 2 && at(h.s) * wide < x + MARK / 2).map((h) => h.v));
    // Een uur is één aaneengesloten stuk, met alleen ruimte tussen de uren (Johan 28-12). Op hele pixels, anders schemert
    // er tussen de kwartieren toch een streepje door.
    const px = (t) => Math.round(at(t) * wide), gap = (h) => (h.e % HOUR === 0 ? 2 : 0);
    const hours = [];
    for (let t = Math.ceil(from / HOUR) * HOUR; t < to; t += HOUR) if (f.hour(t) % 3 === 0 && at(t) * wide > 26 && at(t) * wide < wide - 8) hours.push(t);
    return html`<section class="t course" @click=${() => this._open("prijzen")}><div class="in"><div class="bars"><div class="vak">${H.map((x) => html`<i class=${x.e <= now ? "weg" : ""} style="left:${px(x.s)}px;width:${
      px(x.e) - px(x.s) - gap(x)}px;bottom:${y(Math.min(x.v, 0))}%;height:${Math.max(2, Math.abs(x.v) / (hi - lo) * 100)}%;background:${paint(x)}"></i>`)}${
      marks.map((m) => html`<span class="nr" style="left:${m.x / wide * 100}%;bottom:${y(top(m.x))}%">${m.n}</span>`)}<b class="pijl" role="img" aria-label="Nu" style="left:${nu / wide * 100}%;bottom:calc(${y(Math.max(0, H.find((h) => h.s <= now && now < h.e)?.v ?? 0))}% + 3px)"></b></div></div>
      <div class="hours"><span class="nu">${f.hour(from)}</span>${hours.map((t) => html`<span style="left:${at(t) * 100}%">${f.hour(t) === 0 ? f.wd(t) : f.hour(t)}</span>`)}</div></div></section>`;
  }

  // ---------- na een tik ----------

  /** what: house, net, sun, bat of soc (geschiedenis), vandaag of morgen (zon), prijzen, weer, of regel:<id>. */
  _open(what) {
    if (this.options) return;                                    // voorbeeld op de beheerpagina
    if (what === "prijzen" && !this._config.prijzen) return;
    this._detail = what; this._ask = null; this._said = null;
    this._keep();
  }
  _close = () => { this._detail = null; this._ask = null; this._said = null; clearTimeout(this._detailTimer); };
  _keep() { clearTimeout(this._detailTimer); this._detailTimer = setTimeout(this._close, DETAIL_FOR); }

  _detailView(hass, rules) {
    const what = this._detail, c = this._config;
    if (!what) return nothing;
    const rule = what.startsWith("regel:") && rules.find((r) => `regel:${r.id}` === what);
    if (what.startsWith("regel:") && !rule) return nothing;
    const app = what.startsWith("verbruik:") && (c.verbruikers || []).find((a) => `verbruik:${a.id}` === what);
    const title = app ? app.naam : rule ? rule.naam : { house: "Huis verbruikt", net: "Inkoop en verkoop", sun: "Zon", bat: "Batterij", soc: "Batterij",
      vandaag: "Zon vandaag", morgen: "Zon morgen", prijzen: "Stroomprijzen", weer: "Weer, komende 24 uur", regels: "Slimme regels" }[what];
    let body;
    if (app) body = html`<msh-verbruik-detail los .hass=${hass} .a=${app}></msh-verbruik-detail>`;
    else if (rule) body = this._ruleView(rule);
    else if (what === "regels") body = html`<div class="alle" style="--n:${rules.length}">${this._rulesTile(rules, true)}</div>`;
    else if (what === "weer") body = html`<msh-weer-uren .hass=${hass}></msh-weer-uren>`;
    else if (what === "prijzen") body = html`<msh-stroomprijzen-card .hass=${hass} ._config=${c.prijzen}></msh-stroomprijzen-card>`;
    else {
      const zon = what === "vandaag" || what === "morgen";
      if (this._detailCfg?.what !== what) this._detailCfg = { what, cfg: { ...c, only: zon ? "zon" : what, day: what } };
      body = html`<msh-start-card .hass=${hass} ._config=${this._detailCfg.cfg}></msh-start-card>`;
    }
    return html`<div class="detail" @pointerdown=${() => this._keep()} @scroll=${{ handleEvent: () => this._keep(), capture: true }}>
      <div class="dkop"><button class="terug" @click=${this._close}><ha-icon icon="mdi:arrow-left"></ha-icon>Terug</button><h2>${title}</h2></div>
      <div class="dlijf">${body}</div></div>`;
  }

  /** Wat het apparaat gaat doen, en wat je daar nu aan kunt veranderen. De keuzes komen van ingrijpen.py. */
  _ruleView(x) {
    const d = this._st(x.status)?.attributes || {}, o = this._o;
    const list = o.control === false ? [] : d.keuzes || [], ask = this._ask && list.find((k) => k.wat === this._ask);
    return html`<div class="regel">
      <div class="nu"><span class="rond" style=${x.col ? `background:${x.col};color:#fff` : ""}><ha-icon icon=${x.icon}></ha-icon></span>
        <div><b>${x.what}</b>${x.when ? html`<span>${x.when}${x.in ? ` (${x.in})` : ""}</span>` : nothing}</div></div>
      <p>${d.tekst}</p>
      ${d.fout ? html`<p class="mis">${d.fout}</p>` : nothing}
      ${this._said ? html`<p class=${this._said.ok ? "goed" : "mis"} role="status">${this._said.text}</p>` : nothing}
      ${ask ? html`<div class="vraag"><b>${ask.zeker}</b><div>
          <button class="knop ja" ?disabled=${!!this._busyWith} @click=${() => this._do(x, ask)}><b>Ja, ${ask.naam.toLowerCase()}</b></button>
          <button class="knop" @click=${() => { this._ask = null; }}><b>Nee</b></button></div></div>`
        : html`<div class="knoppen">${list.map((k) => html`<button class="knop" ?disabled=${!!this._busyWith}
            @click=${() => { this._said = null; if (k.zeker) this._ask = k.wat; else this._do(x, k); }}>
            <ha-icon icon=${k.icoon}></ha-icon><span><b>${k.naam}</b><small>${k.uitleg}</small></span></button>`)}</div>`}
      ${list.length ? nothing : html`<p class="stil">${o.control === false ? "Aanpassen kan op de pagina Slimme regels." : x.watching ? "Dit apparaat kijkt alleen mee. Mijn Slim Huis schakelt het nog niet."
        : x.soort === "vaatwasser" && NOT_READY.includes(d.reden) ? "Zet de vaatwasser klaar, doe de deur dicht en druk op Remote Start. Daarna kun je hier kiezen." : "Hier valt nu niets te kiezen."}</p>`}
    </div>`;
  }

  async _do(x, k) {
    this._busyWith = k.wat;
    try {
      await this.hass.callWS({ type: "mijnslimhuis/regel/doe", regel: x.id, wat: k.wat });
      this._said = { ok: true, text: k.wat === "start" ? `${x.naam} krijgt het startsein.` : "Gedaan." };
    } catch (e) { this._said = { ok: false, text: `Dat lukt niet: ${e?.message || "geen verbinding"}.` }; }
    this._ask = null; this._busyWith = null;
  }

  // ---------- bovenbalk ----------

  _top() {
    const o = this._o, now = Date.now(), f = timeFmt(this.hass);
    const wid = Object.keys(this.hass.states).find((id) => id.startsWith("weather.")), w = o.weather && this._st(wid);
    if (!o.clock && !w && !o.text) return nothing;
    const tz = this.hass.config?.time_zone, date = new Date(now).toLocaleDateString("nl-NL", { weekday: "long", day: "numeric", month: "long", ...(tz ? { timeZone: tz } : {}) });
    const temp = w ? num(w.attributes.temperature) : null;
    return html`<header>${o.clock ? html`<b>${f.hm(now)}</b><span>${date}</span>` : nothing}<span class="txt">${o.text}</span>
      ${w && !OFF.includes(w.state) ? html`<button class="wx" aria-label="Weer van de komende 24 uur" @click=${() => this._open("weer")}><ha-icon icon=${weerIcoon(w.state, this._st("sun.sun")?.state === "below_horizon")}></ha-icon>${temp === null ? "" : `${fx(temp, 0)}°`}</button>` : nothing}</header>`;
  }

  render() {
    if (!this.hass || !this._config || !this._o) return nothing;
    const o = this._o, dark = this._dark, on = (t) => o.tiles.includes(t), moment = this._moment(), rules = this._number(this._rules(), on("verloop"));
    const hass = { ...this.hass, themes: { ...this.hass.themes, darkMode: dark } };
    // [groei, vlak]; wat uit staat of niets te melden heeft valt weg
    const some = (list) => list.filter(([, x]) => x !== nothing);
    const nu = [6, on("nu") ? this._now(hass) : nothing], price = [5, on("prijs") ? this._price(moment) : nothing];
    const rule = [1.5 * (rules.length < 3 ? rules.length + 1 : Math.max(5, Math.min(MAX_REGELS, rules.length))), on("regels") ? this._rulesTile(rules) : nothing];
    const low = [[1.7, on("zon") ? this._solar() : nothing], [o.sensors.length > 3 ? 2.8 : 1.7, on("sensoren") ? this._sensors() : nothing]];
    const row = (g, list) => (list.length ? html`<div class="r x${list.length}" style="flex-grow:${g}">${list.map(([, x]) => x)}</div>` : nothing);
    const col = (list) => html`<div class="c">${list.map(([g, x]) => html`<div class="h" style="flex-grow:${g}">${x}</div>`)}</div>`;
    const left = some([price, rule]), right = some([nu, ...low]), course = on("verloop") ? this._course(rules) : nothing;
    // zon en sensoren hebben weinig hoogte nodig: die komen als smalle strook onder Nu, zodat Nu groot kan zijn
    const cols = nu[1] !== nothing && right.length > 1 && left.length > 0;
    const main = cols ? html`<div class="r two" style="flex-grow:8">${col(left)}${col(right)}</div>`
      : [row(5 * Math.max(1, o.size / 150), some([price, nu])), row(1.6 + 0.8 * Math.min(MAX_REGELS, rules.length || 1), some([rule, ...low]))];
    const apparaten = on("apparaten") ? verbruikersVlak(hass, this._config.verbruikers, { kiosk: true, alleenAan: o.only_busy !== false, lees: (id) => this._rustig.num(id),
      naast: Math.max(2, Math.floor((this._wide || 990) / (190 * Math.max(1, o.size / 150)))), top: this._groot, open: (id) => this._open(`verbruik:${id}`) }) : nothing;
    const empty = apparaten === nothing && !left.length && !right.length && course === nothing;
    // de prijskleur alleen op het hoofdscherm: de schermen na een tik houden de gewone achtergrond (--bg)
    return html`<div class="k ${dark ? "dark" : ""}" style="--z:${o.size / 100};${o.tint && moment ? `background:color-mix(in srgb, ${moment.bg} 45%, ${dark ? "#101214" : "#fff"})` : ""}">
      ${this._top()}
      ${main}
      ${apparaten === nothing ? nothing : html`<div class="r" style="flex-grow:1.7">${apparaten}</div>`}
      ${course === nothing ? nothing : html`<div class="r" style="flex-grow:${cols ? 1.5 : 2}">${course}</div>`}
      ${!empty ? nothing : html`<p class="empty">Kies op de pagina Kiosk wat hier moet staan.</p>`}
      ${this._detailView(hass, rules)}
    </div>`;
  }

  static styles = [baseStyles, css`
    :host { height: var(--msh-kiosk-h, calc(100vh - var(--header-height, 0px))); container-type: size; overflow: hidden; }
    .k { --bg: #eef0f2; --card: #fff; --primary-text-color: #212121; --secondary-text-color: #5f6368; --msh-card: var(--card); --msh-house: #f57c00;
      --msh-line: rgba(127, 127, 127, .25); height: 100%; padding: 14px; display: flex; flex-direction: column; gap: 12px; position: relative;
      background: var(--bg); color: var(--primary-text-color); user-select: none; -webkit-user-select: none; line-height: 1.12; }
    .k.dark { --bg: #101214; --card: #1d2023; --primary-text-color: #e6e8ea; --secondary-text-color: #a3a9af; --nat: #7dd3fc; }
    header { flex: none; display: flex; align-items: center; gap: 4px 16px; font-size: calc(12px + 4px * var(--z)); padding: 0 6px; white-space: nowrap; }
    header b { font-size: 1.35em; font-weight: 500; font-variant-numeric: tabular-nums; }
    header .txt { flex: 1; overflow: hidden; text-overflow: ellipsis; text-align: center; font-weight: 500; }
    .wx { display: inline-flex; align-items: center; gap: 6px; margin: -10px -12px; padding: 10px 12px; border: 0; background: none; color: inherit; font: inherit; font-size: 1.25em; cursor: pointer; } .wx ha-icon { --mdc-icon-size: 1.3em; }
    .r { flex: 1 1 0; min-height: 0; display: flex; gap: 12px; }
    .c { flex: 1 1 0; min-width: 0; display: flex; flex-direction: column; gap: 12px; } .h { flex: 1 1 0; min-height: 0; display: flex; }
    .t { flex: 1 1 0; background: var(--card); border-radius: 16px; container-type: size; overflow: hidden; }
    .in { height: 100%; display: flex; flex-direction: column; }
    /* elk cijfer: zo groot als de schuif zegt, maar nooit groter dan het vlak (--c = aantal tekens) */
    .price .in { padding: 4cqh 5cqw; gap: 1.5cqh; }
    .price .word { font-weight: 700; letter-spacing: -.01em; font-size: min(calc(40px * var(--z)), calc(27cqh / var(--l)), calc(88cqw / var(--c) / .6)); line-height: 1.02; }
    .price .s { font-size: min(calc(17px * var(--z)), 10cqh, 4.6cqw); } .price .m { font-size: min(calc(30px * var(--z)), 17cqh, 7cqw); font-weight: 500; }
    /* grote cijfers: de prijs zelf groter dan het woord, op een eigen regel */
    .price.big .in { padding: 3cqh 5cqw; } .price.big .word { font-size: min(calc(28px * var(--z)), calc(20cqh / var(--l)), calc(70cqw / var(--c) / .6)); } .price.big .m { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 .5em; font-size: min(calc(20px * var(--z)), 9cqh, 6cqw); }
    .price.big .ct { order: -1; flex-basis: 100%; margin: 0 !important; font-size: min(calc(56px * var(--z)), 32cqh, 19cqw); font-weight: 600; line-height: 1.05; white-space: nowrap; }
    .price.big .ct .s { font-size: min(calc(20px * var(--z)), 9cqh, 5cqw); }
    .price .ct { font-variant-numeric: tabular-nums; } .price .m .ct:not(:first-child) { margin-left: .5em; } .price .m .s { font-weight: 400; }
    .rek { flex: 1; }
    /* woord in een vaste kolom, dan staan de tijden recht onder elkaar */
    .next { display: grid; gap: min(8px, 4cqh); justify-content: start; font-variant-numeric: tabular-nums; }
    .next > span { border-radius: 8px; padding: .2em .7em; box-shadow: 0 0 0 1.5px rgba(255, 255, 255, .75); white-space: nowrap; }
    .next b { display: inline-block; min-width: calc(var(--w) * .58em + .8em); font-weight: 700; } .next .maybe { opacity: .8; }
    .cells { display: grid; gap: 1px; background: var(--msh-line); grid-template-columns: repeat(2, minmax(0, 1fr)); grid-auto-rows: minmax(0, 1fr); }
    .cells.n1 { grid-template-columns: 1fr; } .cells.n3 > :first-child:last-child, .now.n3 > :first-child { grid-column: 1 / -1; }
    .solar, .own { grid-template-columns: repeat(auto-fit, minmax(0, 1fr)); }
    .solar.n2, .own.n2 { grid-template-columns: 1fr 1fr; } .solar.n3, .own.n3, .own.n5, .own.n6 { grid-template-columns: repeat(3, minmax(0, 1fr)); } .own.n4 { grid-template-columns: 1fr 1fr; }
    .cell { background: var(--card); container-type: size; } .cell .in { justify-content: center; align-items: center; text-align: center; gap: 2cqh; padding: 0 4cqw; }
    .cell .s { font-size: min(calc(17px * var(--z)), 17cqh, 11cqw); color: var(--secondary-text-color); max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    /* eenheid op een eigen regel, dan kan het getal de hele breedte krijgen; in een breed, laag vak staat hij erachter */
    .val { font-size: min(calc(84px * var(--z)), 47cqh, calc(92cqw / var(--c) / .58)); font-weight: 600; font-variant-numeric: tabular-nums; white-space: nowrap; line-height: .95; display: flex; flex-direction: column; align-items: center; }
    .val small { font-size: min(calc(17px * var(--z)), 15cqh, 11cqw); font-weight: 400; line-height: 1.1; margin-top: 3cqh; color: var(--secondary-text-color); }
    .now .val { font-size: min(calc(84px * var(--z)), 46cqh, calc(92cqw / var(--c) / .58)); } .now .cell .s, .now .val small { font-size: min(calc(17px * var(--z)), 12cqh, 11cqw); }
    .bar { flex: none; width: 88%; height: clamp(5px, 6cqh, 16px); margin-top: 2cqh; border-radius: 9px; background: rgba(127, 127, 127, .22); position: relative; overflow: hidden; }
    .bar i { position: absolute; top: 0; bottom: 0; border-radius: 9px; transition: left .6s ease, width .6s ease; }
    .bar b { position: absolute; left: calc(50% - 1.5px); top: 0; bottom: 0; width: 3px; background: var(--primary-text-color); }
    @container (min-aspect-ratio: 5/2) { .val { flex-direction: row; align-items: baseline; gap: .2em; font-size: min(calc(84px * var(--z)), 58cqh, calc(92cqw / (var(--c) + var(--u)) / .58)) !important; } .val small { font-size: .5em !important; margin: 0; } }
    .now.wijzers { padding: 8px; } msh-start-card { display: block; height: 100%; }
    .now.energiestroom { background: none; }
    .rules { display: grid; grid-auto-rows: minmax(0, 1fr); gap: 1px; background: var(--msh-line); }
    .rule { background: var(--card); container-type: size; }
    .rule .in { flex-direction: row; align-items: center; gap: min(16px, 3cqw); padding: 0 min(18px, 3cqw); }
    .rond { flex: none; width: min(calc(44px * var(--z)), 74cqh, 14cqw); aspect-ratio: 1; border-radius: 50%; display: grid; place-items: center; background: rgba(127, 127, 127, .16); }
    .rond ha-icon { --mdc-icon-size: min(calc(26px * var(--z)), 44cqh, 8cqw); }
    .nm { flex: 1 1 0; } .wt { flex: 0 1 auto; text-align: right; } .nm, .wt { display: flex; flex-direction: column; overflow: hidden; }
    .n1, .wt b, .n2 { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .n1, .wt b { font-size: min(calc(23px * var(--z)), 38cqh, 5cqw, calc(76cqw / var(--c) / .53)); font-weight: 500; line-height: 1.2; } .wt b { font-weight: 700; }
    .n2 { font-size: min(calc(18px * var(--z)), 28cqh, 4.2cqw); color: var(--secondary-text-color); } .wt .n2 { color: inherit; }
    .alle { height: calc(84px * var(--n)); display: flex; }
    .klaar { flex: none; font: inherit; font-size: min(calc(23px * var(--z)), 34cqh, 5cqw); font-weight: 600; display: flex; align-items: center; gap: .4em; min-height: min(56px, 84cqh); padding: 0 1em 0 .8em;
      border: 0; border-radius: 99px; background: #15803d; color: #fff; cursor: pointer; } .klaar ha-icon { --mdc-icon-size: 1.25em; } .klaar:active { opacity: .75; } .klaar[disabled] { opacity: .5; }
    .course .in { padding: 10px 14px 6px; gap: 4px; }
    .bars { flex: 1; min-height: 0; position: relative; }
    .bars i { position: absolute; } .bars .weg { opacity: .4; }
    .pijl { position: absolute; transform: translateX(-50%); border: 9px solid transparent; border-top: 13px solid var(--primary-text-color); border-bottom: 0; }
.bars .vak { position: absolute; top: 28px; left: 0; right: 0; bottom: 0; pointer-events: none; }
    .nr { display: grid; place-items: center; width: 26px; height: 26px; border-radius: 50%; background: #488fc2; color: #fff; box-shadow: 0 0 0 2px var(--card); font: 600 16px/1 -apple-system, system-ui, Roboto, sans-serif; font-variant-numeric: tabular-nums; }
    .bars .nr { position: absolute; transform: translateX(-50%); margin-bottom: 2px; }
    .rond { position: relative; } .rond .nr { position: absolute; right: -14%; top: -10%; width: 46%; height: 46%; font-size: min(calc(14px * var(--z)), 24cqh, 4.5cqw); }
    .hours { position: relative; height: 1.15em; font-size: calc(9px + 3px * min(var(--z), 2)); color: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
    .hours span { position: absolute; transform: translateX(-50%); white-space: nowrap; } .hours .nu { left: 0; transform: none; }
    .empty { margin: auto; font-size: 20px; }
    .t.price, .t.now, .cell, .rule, .t.course { cursor: pointer; -webkit-tap-highlight-color: rgba(127, 127, 127, .25); }
    .detail { position: absolute; inset: 0; z-index: 4; background: var(--bg); display: flex; flex-direction: column; line-height: 1.35;
      --card-background-color: var(--card); --ha-card-background: var(--card); --divider-color: var(--msh-line); --primary-background-color: var(--bg); }
    .dkop { flex: none; display: flex; align-items: center; gap: 20px; padding: 14px 18px 10px; } .dkop h2 { font-size: 26px; font-weight: 500; }
    .terug { font: inherit; font-size: 20px; font-weight: 500; display: flex; align-items: center; gap: 10px; min-height: 56px; padding: 0 24px 0 18px; border: 0; border-radius: 28px;
      background: var(--card); color: inherit; cursor: pointer; } .terug ha-icon { --mdc-icon-size: 26px; }
    .dlijf { flex: 1; min-height: 0; overflow-y: auto; -webkit-overflow-scrolling: touch; padding: 6px 22px 22px; } .dlijf msh-start-card { height: auto; }
    .dlijf msh-stroomprijzen-card { display: block; margin: 0 -16px; }
    .regel { max-width: 900px; margin: 0 auto; font-size: 20px; } .regel p { margin: 16px 0; color: var(--secondary-text-color); }
    .regel .nu { display: flex; align-items: center; gap: 20px; } .regel .rond { width: 76px; } .regel .rond ha-icon { --mdc-icon-size: 42px; }
    .regel .nu b { display: block; font-size: 34px; font-weight: 700; } .regel .nu span:not(.rond) { font-size: 22px; }
    .regel .goed, .regel .mis { padding: 12px 16px; border-radius: 12px; color: inherit; } .regel .goed { background: rgba(22, 163, 74, .2); } .regel .mis { background: rgba(227, 179, 65, .25); }
    .knoppen { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 14px; margin-top: 22px; }
    .knop { font: inherit; text-align: left; color: inherit; background: var(--card); border: 2px solid var(--msh-line); border-radius: 16px; padding: 16px 20px; min-height: 92px; cursor: pointer;
      display: flex; align-items: center; gap: 18px; } .knop ha-icon { flex: none; --mdc-icon-size: 34px; } .knop:active { border-color: currentColor; } .knop[disabled] { opacity: .5; }
    .knop b { display: block; font-size: 22px; font-weight: 600; } .knop small { display: block; font-size: 16px; color: var(--secondary-text-color); margin-top: 3px; }
    .vraag { margin-top: 24px; } .vraag > b { font-size: 28px; font-weight: 600; } .vraag > div { display: flex; gap: 14px; margin-top: 18px; }
    .vraag .knop { flex: 1; justify-content: center; text-align: center; } .knop.ja { background: #15803d; border-color: #15803d; color: #fff; }
    @container (max-aspect-ratio: 1/1) {   /* staand: vlakken onder elkaar */
      .r { flex-direction: column; } .r.x2, .r.x3 { flex-basis: 12%; } .two > :last-child { flex-grow: 1.2; }
      header { flex-wrap: wrap; } header .txt { order: 9; flex-basis: 100%; }
    }
  `];
}

if (!customElements.get("msh-kiosk-card")) customElements.define("msh-kiosk-card", MshKioskCard);
