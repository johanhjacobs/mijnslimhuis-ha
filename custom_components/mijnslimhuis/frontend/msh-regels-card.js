// Mijn Slim Huis: dashboard Slimme regels als één kaart. Per gekoppeld apparaat: wat het nu doet, waarom, en wat het
// de komende uren gaat doen. Rekenen gebeurt in de integratie (regels.py); de kaart tekent alleen.
import { LitElement, html, nothing, css } from "./lit.js";
import { BATT_CHARGE, BATT_DISCHARGE, SUN, ms, timeFmt, levelColours, negColours, baseStyles, followConfig, navigate, sleutel } from "./msh-common.js";
import { laadHistorie, historieVenster, historieStyles, resultaatNu, soortMeting, verbruikVandaag } from "./msh-historie.js";

const OFF = ["unknown", "unavailable", ""];
const ICONS = { boiler: "mdi:water-boiler", auto: "mdi:car-electric", vaatwasser: "mdi:dishwasher", warmte: "mdi:heat-wave", zon: "mdi:solar-power-variant",
  batterij: "mdi:home-battery", seintje: "mdi:cellphone-message", apparaat: "mdi:power-plug" };
const STAND = { aan: "Aan", uit: "Uit", hoger: "Iets hoger", lager: "Iets lager", normaal: "Gewoon", beperkt: "Verkoopt niet",
  laden: "Laadt uit het net", staat_uit: "Niet slim" };
const NU = {
  groen: ["mdi:arrow-down-bold", "Stroom is nu goedkoop"], rood: ["mdi:arrow-up-bold", "Stroom is nu duur"],
  gewoon: ["mdi:minus", "Gewone prijs"], verkoop_onder_nul: ["mdi:transmission-tower-off", "Verkopen kost nu geld"],
  inkoop_onder_nul: ["mdi:cash-plus", "Stroom gebruiken levert nu geld op"], geen_prijs: ["mdi:help", "Nu geen prijzen, alles staat gewoon"],
};
const ALSOF = { niet: "Niet", groen: "Stroom is goedkoop", rood: "Stroom is duur", gewoon: "Gewone prijs",
  verkoop_onder_nul: "Verkoop onder nul", inkoop_onder_nul: "Inkoop onder nul" };
const VERBRUIKERS = ["boiler", "auto", "apparaat"];
/** Vaatwasser: kort wat hij doet, naar de reden. De rest is "Wacht". */
const VAAT = { bezig: "Bezig", groen: "Start", inkoop_negatief: "Start", wacht: "Wacht op groen", geen_prijs: "Wacht op prijzen", overgeslagen: "Deze keer niet", doe_deur_dicht: "Doe de deur dicht", remote_moet_aan: "Zet Start op afstand aan", opstarten: "Even wachten",
  onbekend: "Niet bereikbaar" };
/** Uitleg bij de kleuren van de tijdlijnen, in deze volgorde. */
const UITLEG = { groen: "goedkoop, aan", gewoon: "gewoon", rood: "duur, uit of minder", wacht: "wacht", inkoop: "inkoop onder nul", verkoop: "verkoop onder nul" };
/** Thuisbatterij, in de woorden van de bewoner: wat hij in een stuk van het plan doet. */
const PLAN = { laden: ["Laden", "Met goedkope stroom"], bewaren: ["Bewaren", "Voor duurdere uren"], huis: ["Ontladen", "Voor je huis"],
  zelf: ["Laden en ontladen", "Zon die over is gaat erin, je huis haalt het eruit."], leeg: ["Leeg", "Wacht op goedkope stroom"] };
const REGELT = { uit: ["Mijn Slim Huis regelt de batterijen niet", ""], regelt: ["Mijn Slim Huis regelt de batterijen", ""],
  start: ["Mijn Slim Huis begint met regelen", ""], meter_weg: ["De batterijen staan stil", "De slimme meter meldt niets. Zodra hij er weer is, gaat het regelen vanzelf verder."],
  accu_weg: ["Mijn Slim Huis regelt, maar mist een batterij", "Controleer of de batterij aan staat en wifi heeft."],
  anders: ["Gestopt met regelen", "Iets anders stuurt deze batterijen ook aan, en twee regelaars werken elkaar tegen. Zet dat eerst uit en neem het dan opnieuw over."] };
REGELT.meten = ["Mijn Slim Huis meet hoe snel de batterijen volgen", "Dat duurt een paar minuten. Daarna gaat het regelen vanzelf verder."];
/** Eén Marstek: die regelt weer zelf als Mijn Slim Huis stopt. */
const MARSTEK = { ...REGELT, uit: ["Mijn Slim Huis regelt de batterij niet", ""], regelt: ["Mijn Slim Huis regelt de batterij", ""],
  meter_weg: ["De batterij staat stil", REGELT.meter_weg[1]],
  accu_weg: ["Controleer het kastje bij de batterij", "Heeft het stroom en wifi, en zitten de kabels vast? Verder hoef je niets te doen."],
  anders: ["Gestopt met regelen", "Iets anders stuurt deze batterij ook aan, en twee regelaars werken elkaar tegen. Zet dat eerst uit en neem het dan opnieuw over."],
  meten: ["Mijn Slim Huis meet hoe snel de batterij volgt", REGELT.meten[1]] };
const ACCU_VELD = ["Inhoud van de batterij", "Laadvermogen", "Ontlaadvermogen", "Ondergrens", "Bovengrens", "Rendement", "Hoogste inkoop bij laden uit het net"];
const KORT = 6;                                         // zoveel regels van het logboek meteen zichtbaar

class MshRegelsCard extends LitElement {
  static properties = {
    hass: { attribute: false }, _config: { state: true }, _busy: { state: true }, _meer: { state: true },
    _hist: { state: true },               // geopende geschiedenis: {id, uren, data, hv}
    _vraagt: { state: true },             // vaatwasser: gevraagd of hij meteen mag beginnen (id van de regel)
  };

  constructor() { super(); this._busy = {}; this._timers = {}; this._stand = {}; this._meer = false; }
  setConfig(config) { this._config = config || {}; }
  getCardSize() { return 12; }
  updated() {
    followConfig(this, "slimhuis-regels");
    this._haalVandaag();
    const venster = this.renderRoot.querySelector("dialog");
    if (venster && !venster.open) venster.showModal();
  }
  connectedCallback() { super.connectedCallback(); this._klok = setInterval(() => this.requestUpdate(), 60000); }
  disconnectedCallback() { super.disconnectedCallback(); clearInterval(this._klok); }

  _st(id) { return id ? this.hass?.states[id] : undefined; }
  _on(id) { return this._st(id)?.state === "on"; }
  get _admin() {
    const c = this._config;
    return (c.admin_id && this.hass.user?.id === c.admin_id) || this._on(c.show_admin);
  }
  get _hid() { return this._on(this._config.show_admin) ? "" : "hid"; }

  async _call(id, domain, service, data = {}) {
    try { await this.hass.callService(domain, service, { entity_id: id, ...data }); return true; } catch (e) {
      this._flash(id, `Lukt niet: ${e?.message || e}`); return false;
    }
  }
  _flash(id, text) {
    this._busy = { ...this._busy, [id]: text };
    clearTimeout(this._timers[id]);
    this._timers[id] = setTimeout(() => { const b = { ...this._busy }; delete b[id]; this._busy = b; }, 5000);
  }
  _note(id) { return this._busy[id] ? html`<div class="hint flash">${this._busy[id]}</div>` : nothing; }

  // ---------- bouwstenen ----------
  _check(id, label, hint = "") {
    const st = this._st(id);
    if (!st) return nothing;
    // bij het herladen is de schakelaar even weg: het vinkje houdt dan zijn laatste stand
    const weg = OFF.includes(st.state), on = (weg ? this._stand[id] : (this._stand[id] = st.state)) === "on";
    return html`<label class="ck"><input type="checkbox" .checked=${on} ?disabled=${weg}
        @change=${(e) => this._call(id, "switch", e.target.checked ? "turn_on" : "turn_off")}>
      <span class="grow"><span>${label}</span>${hint ? html`<div class="hint">${hint}</div>` : nothing}${this._note(id)}</span></label>`;
  }
  _pick(id, option) { if (this._st(id)?.state !== option) this._call(id, "select", "select_option", { option }); }
  _keuze(id, name, label = (o) => o) {
    const st = this._st(id);
    if (!st) return nothing;
    return html`<div class="field"><span class="grow">${name}${this._note(id)}</span><span class="selwrap">
      <select aria-label=${name} @change=${(e) => this._pick(id, e.target.value)}>
        ${(st.attributes.options || []).map((o) => html`<option value=${o} ?selected=${o === st.state}>${label(o)}</option>`)}</select></span></div>`;
  }
  _uren(id) {
    const st = this._st(id);
    if (!st) return nothing;
    return html`<div class="field"><span class="grow">Uren achter elkaar${this._note(id)}</span>
      <span class="seg" role="radiogroup" aria-label="Uren achter elkaar">${(st.attributes.options || []).map((o) => html`<button role="radio"
        aria-checked=${o === st.state ? "true" : "false"} class=${o === st.state ? "on" : ""} @click=${() => this._pick(id, o)}>${o}</button>`)}</span></div>`;
  }

  /** Is dit een verschil met de thermostaat (regels.py, is_verschil) in plaats van een temperatuur? Dan hoort er een + voor. */
  _verschil(a) {
    const w = ["doel_groen", "doel_gewoon", "doel_rood"].map((wat) => parseFloat(this._st(a[wat])?.state));
    return w.every((x) => Math.abs(x) <= 10);
  }
  _graden(a, kleur) {
    const plus = this._verschil(a);
    const rij = [["doel_groen", "Groen", kleur.g2], ["doel_gewoon", "Normaal", kleur.n], ["doel_rood", "Rood", kleur.d2]]
      .map(([wat, naam, c]) => ({ id: a[wat], naam, c, st: this._st(a[wat]) })).filter((x) => x.st);
    if (!rij.length) return nothing;
    return html`<div class="field graden">${rij.map((x) => html`<label><span><i style="background:${x.c}"></i>${x.naam}</span>
        <span class="gr">${plus && Number(x.st.state) > 0 ? html`<b class="plus">+</b>` : nothing}<input type="number" inputmode="decimal" aria-label=${`Temperatuur ${x.naam.toLowerCase()}`} step=${x.st.attributes.step}
          min=${x.st.attributes.min} max=${x.st.attributes.max} .value=${OFF.includes(x.st.state) ? "" : String(Number(x.st.state))}
          @change=${(e) => this._zetGraden(x.id, e.target)}>°C</span></label>`)}</div>${rij.map((x) => this._note(x.id))}`;
  }
  async _zetGraden(id, veld) {
    const { min, max } = this._st(id).attributes, w = veld.valueAsNumber, oud = String(Number(this._st(id).state));
    if (!(w >= min && w <= max)) { veld.value = oud; this._flash(id, `Kies een temperatuur van ${min} tot ${max} graden.`); return; }
    if (!await this._call(id, "number", "set_value", { value: w })) veld.value = oud;
  }

  /** Kleur en patroon van een stuk tijdlijn. Uit is altijd een lijn in plaats van een vlak, dus ook zonder kleur te zien. */
  _vak(stand, reden, kleur, neg) {
    if (reden === "inkoop_negatief") return { bg: neg.buy, uitleg: "inkoop" };
    if (stand === "beperkt") return { bg: neg.sellBar, uitleg: "verkoop" };
    if (stand === "uit" || stand === "lager") return { bg: reden === "rood" ? kleur.d2 : kleur.n, dun: true, uitleg: reden === "rood" ? "rood" : "wacht" };
    if (["groen", "nacht", "zon", "bezig", "afmaken", "inhalen"].includes(reden)) return { bg: kleur.g2, uitleg: "groen" };
    return { bg: kleur.n, uitleg: "gewoon" };
  }

  /** De stukken tijdlijn vanaf nu; leeg als er niets op komst is (panelen en batterij). */
  _delen(verloop) {
    const nu = Date.now();
    const deel = (verloop || []).map(([v, t, stand, reden]) => ({ v: Math.max(ms(v), nu), t: ms(t), stand, reden })).filter((d) => d.t > nu);
    return deel.some((d) => d.stand !== "normaal") ? deel : [];
  }

  /** Uitleg bij de tijdlijnen: alleen wat er nu op een van de kaarten te zien is. */
  _legenda(apps, kleur, neg) {
    const gezien = new Map();
    for (const a of apps) {
      const st = this._st(a.status);
      if (!st || st.state === "staat_uit") continue;
      for (const d of this._delen(st.attributes.verloop)) { const k = this._vak(d.stand, d.reden, kleur, neg); gezien.set(k.uitleg, k); }
    }
    const rij = Object.keys(UITLEG).filter((u) => gezien.has(u));
    const paar = gezien.has("inkoop") && gezien.has("verkoop");   // die twee onder elkaar
    return !rij.length ? nothing : html`<div class="meet"><div class="legend kol lang">${rij.map((u) => sleutel(html`<i class=${gezien.get(u).dun ? "dun" : ""}
      style="background:${gezien.get(u).bg}"></i>`, UITLEG[u], paar ? { inkoop: "regel3", verkoop: "regel4" }[u] : ""))}</div></div>`;
  }

  _tijdlijn(verloop, kleur, neg) {
    const f = timeFmt(this.hass), deel = this._delen(verloop);
    if (!deel.length) return nothing;
    const s = Date.now(), e = deel[deel.length - 1].t, pct = (t) => (t - s) / (e - s) * 100;
    const merk = [];
    for (let t = Math.ceil(s / 3600000) * 3600000; t < e; t += 3600000) if (f.hour(t) % 6 === 0) merk.push(t);
    const eind = (t) => (f.hm(t) === "00:00" ? "24:00" : f.hm(t));
    return html`<div class="lijn" role="img" aria-label=${deel.map((d) => `${f.hm(d.v)} tot ${eind(d.t)} ${STAND[d.stand]}`).join(", ")}>
      <div class="baan">${deel.map((d) => {
        const k = this._vak(d.stand, d.reden, kleur, neg);
        return html`<i class=${k.dun ? "dun" : ""} title=${`${f.hm(d.v)}–${eind(d.t)} ${STAND[d.stand].toLowerCase()}`}
          style="left:${pct(d.v)}%;width:${pct(d.t) - pct(d.v)}%;background:${k.bg}"></i>`;
      })}</div>
      <div class="uren"><span style="left:0" class="eerst">Nu</span>${merk.filter((t) => pct(t) > 7 && pct(t) < 96).map((t) => html`<span
        style="left:${pct(t)}%">${f.hour(t) === 0 ? f.wd(t) : f.hm(t)}</span>`)}</div>
    </div>`;
  }

  // ---------- resultaat en geschiedenis ----------
  _vandaag = new Map();                    // verbruik van vandaag per energiemeter: {t, v}
  /** Een energiemeter telt door; op de kaart staat wat er vandaag bij kwam. Elke vijf minuten opnieuw. */
  _haalVandaag() {
    for (const m of (this._config?.apparaten || []).flatMap((a) => a.metingen || [])) {
      if (!m.uitgang || !this.hass?.states[m.id] || soortMeting(this.hass, m).type !== "kWh") continue;
      const oud = this._vandaag.get(m.id);
      if (oud && Date.now() - oud.t < 300000) continue;
      this._vandaag.set(m.id, { t: Date.now(), v: oud?.v ?? null });
      verbruikVandaag(this.hass, m.id).then((v) => { this._vandaag.set(m.id, { t: Date.now(), v }); this.requestUpdate(); }).catch(() => { /* straks weer */ });
    }
  }
  async _open(a, uren = 24) {
    // bij een andere periode blijft de oude grafiek staan tot de nieuwe binnen is
    const h = { id: a.id, uren, data: this._hist?.id === a.id ? this._hist.data : null, hv: null };
    this._hist = h;
    const data = await laadHistorie(this.hass, a, uren);
    if (this._hist?.id === a.id && this._hist.uren === uren) this._hist = { ...this._hist, data, hv: null };
  }
  /** Naam en kleur van een stand van toen. Zonder reden: geschiedenis van een oude proefversie. */
  _toen(a, stand, reden, kleur, neg) {
    if (OFF.includes(stand)) return null;
    if (stand === "staat_uit") return { naam: STAND.staat_uit, bg: kleur.n, dun: true };
    if (a.soort === "vaatwasser") {
      if (stand === "aan") return { naam: "Bezig", bg: kleur.g2, tel: true };
      return !reden ? { naam: "Niet bezig", bg: kleur.n, dun: true } : reden in VAAT && reden !== "onbekend" ? { naam: "Klaargezet", bg: kleur.n }
        : { naam: reden === "onbekend" ? VAAT.onbekend : "Niet klaargezet", bg: kleur.n, dun: true };
    }
    const weet = reden || (stand === "hoger" ? "groen" : stand === "lager" || (stand === "uit" && a.wanneer === "behalve_rood") ? "rood" : "");
    const naam = a.soort === "seintje" ? (stand === "aan" ? "Goed moment" : "Wacht") : a.soort === "warmte" && a.doel_groen
      ? { hoger: { afmaken: "In één keer door", inhalen: "Haalt in" }[weet] || "Bij groen", lager: "Bij rood", normaal: "Normaal" }[stand] : stand === "aan" && weet === "groen" ? "Aan bij groen" : STAND[stand];
    return { naam: naam || stand, ...this._vak(stand, weet, kleur, neg) };
  }
  /** De thuisbatterij als apparaat voor het historievenster: vermogen, laadniveau en het plan van toen. */
  _accuApp() {
    const c = this._config;
    return { id: "thuisbatterij", naam: "Thuisbatterij", soort: "thuisbatterij", status: c.accu, zonderReden: true, metingen: [
      { id: c.accu_vermogen, naam: "Ontladen en laden", uitgang: true, twee: { op: { naam: "Ontladen", som: "Ontladen", kleur: BATT_DISCHARGE }, neer: { naam: "Laden", som: "Geladen", kleur: BATT_CHARGE } } },
      { id: c.accu_niveau, naam: "Laadniveau", uitgang: true }].filter((m) => m.id) };
  }
  _geschiedenis(apps, kleur, neg) {
    const h = this._hist, accu = h?.id === "thuisbatterij", a = h && (accu ? this._accuApp() : apps.find((x) => x.id === h.id));
    return !a ? nothing : historieVenster(this.hass, a, h, { ...(accu ? { bandnaam: "Het plan", alleenNaam: true } : {}),
      soort: (stand, reden) => (accu ? (PLAN[stand] ? { naam: PLAN[stand][0], bg: stand === "bewaren" ? kleur.n : this._accuKleur(stand), dun: stand === "bewaren" } : null) : this._toen(a, stand, reden, kleur, neg)), kies: (uren) => this._open(a, uren),
      wijs: (hv) => { if (this._hist) this._hist = { ...this._hist, hv }; }, sluit: () => { this._hist = null; },
    });
  }

  /** Vaatwasser met de knop: "Zet klaar", en terugdraaien zolang hij niet begonnen is. */
  _klaarzetten(a, d) {
    const st = this._st(a.klaargezet);
    if (!st || OFF.includes(st.state) || d.reden === "bezig") return nothing;
    const aan = st.state === "on", vraag = !aan && (d.keuzes || []).find((k) => k.wat === "klaar")?.zeker;
    if (vraag && this._vraagt === a.id) {
      return html`<p class="waarom">${vraag}</p><div class="btns">
        <button class="btn" @click=${() => { this._vraagt = null; this._call(a.klaargezet, "switch", "turn_on"); }}><ha-icon icon="mdi:check"></ha-icon>Ja, zet klaar</button>
        <button class="btn quiet" @click=${() => { this._vraagt = null; }}>Nee</button></div>`;
    }
    return html`<div class="btns"><button class="btn ${aan ? "quiet" : ""}" @click=${() => { if (vraag) this._vraagt = a.id; else this._call(a.klaargezet, "switch", aan ? "turn_off" : "turn_on"); }}>
      <ha-icon icon=${aan ? "mdi:close" : "mdi:check"}></ha-icon>${aan ? "Toch niet" : "Zet klaar"}</button></div>${this._note(a.klaargezet)}`;
  }

  // ---------- een apparaat ----------
  _apparaat(a, kleur, neg) {
    const st = this._st(a.status);
    if (!st) return nothing;
    const d = st.attributes, stand = st.state, slim = stand !== "staat_uit", kijkt = this._on(a.meekijken);
    const hand = this._st(a.nu_aan), handAan = hand?.state === "on";
    const vak = this._vak(stand, d.reden, kleur, neg), uitkomst = resultaatNu(this.hass, a, this._vandaag);
    const actief = ["groen", "nacht", "zon", "rood", "inkoop_negatief", "verkoop_negatief", "bezig", "afmaken", "inhalen"].includes(d.reden);
    const c = !slim || !actief ? "" : stand === "beperkt" ? neg.sell : vak.bg;
    return html`<section class="box app ${slim ? "" : "stil"}">
      <div class="kop klik" role="button" tabindex="0" aria-label=${`Geschiedenis van ${a.naam}`} @click=${() => this._open(a)}
        @keydown=${(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); this._open(a); } }}>
        <span class="rond" style=${c ? `background:${c};color:${stand === "beperkt" ? neg.sellText : d.reden === "inkoop_negatief" ? neg.buyText : "#fff"}` : ""}>
          <ha-icon icon=${ICONS[a.soort]}></ha-icon></span>
        <span class="naam"><h2>${a.naam}</h2>
          <span class="stand">${kijkt && slim ? "Zou nu: " : ""}${a.soort === "vaatwasser" && slim ? (VAAT[d.reden] || "Niet klaargezet") : a.soort === "seintje" ? (stand === "aan" ? "Goed moment" : slim ? "Wacht" : STAND[stand]) : (slim && d.doel !== null && d.doel !== undefined) ? `${this._verschil(a) && d.doel > 0 ? "+" : ""}${String(d.doel).replace(".", ",").replace("-", "−")} °C` : STAND[stand] || "Even wachten"}${
            uitkomst ? html`<span class="sub"> · ${uitkomst}</span>` : nothing}</span></span>
        ${kijkt && slim ? html`<span class="tag"><ha-icon icon="mdi:eye-outline"></ha-icon>Kijkt mee</span>` : nothing}
        <ha-icon class="meer" icon="mdi:chart-line"></ha-icon>
      </div>
      <p class="waarom">${d.tekst}</p>
      ${d.fout ? html`<div class="alert warn"><ha-icon icon="mdi:alert-outline"></ha-icon><span>${d.fout}. We proberen het elke minuut opnieuw.</span></div>` : nothing}
      ${d.anders_gezet ? html`<div class="alert warn"><ha-icon icon="mdi:hand-back-right-outline"></ha-icon><span>Met de hand anders gezet. Dat blijft zo tot de volgende wissel.</span></div>` : nothing}
      ${slim ? this._tijdlijn(d.verloop, kleur, neg) : nothing}
      <div class="bedien">
        ${this._check(a.aan, "Slim regelen")}
        ${slim ? this._graden(a, kleur) : nothing}
        ${slim ? this._uren(a.uren) : nothing}
        ${slim ? this._keuze(a.klaar_om, "Elke ochtend klaar om", (o) => (o === "niet" ? "Niet nodig" : o)) : nothing}
      </div>
      ${VERBRUIKERS.includes(a.soort) && hand && !OFF.includes(hand.state) && (handAan || stand === "uit") ? html`<div class="btns">
        <button class="btn ${handAan ? "quiet" : ""}" @click=${() => this._call(a.nu_aan, "switch", handAan ? "turn_off" : "turn_on")}>
          <ha-icon icon=${handAan ? "mdi:auto-mode" : "mdi:power"}></ha-icon>${handAan ? "Weer slim regelen" : "Nu toch aan"}</button></div>${this._note(a.nu_aan)}` : nothing}
      ${!handAan && (d.keuzes || []).some((k) => k.wat === "automatisch") ? html`<div class="btns">
        <button class="btn quiet" @click=${async () => { try { await this.hass.callWS({ type: "mijnslimhuis/regel/doe", regel: a.id, wat: "automatisch" }); } catch (e) { this._flash(a.status, `Lukt niet: ${e?.message || e}`); } }}>
          <ha-icon icon="mdi:auto-mode"></ha-icon>Weer slim regelen</button></div>${this._note(a.status)}` : nothing}
      ${slim ? this._klaarzetten(a, d) : nothing}
      ${a.nu_starten && slim && (["wacht", "geen_prijs", "remote_opnieuw", "overgeslagen", "niet_klaargezet"].includes(d.reden) || (kijkt && d.reden === "groen")) ? html`<div class="btns">
        <button class="btn" @click=${() => this._call(a.nu_starten, "button", "press")}><ha-icon icon="mdi:play"></ha-icon>Nu starten</button></div>${this._note(a.nu_starten)}` : nothing}
      ${this._admin ? html`<div class="part ${this._hid}">
        ${this._check(a.meekijken, "Alleen meekijken", "Vinkje uit: vanaf nu wordt er echt geschakeld.")}
        <div class="field"><span class="grow">Gekoppeld aan<div class="hint">${d.koppeling}</div></span>
          <button class="btn quiet" @click=${async () => { if (await this._call(a.testen, "button", "press")) this._flash(a.testen, a.soort === "seintje" ? "Proefbericht verstuurd." : a.soort === "vaatwasser" ? "Kijk bij Wat er gebeurde. Er is niets gestart." : "Over een minuut gaat het vanzelf terug."); }}>
            <ha-icon icon="mdi:play-circle-outline"></ha-icon>Testen</button></div>${this._note(a.testen)}
      </div>` : nothing}
    </section>`;
  }

  // ---------- thuisbatterij: alleen meekijken ----------
  _accuDelen(verloop) {
    const nu = Date.now();
    return (verloop || []).map(([v, t, stand, pct]) => ({ v: Math.max(ms(v), nu), t: ms(t), stand, pct })).filter((d) => d.t > nu);
  }
  _accuKleur(stand) { return { laden: BATT_CHARGE, huis: BATT_DISCHARGE, zelf: SUN }[stand] || "var(--msh-leeg)"; }
  /** Tijdbalk met het plan, en erboven de verwachte zon per uur. */
  _accuBalk(deel, zon) {
    if (!deel.length) return nothing;
    const f = timeFmt(this.hass), nu = Date.now(), e = deel[deel.length - 1].t, pct = (t) => (t - nu) / (e - nu) * 100, merk = [];
    for (let t = Math.ceil(nu / 3600000) * 3600000; t < e; t += 3600000) if (f.hour(t) % 6 === 0) merk.push(t);
    const uren = (zon || []).map(([v, k]) => [ms(v), k]).filter(([v]) => v + 3600000 > nu && v < e), hoog = Math.max(1, ...uren.map(([, k]) => k));
    return html`<div class="lijn" aria-hidden="true">
      ${uren.length ? html`<div class="zon">${uren.map(([v, k]) => html`<i style="left:${pct(Math.max(v, nu))}%;width:${pct(v + 3600000) - pct(Math.max(v, nu))}%;height:${k / hoog * 100}%"></i>`)}</div>` : nothing}
      <div class="baan">${deel.map((d) => html`<i class=${["bewaren", "leeg"].includes(d.stand) ? "dun" : ""}
        style="left:${pct(d.v)}%;width:${pct(d.t) - pct(d.v)}%;background:${this._accuKleur(d.stand)}"></i>`)}</div>
      <div class="uren"><span style="left:0" class="eerst">Nu</span>${merk.filter((t) => pct(t) > 7 && pct(t) < 96).map((t) => html`<span
        style="left:${pct(t)}%">${f.hour(t) === 0 ? f.wd(t) : f.hm(t)}</span>`)}</div></div>`;
  }
  /** Waar gaat de verwachte zon heen? Tot de Zon-drempel van Systeem is hij voor het huis, daarboven voor de batterij.
      De getallen gaan alleen over de uren die erbij staan. */
  _accuZon(a, deel, kwh) {
    const f = timeFmt(this.hass), rond = (x) => Math.round(x * 10) / 10, stuk = [];
    let zon = 0, over = 0;
    for (const [v, k, o] of a.zonuren || []) {
      const b = Math.max(ms(v), Date.now()), e = Math.floor(ms(v) / 3600000) * 3600000 + 3600000;
      if (e <= b) continue;
      zon += k; over += o || 0;
      if (stuk.length && stuk[stuk.length - 1][1] === ms(v)) stuk[stuk.length - 1][1] = e; else stuk.push([b, e]);
    }
    zon = rond(zon); over = rond(over);
    const tijd = (b, e) => `${f.hm(b)} tot ${f.hm(e)}`, uit = [], grens = `boven jouw Zon-drempel van ${a.zon_drempel}\u00a0W`;
    if (stuk.length) {
      uit.push(`Van ${stuk.map(([b, e]) => tijd(b, e)).join(" en van ")} komt er ongeveer ${kwh(zon)} zon. ${over > 0 ? `Je huis gebruikt daarvan ${kwh(rond(zon - over))} (jouw Zon-drempel van ${a.zon_drempel}\u00a0W), ${kwh(over)} is voor de batterij` : "Dat is voor je huis"}.`);
    } else uit.push(`De zon komt niet ${grens}${a.zon_accu > 0 ? "" : " en is voor je huis"}.`);
    // eerst vol geladen en dan toch zon erbij: dat past omdat het huis er tussendoor stroom uit haalt
    const vol = deel.findIndex((d) => d.stand === "laden"), eerst = vol >= 0 && stuk.length && deel.slice(vol).find((d) => d.stand === "huis" && d.v < stuk[0][0]);
    if (a.zon_verkoop > 0) uit.push(`${kwh(a.zon_verkoop)} past er niet meer bij en verkoop je.`);
    else if (over > 0 && eerst) uit.push(`Dat past erbij, want van ${tijd(eerst.v, eerst.t)} draait je huis op de batterij.`);
    if (stuk.length) uit.push("De zon buiten die uren gaat ook naar je huis.");
    return uit.join(" ");
  }
  /** Het plan in gewone zinnen. Een korte pauze (tot anderhalf uur) laten we uit de lijst, die staat wel in de balk. */
  _accuLijst(deel) {
    const f = timeFmt(this.hass), eind = (t) => (f.hm(t) === "00:00" ? "24:00" : f.hm(t)), uit = [];
    for (const d of deel) {
      const vorig = uit[uit.length - 1];
      if (vorig?.stand === d.stand) { vorig.t = d.t; vorig.pct = d.pct; } else if (uit.length && ["bewaren", "leeg"].includes(d.stand) && d.t - d.v <= 5400000 && d !== deel[deel.length - 1]) vorig.t = d.t; else uit.push({ ...d });
    }
    return html`<div class="plan">${uit.map((d, i) => html`<div class="stuk"><i class=${["bewaren", "leeg"].includes(d.stand) ? "leeg" : ""} style="background:${this._accuKleur(d.stand)}"></i>
      <span class="tijd">${i === 0 ? `Tot ${eind(d.t)}` : `${f.hm(d.v)}–${eind(d.t)}`}</span><span class="grow">${PLAN[d.stand][0]}<div class="hint">${PLAN[d.stand][1]}${d.stand === "laden" ? `, tot ${d.pct}%` : ""}</div></span></div>`)}</div>`;
  }
  _accuVeld(id, i) {
    const st = this._st(id);
    if (!st) return nothing;
    const { min, max, step, unit_of_measurement: eenheid } = st.attributes;
    return html`<div class="field"><span class="grow">${ACCU_VELD[i]}${i === 0 ? html`<div class="hint">0 = zoals in Energie</div>` : i === 6 ? html`<div class="hint">Huis en batterijen samen. De batterijen laden langzamer als het huis veel vraagt. Dit geldt tot bekend is op welke fase elke batterij zit; dan telt de zekering per fase en verdwijnt dit veld. Kies daarvoor <b>Snelheid meten</b>.</div>` : nothing}${this._note(id)}</span>
      <span class="gr"><input type="number" inputmode="decimal" aria-label=${ACCU_VELD[i]} min=${min} max=${max} step=${step} .value=${OFF.includes(st.state) ? "" : String(Number(st.state))}
        @change=${(e) => this._zetAccu(id, e.target)}>${eenheid}</span></div>`;
  }
  async _zetAccu(id, veld) {
    const { min, max } = this._st(id).attributes, w = veld.valueAsNumber, oud = String(Number(this._st(id).state));
    if (!(w >= min && w <= max)) { veld.value = oud; this._flash(id, `Kies een getal van ${min} tot ${max}.`); return; }
    if (!await this._call(id, "number", "set_value", { value: w })) veld.value = oud;
  }
  async _accuDoe(wat) {
    const id = this._config.accu_regelt;
    this._accuBezig = true; this.requestUpdate();
    try {
      const { automatiseringen } = await this.hass.callWS({ type: "mijnslimhuis/batterij", wat });
      this._accuVraag = wat === "bekijk" ? automatiseringen : null;
    } catch (e) { this._accuVraag = null; this._flash(id, `Lukt niet: ${e?.message || e}`); }
    this._accuBezig = false; this.requestUpdate();
  }
  /** Wat de batterijen nu samen doen, uit de meting: [kop, uitleg, kleur]. */
  _accuNu(d) {
    const w = (d.batterijen || []).reduce((s, b) => s + (b.bereikbaar ? b.vermogen || 0 : 0), 0);
    if (w > 15) return ["Ontladen", `Je huis krijgt nu ${Math.round(w)} W uit de batterij${d.duur ? ", want stroom is duur" : ""}.`, "huis"];
    if (w < -15 && d.mag === "laden") return ["Laden met goedkope stroom", `Er gaat nu ${Math.round(-w)} W in. Je huis gebruikt het straks, als stroom duurder is.`, "laden"];
    if (w < -15) return ["Laden met zon", `Er is nu ${Math.round(-w)} W zon over. ${d.mag === "bewaren" ? "Je huis gebruikt het straks, als stroom duurder is." : "Vraagt je huis meer dan de zon geeft, dan gaat de batterij ontladen."}`, "zelf"];
    if (d.mag === "bewaren") return ["Bewaren", "Straks is stroom duurder. Dan gebruikt je huis de batterij.", ""];
    return ["Staat klaar", "Er is nu geen zon over en de batterij hoeft niet te helpen.", ""];
  }
  /** Voor de beheerder: techniek, overnemen of teruggeven en de instellingen. Dichtgeklapt zolang alles gewoon loopt. */
  _accuBeheer(st) {
    const c = this._config, id = c.accu_regelt, d = st?.attributes || {}, vraag = this._accuVraag, marstek = (d.batterijen || []).some((b) => b.merk), aan = st && !["uit", "anders"].includes(st.state);
    const deel = (naam, s) => (s ? `${naam} ${s.helling} W per seconde${s.wacht >= 1 ? `, na ${Math.round(s.wacht)} s` : ""}` : `${naam} niet gemeten`);
    return html`<details class="part ${this._hid}" ?open=${!aan}><summary>Beheer van de batterij</summary>
      ${(d.batterijen || []).map((b) => html`<div class="field"><span class="grow">${b.naam}${b.fase ? ` op ${b.fase}` : ""}
        <div class="hint">${b.snelheid ? `Snelheid: ${deel("laden", b.snelheid.laden)}; ${deel("ontladen", b.snelheid.ontladen)}` : "Snelheid nog niet gemeten"}${b.merk ? html`<br>Via het kastje op de RS485-poort` : nothing}</div></span></div>`)}
      ${(c.accu_instellingen || []).map((x, i) => ((st ? i < 5 || (i === 6 && d.per_fase) : i > 5) ? nothing : this._accuVeld(x, i)))}
      ${!st ? nothing : vraag ? html`<p class="waarom">${vraag.length ? html`Deze automatiseringen gaan uit, zodat er maar één regelt: <b>${vraag.map((a) => a.naam).join(", ")}</b>. Bij teruggeven gaan ze weer aan.`
        : "Er zijn geen automatiseringen gevonden die deze batterijen aansturen."} ${marstek ? "Zet eerst in de Marstek-app de AI-functie uit en kies zelfverbruik." : "Regelt de app van de batterij ook, zet dat dan daar uit."}</p>
        <div class="btns"><button class="btn" ?disabled=${this._accuBezig} @click=${() => this._accuDoe("overnemen")}><ha-icon icon="mdi:check"></ha-icon>Ja, neem over</button>
          <button class="btn quiet" @click=${() => { this._accuVraag = null; this.requestUpdate(); }}>Nee</button></div>`
      : html`<div class="btns">${aan ? nothing : html`<button class="btn" ?disabled=${this._accuBezig} @click=${() => this._accuDoe("bekijk")}><ha-icon icon="mdi:auto-mode"></ha-icon>Regelen overnemen</button>`}
          ${st.state === "regelt" ? html`<button class="btn quiet" ?disabled=${this._accuBezig} @click=${() => this._accuDoe("snelheid")}><ha-icon icon="mdi:speedometer"></ha-icon>Snelheid meten</button>` : nothing}
          ${aan || (d.uitgezet || []).length ? html`<button class="btn quiet" ?disabled=${this._accuBezig} @click=${() => this._accuDoe("teruggeven")}><ha-icon icon="mdi:undo"></ha-icon>Teruggeven</button>` : nothing}</div>
          ${(d.uitgezet || []).length ? html`<p class="hint">Teruggeven zet Mijn Slim Huis uit en deze ${d.uitgezet.length} eigen automatiseringen weer aan: ${d.uitgezet.join(", ")}.</p>` : nothing}
          ${marstek && aan ? html`<p class="hint">Na teruggeven regelt de Marstek weer zelf. Gebruikte je de AI-functie van Marstek, zet die dan weer aan in de Marstek-app.</p>` : nothing}`}
      ${this._note(id)}</details>`;
  }
  _accu() {
    const c = this._config, ok = (e) => (e && !OFF.includes(e.state) ? e : null), st = ok(this._st(c.accu)), regelt = ok(this._st(c.accu_regelt));
    if (!st && !regelt) return nothing;
    const a = st?.attributes || {}, r = regelt?.attributes || {}, actief = regelt && !["uit", "anders"].includes(regelt.state), loopt = regelt?.state === "regelt" || regelt?.state === "accu_weg";
    const deel = this._accuDelen(a.verloop), accus = r.batterijen || [];
    const teksten = accus.length === 1 && accus[0].merk ? MARSTEK : REGELT, kwijt = teksten === MARSTEK && regelt.state === "accu_weg";
    const [kop, uitleg, wat] = kwijt ? ["Geen contact met de batterij", "Mijn Slim Huis kan de batterij nu niet regelen. Zodra er weer contact is, gaat het vanzelf verder.", ""] : loopt ? this._accuNu(r) : actief ? [...teksten[regelt.state], ""]
      : [st && st.state !== "onbekend" ? `Zou nu: ${PLAN[deel[0]?.stand || st.state][0].toLowerCase()}` : "Thuisbatterij", "Mijn Slim Huis stuurt de batterij nog niet aan.", ""];
    const mis = ["accu_weg", "anders"].includes(regelt?.state) ? teksten[regelt.state] : null;
    const euro = (x) => `€\u00a0${x.toFixed(2).replace(".", ",")}`, kwh = (x) => `${String(x).replace(".", ",")}\u00a0kWh`, vol = a.laadniveau ?? (accus.length === 1 ? accus[0].laadniveau : null);
    const doet = (b) => (!b.bereikbaar ? "niet bereikbaar" : Math.abs(b.vermogen) < 15 ? "staat stil" : `${b.vermogen > 0 ? "levert" : "laadt"} ${Math.abs(b.vermogen)} W`);
    const open = () => this._open(this._accuApp());
    return html`<section class="box app">
      <div class="kop klik" role="button" tabindex="0" aria-label="Geschiedenis van Thuisbatterij" @click=${open}
        @keydown=${(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } }}><span class="rond" style=${wat ? `background:${this._accuKleur(wat)};color:#fff` : ""}><ha-icon icon=${ICONS.batterij}></ha-icon></span>
        <span class="naam"><h2>Thuisbatterij</h2><span class="stand">${kop}</span></span>${vol == null ? nothing : html`<span class="vol">${Math.round(vol)}%</span>`}<ha-icon class="meer" icon="mdi:chart-line"></ha-icon></div>
      <p class="waarom">${uitleg}</p>
      ${mis ? html`<div class="alert warn"><ha-icon icon="mdi:alert-outline"></ha-icon><span><b>${mis[0]}.</b> ${mis[1]}</span></div>` : nothing}
      ${accus.length > 1 ? html`<div class="accus">${accus.map((b) => html`<div><span class="grow">${b.naam}</span><span class="doet">${doet(b)}</span><span class="niveau"><i style="width:${b.laadniveau ?? 0}%"></i></span><b>${b.laadniveau ?? "?"}%</b></div>`)}</div>` : nothing}
      ${!st || kwijt ? nothing : html`<div class="part"><h3>Het plan</h3>${deel.length ? html`${this._accuBalk(deel, a.zonuren)}${this._accuLijst(deel)}
        ${a.zon > 0 ? html`<p class="waarom">Zon die over is, gaat er altijd in, tot de batterij vol is.</p>` : nothing}
        <p class="waarom">${a.uit_net > 0 ? `Goedkoop laden (${kwh(a.uit_net)}) scheelt je ongeveer ${euro(a.voordeel)}.` : `Dit scheelt je ongeveer ${euro(a.voordeel)}.`}</p>`
        : html`<p class="waarom">${a.gemist_ct > 0 ? html`<b>Laadt niet uit het net: dat levert nu maar ${a.gemist_ct}\u00a0ct op.</b> Vanaf ${a.minstens_ct}\u00a0ct doet hij het wel.${a.morgen_bekend ? "" : " Zodra de prijzen van morgen er zijn (rond 13:00), rekent hij opnieuw."} Zon die over is, gaat er gewoon in.` : a.tot ? "Stroom is de komende uren bijna overal even duur, dus extra laden loont niet. De batterij bewaart zon die over is en helpt je huis." : a.tekst}</p>`}
        ${a.zon > 0 ? html`<div class="stuk zonnig"><i style="background:${SUN}"></i><span class="grow">Zon (schatting): ongeveer ${kwh(a.zon)}<div class="hint">${this._accuZon(a, deel, kwh)}</div></span></div>` : nothing}
        ${a.tot ? html`<p class="hint">Verbruik van je huis: ongeveer ${kwh(a.verbruik)}. Zon en verbruik zijn schattingen tot ${timeFmt(this.hass).when(ms(a.tot)).replace("-", "\u2011").replace(" ", "\u00a0")}.</p>` : nothing}</div>`}
      ${this._admin ? this._accuBeheer(regelt) : nothing}
    </section>`;
  }

  // ---------- onderaan ----------
  _logboek() {
    const f = timeFmt(this.hass), log = this._st(this._config.log)?.attributes.log || [];
    const icoon = { fout: "mdi:alert-outline", meekijken: "mdi:eye-outline", test: "mdi:play-circle-outline", echt: "mdi:check" };
    return html`<section class="box"><h2>Wat er gebeurde</h2>
      ${log.length ? html`<div class="list">${log.slice(0, this._meer ? 60 : KORT).map((x) => html`<div class="item">
          <ha-icon icon=${icoon[x.soort] || icoon.echt}></ha-icon><span class="grow"><span><b>${x.naam}</b> ${x.tekst}</span></span>
          <span class="val">${f.when(ms(x.t))}</span></div>`)}</div>
        ${log.length > KORT ? html`<div class="btns"><button class="btn quiet" @click=${() => { this._meer = !this._meer; }}>
          <ha-icon icon=${this._meer ? "mdi:chevron-up" : "mdi:chevron-down"}></ha-icon>${this._meer ? "Minder" : "Meer"}</button></div>` : nothing}`
      : html`<p class="waarom">Nog niets.</p>`}</section>`;
  }

  _beheer() {
    const c = this._config, alsof = this._st(c.alsof), tot = ms(alsof?.attributes.tot);
    return html`<section class="box ${this._hid}"><h2>Beheer</h2>
      ${this._check(c.aan, "Slimme regels", "Vinkje uit: alles gaat terug naar gewoon en er wordt niets meer geschakeld.")}
      ${this._keuze(c.alsof, "Doe een kwartier alsof", (o) => ALSOF[o] || o)}
      ${tot ? html`<p class="hint">Doet alsof tot ${timeFmt(this.hass).hm(tot)}. Apparaten die niet op meekijken staan schakelen echt.</p>` : nothing}
      <div class="btns"><button class="btn" @click=${() => navigate(c.koppelen_url)}><ha-icon icon="mdi:link-variant-plus"></ha-icon>Apparaten koppelen</button></div>
    </section>`;
  }

  render() {
    if (!this.hass || !this._config) return nothing;
    const c = this._config, apps = c.apparaten || [], donker = !!this.hass.themes?.darkMode, cb = this._on(c.colourblind);
    const kleur = levelColours(donker, cb), neg = negColours(donker, cb);
    const inOntwikkeling = html`<span class="tag">In ontwikkeling</span>`;
    if (!apps.length) {
      return html`<div class="page smal"><section class="box"><div class="head"><h2>Slimme regels</h2>${inOntwikkeling}</div>
        <p class="waarom">Er is nog niets gekoppeld. Klanten zien dit dashboard pas als er een apparaat gekoppeld is.</p>
        <p class="waarom">Tik op de knop en kies daar <b>Slim apparaat toevoegen</b>. Een nieuw apparaat kijkt eerst alleen mee.</p>
        <div class="btns"><button class="btn" @click=${() => navigate(c.koppelen_url)}><ha-icon icon="mdi:link-variant-plus"></ha-icon>Apparaat koppelen</button></div></section>${this._accu()}${this._geschiedenis(apps, kleur, neg)}</div>`;
    }
    const nu = this._st(c.log)?.state, [icoon, tekst] = NU[nu] || NU.geen_prijs;
    const nk = { groen: kleur.g2, rood: kleur.d2, verkoop_onder_nul: neg.sell, inkoop_onder_nul: neg.buy }[nu];
    const nt = { verkoop_onder_nul: neg.sellText, inkoop_onder_nul: neg.buyText }[nu] || "#fff";
    const uit = this._st(c.aan) && !this._on(c.aan), accu = this._accu();
    return html`<div class="page">
      <div class="nu" style=${nk ? `background:${nk};color:${nt}` : ""}><ha-icon icon=${icoon}></ha-icon><b>${tekst}</b><span class="rek"></span>${inOntwikkeling}</div>
      ${uit ? html`<div class="alert warn"><ha-icon icon="mdi:pause-circle-outline"></ha-icon><span>Slimme regels staan uit. Alles staat gewoon.</span></div>` : nothing}
      ${this._legenda(apps, kleur, neg)}
      <div class="apps">${apps.map((a) => this._apparaat(a, kleur, neg))}</div>
      ${accu === nothing ? nothing : html`<div class="apps">${accu}</div>`}
      <div class="onder">${this._logboek()}${this._admin ? this._beheer() : nothing}</div>
      ${this._geschiedenis(apps, kleur, neg)}
    </div>`;
  }

  static styles = [baseStyles, historieStyles, css`
    .smal { max-width: 620px; }
    .nu { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; border-radius: 12px; padding: 14px 18px; font-size: 18px; background: var(--msh-card);
      border: 1px solid var(--msh-line); }
    .nu b { font-weight: 500; } .nu > ha-icon { color: inherit; --mdc-icon-size: 24px; } .rek { flex: 1; }
    .apps { display: grid; grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); gap: 16px; align-items: start; }
    .onder { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 16px; align-items: start; }
    .kop { display: flex; align-items: center; gap: 12px; }
    .klik { cursor: pointer; border-radius: 10px; margin: -8px; padding: 8px; } .klik:hover { background: var(--msh-field); }
    .klik:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); } .meer { opacity: .7; }
    .rond { width: 44px; height: 44px; border-radius: 50%; flex: none; display: grid; place-items: center; background: var(--msh-field); color: var(--secondary-text-color); }
    .rond ha-icon { color: inherit; --mdc-icon-size: 24px; }
    .naam { flex: 1; } .naam h2 { font-size: 14px; color: var(--secondary-text-color); }
    .stand { font-size: 20px; line-height: 1.25; font-weight: 500; }
    .tag { font-size: 12px; padding: 3px 9px; border-radius: 10px; white-space: nowrap; border: 1px solid currentColor; display: inline-flex; align-items: center; gap: 5px; }
    .kop .tag { color: var(--secondary-text-color); } .tag ha-icon { --mdc-icon-size: 15px; color: inherit; }
    .waarom { font-size: 14px; line-height: 1.45; margin: 12px 0 0; } .waarom b { font-weight: 500; }
    .app .alert { margin-top: 12px; } .stil .waarom, .stil .stand { color: var(--secondary-text-color); }
    .lijn { margin: 14px 0 6px; }
    .baan { position: relative; height: 18px; }
    .baan i { position: absolute; top: 0; bottom: 0; border-radius: 3px; box-shadow: inset -1px 0 0 var(--msh-card); }
    .baan i.dun { top: 7px; bottom: 7px; }
    .uren { position: relative; height: 16px; margin-top: 3px; font-size: 11px; color: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
    .uren span { position: absolute; transform: translateX(-50%); white-space: nowrap; } .uren .eerst { transform: none; }
    .legend { padding: 0 4px; }
    .box.app { --msh-leeg: rgba(127, 127, 127, .4); }
    .vol { font-size: 26px; font-weight: 500; font-variant-numeric: tabular-nums; }
    .accus { margin-top: 12px; display: grid; gap: 8px; font-size: 14px; } .accus > div { display: flex; align-items: center; gap: 10px; }
    .accus .doet { color: var(--secondary-text-color); font-size: 13px; } .accus b { font-weight: 500; width: 40px; text-align: right; font-variant-numeric: tabular-nums; }
    .niveau { width: 64px; height: 8px; border-radius: 4px; background: var(--msh-field); overflow: hidden; } .niveau i { display: block; height: 100%; background: #4db6ac; }
    .zon { position: relative; height: 26px; margin-bottom: 3px; } .zon i { position: absolute; bottom: 0; min-height: 2px; background: #e3b341; box-shadow: inset -1px 0 0 var(--msh-card); border-radius: 2px 2px 0 0; }
    .zonnig { margin-top: 8px; align-items: flex-start; } .zonnig i { margin-top: 5px; }
    h3 { font-size: 15px; font-weight: 500; margin: 12px 0 0; }
    .plan { margin-top: 10px; } .stuk { display: flex; align-items: baseline; gap: 10px; padding: 5px 0; font-size: 14px; line-height: 1.35; }
    .stuk i { width: 10px; height: 10px; border-radius: 3px; flex: none; } .stuk i.leeg { height: 4px; transform: translateY(-3px); }
    .tijd { width: 92px; flex: none; color: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
    summary { cursor: pointer; font-size: 14px; padding: 12px 0; color: var(--secondary-text-color); } details .hint { margin: 8px 0 10px; }
    .bedien { margin-top: 6px; }
    .hid { background-image: linear-gradient(rgba(127, 127, 127, .2), rgba(127, 127, 127, .2)); }
    .part { margin: 14px 0 0; border-top: 1px solid var(--msh-line); }
    .part.hid { margin: 14px -10px 0; padding: 2px 10px; border-radius: 10px; border-top: 0; }
    ha-icon { --mdc-icon-size: 20px; color: var(--secondary-text-color); flex: none; }
    .btn ha-icon { color: inherit; }
    .ck, .field, .item { display: flex; align-items: center; gap: 12px; padding: 10px 0; border-bottom: 1px solid var(--msh-line); font-size: 14px; }
    .ck { align-items: flex-start; cursor: pointer; }
    .ck:last-child, .field:last-child, .item:last-child { border-bottom: 0; }
    .grow { flex: 1; } .ck .grow { padding-top: 1px; } .item b { font-weight: 500; }
    .item { align-items: flex-start; } .item .val { color: var(--secondary-text-color); font-variant-numeric: tabular-nums; white-space: nowrap; font-size: 12.5px; }
    .ck input { appearance: none; -webkit-appearance: none; flex: none; width: 22px; height: 22px; margin: 0; cursor: pointer;
      border: 2px solid var(--secondary-text-color); border-radius: 4px; display: grid; place-items: center; background: transparent; }
    .ck input:checked { background: var(--primary-color, #03a9f4); border-color: var(--primary-color, #03a9f4); }
    .ck input:checked::after { content: ""; width: 6px; height: 11px; border: solid #fff; border-width: 0 2.5px 2.5px 0; transform: translateY(-1px) rotate(45deg); }
    .ck input:focus-visible, select:focus-visible, .seg button:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); outline-offset: 2px; }
    .hint { font-size: 12.5px; color: var(--secondary-text-color); line-height: 1.4; overflow-wrap: anywhere; }
    .flash { color: var(--primary-color, #03a9f4); }
    .seg { display: inline-flex; background: var(--msh-field); border-radius: 8px; padding: 3px; gap: 2px; flex: none; }
    .seg button { font: inherit; font-size: 13px; min-width: 34px; padding: 6px 11px; border-radius: 6px; border: 0; background: transparent; color: var(--secondary-text-color); cursor: pointer; }
    .seg button.on { background: var(--msh-card); color: var(--primary-text-color); box-shadow: 0 1px 2px rgba(0, 0, 0, .25); }
    .graden { gap: 10px; } .graden label { flex: 1; min-width: 0; display: grid; gap: 6px; }
    .graden label > span:first-child { display: flex; align-items: center; gap: 6px; font-size: 13px; }
    .graden i { width: 10px; height: 10px; border-radius: 3px; }
    .gr { display: flex; align-items: center; gap: 4px; background: var(--msh-field); border-radius: 8px; padding: 0 10px 0 0; color: var(--secondary-text-color); }
    .gr input { font: inherit; font-size: 15px; width: 100%; min-width: 0; border: 0; background: transparent; color: var(--primary-text-color); padding: 9px 0 9px 10px; border-radius: 8px;
      appearance: textfield; -moz-appearance: textfield; }
    .gr .plus { font-weight: 400; font-size: 15px; color: var(--primary-text-color); padding-left: 10px; } .gr .plus + input { padding-left: 0; margin-left: -1px; }
    .field > .gr { width: 120px; flex: none; }
    .gr input::-webkit-inner-spin-button { display: none; } .gr input:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); }
    .selwrap { position: relative; flex: none; }
    .selwrap::after { content: ""; position: absolute; right: 12px; top: 50%; width: 6px; height: 6px; margin-top: -5px;
      border: solid var(--secondary-text-color); border-width: 0 1.5px 1.5px 0; transform: rotate(45deg); pointer-events: none; }
    select { appearance: none; -webkit-appearance: none; font: inherit; font-size: 14px; color: var(--primary-text-color);
      background: var(--msh-field); border: 0; border-radius: 8px; padding: 9px 32px 9px 12px; max-width: 210px; }
    select option { color: #000; }
    @container (max-width: 700px) {
      .page { padding: 12px 8px; gap: 12px; } .box { padding: 16px; }
      .apps, .onder { grid-template-columns: 1fr; gap: 12px; }
    }
  `];
}

if (!customElements.get("msh-regels-card")) {
  customElements.define("msh-regels-card", MshRegelsCard);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: "msh-regels-card", name: "Mijn Slim Huis: Slimme regels", description: "Dashboard Slimme regels van Mijn Slim Huis." });
}
