// Mijn Slim Huis: beheerpagina van de kiosk (alleen HA-admins). Links de keuzes, rechts het echte kioskscherm als
// voorbeeld. Elke keuze wordt meteen opgeslagen en is meteen te zien op de tablet (kiosk.py, msh-kiosk.js).
import { LitElement, html, nothing, css } from "./lit.js";
import { baseStyles, followConfig, timeFmt } from "./msh-common.js";
import { GELUIDEN, geluidUrl } from "./msh-geluid.js";
import "./msh-kiosk-card.js";
import "./msh-scherm.js";

const TILES = { prijs: ["Stroomprijs in één kleur", "mdi:traffic-light-outline"], nu: ["Nu: huis, net, zon en batterij", "mdi:lightning-bolt-outline"],
  regels: ["Slimme regels met tijden", "mdi:auto-mode"], apparaten: ["Grootverbruikers", "mdi:washing-machine"], verloop: ["Prijsverloop per kwartier", "mdi:chart-bar"],
  zon: ["Zon vandaag en morgen", "mdi:solar-power-variant-outline"], sensoren: ["Eigen sensoren", "mdi:gauge"] };
const SCREENS = { kiosk: "Kioskdashboard", start: "Start", prijzen: "Stroomprijzen" };

class MshKioskBeheerCard extends LitElement {
  static properties = { hass: { attribute: false }, _config: { state: true }, _k: { state: true }, _o: { state: true }, _msg: { state: true },
    _tall: { state: true }, _w: { state: true } };

  constructor() { super(); this._msg = {}; this._tall = false; this._w = 0; this._queue = Promise.resolve(); }
  setConfig(config) { this._config = config || {}; }
  getCardSize() { return 12; }
  connectedCallback() {
    super.connectedCallback();
    this._ro = new ResizeObserver(() => { const w = this.renderRoot.querySelector(".kader")?.parentElement.clientWidth || 0; if (w !== this._w) this._w = w; });
    this._ro.observe(this);
    this._poll = setInterval(() => this._look(), 10000);
  }
  /** Is het scherm van de tablet nu aan? */
  async _look() {
    if (!this._o?.wake_tablet || document.hidden) return;
    try { const { awake, wake_error, wake_result, sound_by, sound_may, sound_last, hold } = await this.hass.callWS({ type: "mijnslimhuis/kiosk/get" }); this._k = { ...this._k, awake, wake_error, wake_result, sound_by, sound_may, sound_last, hold }; } catch (e) { /* volgende keer */ }
  }
  disconnectedCallback() { super.disconnectedCallback(); this._ro.disconnect(); clearInterval(this._poll); }
  updated() {
    followConfig(this, "slimhuis-kiosk-beheer");
    if (this.hass && this._k === undefined) { this._k = null; this._call("get"); }
    const w = this.renderRoot.querySelector(".kader")?.parentElement.clientWidth || 0;
    if (w && w !== this._w) this._w = w;
  }

  async _call(type, data = {}, where = "top", done = "") {
    try {
      this._k = await this.hass.callWS({ type: `mijnslimhuis/kiosk/${type}`, ...data });
      if (type !== "set") this._o = this._k.options;
      this._msg = { [where]: done };
      return true;
    } catch (e) {
      this._msg = { [where]: `Lukt niet: ${e?.message || e}` };
      return false;
    }
  }
  /** Meteen in het voorbeeld; opslaan na elkaar, zodat de laatste keuze altijd wint. */
  _show(key, v) { this._o = { ...this._o, [key]: v }; }
  _set(key, v, where = "top") {
    this._show(key, v);
    if (this._k?.user) this._queue = this._queue.then(() => this._call("set", { [key]: v }, where));
  }

  // ---------- bouwstenen ----------
  _note(where) { return this._msg[where] ? html`<div class="hint flash">${this._msg[where]}</div>` : nothing; }
  _check(label, on, change, hint = "", icon = "") {
    return html`<label class="ck"><input type="checkbox" .checked=${on} @change=${(e) => change(e.target.checked, e.target)}>
      ${icon ? html`<ha-icon icon=${icon}></ha-icon>` : nothing}<span class="grow">${label}${hint ? html`<div class="hint">${hint}</div>` : nothing}</span></label>`;
  }
  _flag(key, label, hint = "") { return this._check(label, this._o[key], (v) => this._set(key, v), hint); }
  _select(label, value, options, change) {
    return html`<div class="field"><span class="grow">${label}</span><span class="selwrap"><select aria-label=${label} @change=${(e) => change(e.target.value, e.target)}>
      ${options.map(([v, l]) => html`<option value=${v} ?selected=${String(v) === String(value)}>${l}</option>`)}</select></span></div>`;
  }
  _pick(key, label, options, cast = (v) => v) { return this._select(label, this._o[key], Object.entries(options), (v) => this._set(key, cast(v))); }
  /** Lijst met vinkjes; de volgorde blijft die van `all`. */
  _list(key, all, label, change, min = 0) {
    const cur = this._o[key];
    return Object.keys(all).map((k) => this._check(label(k), cur.includes(k), (on, box) => {
      const next = Object.keys(all).filter((x) => (x === k ? on : cur.includes(x)));
      if (next.length < min) { box.checked = true; return; }
      this._set(key, next);
    }, "", change(k)));
  }

  // ---------- vlakken ----------
  _password(type, label, done) {
    const save = async () => {
      const el = this.renderRoot.querySelector("#pw"), password = el.value;
      if (password.length < 4) { this._msg = { pw: "Kies minstens 4 tekens." }; return; }
      if (await this._call(type, { password }, "pw", done)) el.value = "";
    };
    return html`<div class="field"><span class="grow">Wachtwoord</span><input id="pw" class="inp" type="password" autocomplete="new-password"
        aria-label="Wachtwoord voor de kiosk" @keydown=${(e) => e.key === "Enter" && save()}></div>
      <div class="btns"><button class="btn" @click=${save}><ha-icon icon="mdi:account-lock-outline"></ha-icon>${label}</button></div>${this._note("pw")}`;
  }

  _account() {
    const k = this._k, u = k.user, row = (l, v) => html`<div class="field"><span class="grow">${l}</span><span class="sel">${v}</span></div>`;
    if (!u) {
      return html`<section class="box"><h2>Kiosk maken</h2><p class="txt">Een tablet aan de muur, met een eigen gebruiker <b>kiosk</b>. Kies een simpel
        wachtwoord: de kiosk kan alleen thuis inloggen en kan niets bedienen, behalve ingrijpen bij een slimme regel.</p>${this._password("create", "Kiosk maken", "Gemaakt.")}</section>`;
    }
    if (u.is_admin) return html`<section class="box"><h2>Kiosk</h2><p class="txt">De gebruiker kiosk is beheerder. Haal dat eerst weg bij Personen in Home Assistant.</p></section>`;
    return html`<section class="box"><h2>Tablet</h2>
      ${this._flag("enabled", "Kioskmodus", "Zonder zijbalk en titelbalk. Even uit: tik op de tablet linksboven 5 keer snel, of houd 3 seconden vast.")}
      ${k.url ? row("Adres", k.url) : nothing}${row("Gebruiker", "kiosk")}${row("Van buitenshuis", u.local_only ? "geblokkeerd" : "mogelijk")}
      ${u.local_only ? nothing : html`<div class="hint flash">Stel een nieuw wachtwoord in, dan kan de kiosk alleen nog thuis inloggen.</div>`}
      ${this._password("password", "Wachtwoord wijzigen", "Gewijzigd.")}</section>`;
  }

  _content() {
    const o = this._o, on = (t) => o.tiles.includes(t);
    return html`<section class="box"><h2>Cijfers</h2>
        <div class="slide"><span class="a">A</span><input type="range" min="60" max="300" step="5" aria-label="Grootte van de cijfers" .value=${String(o.size)}
          @input=${(e) => this._show("size", +e.target.value)} @change=${(e) => this._set("size", +e.target.value)}><span class="b">A</span><span class="pc">${o.size}%</span></div>
        <p class="hint">Cijfers groeien tot ze hun vlak vullen. Met minder vlakken worden ze dus groter.</p></section>
      <section class="box"><h2>Wat staat erop</h2>
        ${this._list("tiles", TILES, (k) => TILES[k][0], (k) => TILES[k][1])}
        ${this._flag("clock", "Klok en datum")}${this._flag("weather", "Weer")}
        <div class="field"><span class="grow">Eigen tekst bovenaan</span><input class="inp" type="text" maxlength="60" aria-label="Eigen tekst bovenaan" .value=${o.text}
          @change=${(e) => this._set("text", e.target.value.trim())}></div></section>
      ${on("prijs") ? html`<section class="box"><h2>Stroomprijs in één kleur</h2>
        ${this._pick("price_by", "Kleur volgt", { blokken: "Groene en rode blokken", prijs: "Prijs van dit moment" })}
        ${o.price_by === "blokken" ? this._pick("hours", "Lengte van het blok", { 1: "1 uur", 2: "2 uur", 3: "3 uur", 4: "4 uur", 6: "6 uur" }, Number) : nothing}
        ${this._flag("ct", "Prijs in ct erbij")}
        ${this._flag("tint", "Achtergrond kleurt mee", "Alleen op het hoofdscherm, niet bij de grafieken.")}</section>` : nothing}
      ${on("nu") ? html`<section class="box"><h2>Nu</h2>${this._pick("view", "Weergave", { getallen: "Getallen", wijzers: "Wijzers", energiestroom: "Energiestroom" })}
        ${this._pick("calm", "Getallen verversen", { 0: "Meteen", 5: "Elke 5 seconden", 10: "Elke 10 seconden", 30: "Elke 30 seconden" }, Number)}
        <p class="hint">Alle getallen veranderen dan tegelijk en tonen het gemiddelde van die seconden.</p></section>` : nothing}
      ${on("regels") ? html`<section class="box"><h2>Slimme regels</h2>
        ${this._config.kiosk.apparaten.length ? nothing : html`<p class="txt">Er is nog geen apparaat gekoppeld, dus dit vlak staat nog niet op het scherm.</p>`}
        ${this._flag("control", "Zelf ingrijpen met een tik", "Zoals: vaatwasser klaarzetten, nu starten of deze keer niet. Iedereen bij het scherm kan dit; van buitenshuis niet.")}
        ${this._flag("alert", "Bericht als iets aangaat", "In de strook onderaan, even op de plek van het prijsverloop.")}</section>` : nothing}
      ${on("apparaten") ? html`<section class="box"><h2>Grootverbruikers</h2>
        ${this._config.kiosk.verbruikers?.length ? nothing : html`<p class="txt">Er is nog geen grootverbruiker toegevoegd, dus dit vlak staat nog niet op het scherm.
          Toevoegen kan bij <a href="/config/integrations/integration/mijnslimhuis">de integratie</a>.</p>`}
        ${this._flag("only_busy", "Alleen wat aan staat of klaar is", "Passen ze niet naast elkaar, dan zie je de grootste van dat moment.")}</section>` : nothing}
      ${on("sensoren") ? this._own() : nothing}`;
  }

  _own() {
    const o = this._o, S = this.hass.states, name = (id) => S[id]?.attributes.friendly_name || id;
    const rest = Object.keys(S).filter((id) => /^(sensor|binary_sensor|climate|person)\./.test(id) && !o.sensors.includes(id)).sort((a, b) => name(a).localeCompare(name(b)));
    return html`<section class="box"><h2>Eigen sensoren</h2>
      ${o.sensors.map((id) => html`<div class="field"><span class="grow">${name(id)}</span><button class="ib" aria-label="Weghalen: ${name(id)}"
        @click=${() => this._set("sensors", o.sensors.filter((x) => x !== id))}><ha-icon icon="mdi:close"></ha-icon></button></div>`)}
      ${o.sensors.length < 6 ? this._select("Erbij", "", [["", "Kies…"], ...rest.map((id) => [id, `${name(id)} (${id})`])],
        (v, el) => { if (v) { this._set("sensors", [...o.sensors, v]); el.value = ""; } }) : html`<p class="hint">Zes is het meeste dat past.</p>`}</section>`;
  }

  _screen() {
    const o = this._o;
    return html`<section class="box"><h2>Schermen</h2>
        ${this._list("screens", SCREENS, (k) => SCREENS[k], () => "", 1)}
        ${o.screens.length > 1 ? this._pick("swap", "Wisselen na", { 10: "10 seconden", 20: "20 seconden", 30: "30 seconden", 60: "1 minuut", 120: "2 minuten", 300: "5 minuten" }, Number) : nothing}
        ${this._pick("theme", "Kleuren", { auto: "Licht, na zonsondergang donker", licht: "Altijd licht", donker: "Altijd donker" })}</section>`;
  }

  /** Scherm echt uit (automatisch slot van de iPad) en wekken met een melding, zie kiosk_wekken.py. */
  _wake() {
    const o = this._o, tabs = this._k.tablets || [];
    if (!this._k.user) return nothing;
    const list = tabs.map((t) => [t.id, `${t.name}${t.kiosk ? " (kiosk)" : ""}`]);
    if (o.wake_tablet && !tabs.some((t) => t.id === o.wake_tablet)) list.push([o.wake_tablet, o.wake_tablet.replace("notify.mobile_app_", "")]);
    return html`<section class="box"><h2>Scherm echt uit en weer aan</h2>
      ${this._select("Tablet", o.wake_tablet, [["", list.length ? "Niet gebruiken" : "Geen tablet gevonden"], ...list], (v) => this._set("wake_tablet", v))}
      ${o.wake_tablet ? html`<div class="field"><span class="grow">Scherm nu</span><span class="sel">${this._k.awake ? "aan" : "uit"}</span></div>
        ${this._k.hold ? html`<div class="field"><span class="grow">Scherm aan houden</span><span class="sel">${
          { beide: "actief", film: "actief", stroom: "actief, zonder tik", nee: "lukt nu niet, tik een keer op de tablet" }[this._k.hold]}</span></div>` : nothing}
        <div class="btns"><button class="btn" ?disabled=${this._trying} @click=${async () => { this._trying = true; await this._try(); this._trying = false; this.requestUpdate(); }}><ha-icon icon="mdi:bell-ring-outline"></ha-icon>Proefbericht</button></div>${this._note("try")}
        ${this._k.screen ? html`<msh-scherm .hass=${this.hass} .entity=${this._k.screen}></msh-scherm>` : nothing}
        <p class="hint">De tablet gaat vanzelf uit en gaat aan met een melding. Zet daarvoor op de iPad: Instellingen, Toegankelijkheid, Begeleide toegang,
          Automatisch slot op 15 minuten. Laat in de Home Assistant-app Keep screen on uit.</p>
        <p class="hint">Niet storen en Slaap houden de melding tegen: zet ze uit bij Instellingen, Focus. Zet daar ook Deel tussen apparaten uit, anders
          gaat de iPad mee als je telefoon op Niet storen gaat.</p>
        <p class="hint">Wanneer het scherm aan moet zijn, bepaal je zelf met een automatisering en de actie <b>Kiosk: scherm wekken</b>. Voor een eigen
          bericht is er <b>Kiosk: bericht tonen</b>.</p>` : nothing}</section>
      <section class="box"><h2>Berichten</h2>
        ${this._flag("notes", "Berichten van slimme regels", "Zoals: vaatwasser staat klaar of is begonnen. In de strook onderaan, ook ’s nachts. Zet dit uit als je dat met een automatisering regelt.")}
        ${o.notes || o.alert ? html`${this._flag("sound", "Met geluid", "Het volume is dat van de tablet.")}
          ${o.sound ? html`${this._pick("chime", "Welk geluid", GELUIDEN)}<div class="btns"><button class="btn quiet" @click=${() => new Audio(geluidUrl(o.chime)).play()}><ha-icon icon="mdi:volume-high"></ha-icon>Beluisteren</button></div>` : nothing}` : nothing}
        ${this._pick("note_for", "Zo lang in beeld", { 10: "10 seconden", 20: "20 seconden", 30: "30 seconden", 60: "1 minuut", 120: "2 minuten", 300: "5 minuten" }, Number)}
        <p class="hint">Een tik op het scherm haalt een bericht meteen weg.</p>
        ${o.sound && this._k?.sound_last ? html`<div class="field"><span class="grow">Laatste geluid</span><span class="sel">${timeFmt(this.hass).hm(Date.parse(this._k.sound_last.at))}, ${
          this._k.sound_last.page ? "gespeeld op de tablet" : `lukte niet op de tablet${this._k.sound_last.why ? ` (${this._k.sound_last.why === "NotAllowedError" ? "geblokkeerd" : this._k.sound_last.why})` : ""}`}</span></div>` : nothing}
        ${o.sound && ["tik", "nee"].includes(this._k?.sound_may) ? html`<div class="field"><span class="grow">Geluid op de tablet</span><span class="sel">${
          this._k.sound_may === "nee" ? "nu geblokkeerd" : "mag tot de pagina herlaadt"}</span></div>
          <p class="hint">De tablet laat pas geluid toe na een tik op het scherm, en na elke update opnieuw. Zo mag het altijd: ga op de tablet in de Home Assistant-app naar Instellingen, Companion app, Foutopsporing. Tik onderaan 10 keer op het huisje, dan verschijnt Ontwikkelaar. Tik daar op WKWebView-mediaweergave, haal het vinkje bij Audio weg en sluit de app helemaal af. Loopt de app daar vast, laat het dan zo: een tik na elke update is genoeg.</p>` : nothing}</section>`;
  }
  async _try() {
    try {
      await this.hass.callWS({ type: "mijnslimhuis/kiosk/try" });
      const was = this._k.awake;
      // zeggen wat er echt gebeurt: de tablet laat het zelf weten als het scherm aan is
      for (let i = 0; i < 20; i++) {
        this._msg = { try: was ? "Verstuurd. Het scherm was al aan, het bericht staat er nu op." : `Verstuurd. Wachten tot het scherm aangaat (${40 - 2 * i} s)…` };
        await new Promise((r) => setTimeout(r, 2000));
        await this._look();
        if (this._k.wake_error) { this._msg = { try: `De melding kon niet verstuurd worden: ${this._k.wake_error}` }; return; }
        if (was) return;
        const r = this._k.wake_result;
        if (this._k.awake) { this._msg = { try: `Gelukt: het scherm ging aan${r ? ` na ${r.seconds} s, ${r.sound ? "pas bij de melding met geluid" : "zonder geluid"}` : ""}.` }; return; }
      }
      this._msg = { try: "Het scherm ging niet aan. Kijk of er op de tablet een maantje staat (Niet storen of Slaap), of meldingen voor Home Assistant aanstaan, en of wifi en internet werken." };
    } catch (e) { this._msg = { try: `Lukt niet: ${e?.message || e}` }; }
  }

  _preview() {
    const [w, h] = this._tall ? [768, 1024] : [1024, 768], s = Math.min(1, (this._w || 400) / w, 640 / h);
    return html`<section class="box prev"><div class="head"><h2>Voorbeeld</h2><span class="seg">${[["Liggend", false], ["Staand", true]].map(([l, t]) => html`<button
        class=${this._tall === t ? "on" : ""} aria-pressed=${this._tall === t ? "true" : "false"} @click=${() => { this._tall = t; }}>${l}</button>`)}</span></div>
      <div class="ruimte"><div class="kader" style="width:${w * s}px;height:${h * s}px"><div class="schaal" style="width:${w}px;height:${h}px;transform:scale(${s});--msh-kiosk-h:${h}px">
        <msh-kiosk-card .hass=${this.hass} ._config=${this._config.kiosk} .options=${this._o}></msh-kiosk-card></div></div></div>
      ${this._k.user ? nothing : html`<p class="hint">Dit is een voorbeeld. Maak eerst de kiosk, daarna worden je keuzes bewaard.</p>`}</section>`;
  }

  render() {
    if (!this.hass || !this._config) return nothing;
    if (!this._k || !this._o) return html`<div class="page">${this._note("top")}</div>`;
    return html`<div class="page"><div class="cols"><div class="col">${this._account()}${this._screen()}${this._wake()}</div><div class="col">${this._content()}</div>
      <div class="col side">${this._preview()}${this._note("top")}</div></div></div>`;
  }

  static styles = [baseStyles, css`
    .page { max-width: 1500px; }
    .cols { display: grid; grid-template-columns: minmax(0, 3fr) minmax(0, 3fr) minmax(0, 5fr); gap: 16px; align-items: start; }
    .col { display: flex; flex-direction: column; gap: 16px; } .side { position: sticky; top: 16px; }
    ha-icon { --mdc-icon-size: 20px; color: var(--secondary-text-color); flex: none; } .btn ha-icon { color: inherit; }
    .txt { font-size: 14px; line-height: 1.45; margin: 12px 0; } .txt b { font-weight: 500; }
    .ck, .field { display: flex; align-items: center; gap: 12px; padding: 10px 0; border-bottom: 1px solid var(--msh-line); font-size: 14px; }
    .ck { cursor: pointer; } .box > .ck:last-child, .box > .field:last-child { border-bottom: 0; padding-bottom: 0; } .grow { flex: 1; }
    .ck input { appearance: none; -webkit-appearance: none; flex: none; width: 22px; height: 22px; margin: 0; cursor: pointer;
      border: 2px solid var(--secondary-text-color); border-radius: 4px; display: grid; place-items: center; background: transparent; }
    .ck input:checked { background: var(--primary-color, #03a9f4); border-color: var(--primary-color, #03a9f4); }
    .ck input:checked::after { content: ""; width: 6px; height: 11px; border: solid #fff; border-width: 0 2.5px 2.5px 0; transform: translateY(-1px) rotate(45deg); }
    .ck input:focus-visible, .inp:focus-visible, select:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); outline-offset: 2px; }
    .hint { font-size: 12.5px; color: var(--secondary-text-color); line-height: 1.4; margin: 8px 0 0; } .ck .hint { margin: 2px 0 0; } .flash { color: var(--primary-color, #03a9f4); }
    .sel { user-select: text; -webkit-user-select: text; overflow-wrap: anywhere; text-align: right; color: var(--secondary-text-color); }
    .inp { width: 150px; height: 36px; border: 0; border-radius: 8px; padding: 0 12px; font: inherit; font-size: 14px; color: var(--primary-text-color); background: var(--msh-field); }
    .selwrap { position: relative; flex: 0 1 auto; }
    .selwrap::after { content: ""; position: absolute; right: 12px; top: 50%; width: 6px; height: 6px; margin-top: -5px;
      border: solid var(--secondary-text-color); border-width: 0 1.5px 1.5px 0; transform: rotate(45deg); pointer-events: none; }
    select { appearance: none; -webkit-appearance: none; font: inherit; font-size: 14px; color: var(--primary-text-color); text-overflow: ellipsis;
      background: var(--msh-field); border: 0; border-radius: 8px; padding: 9px 32px 9px 12px; width: 100%; max-width: 220px; }
    select option { color: #000; }
    .ib { border: 0; background: transparent; padding: 6px; border-radius: 6px; cursor: pointer; display: inline-flex; }
    .slide { display: flex; align-items: center; gap: 12px; padding: 14px 0 4px; } .slide input { flex: 1; accent-color: var(--primary-color, #03a9f4); height: 28px; }
    .slide .a { font-size: 14px; } .slide .b { font-size: 30px; font-weight: 500; line-height: 1; } .pc { width: 44px; text-align: right; font-size: 14px; font-variant-numeric: tabular-nums; }
    .seg { display: inline-flex; background: var(--msh-field); border-radius: 8px; padding: 3px; gap: 2px; }
    .seg button { font: inherit; font-size: 13px; padding: 6px 11px; border-radius: 6px; border: 0; background: transparent; color: var(--secondary-text-color); cursor: pointer; }
    .seg button.on { background: var(--msh-card); color: var(--primary-text-color); box-shadow: 0 1px 2px rgba(0, 0, 0, .25); }
    .ruimte { margin-top: 14px; } .kader { margin: 0 auto; overflow: hidden; border-radius: 12px; box-shadow: 0 0 0 6px #222; } .prev { padding-bottom: 26px; }
    .schaal { transform-origin: 0 0; pointer-events: none; }
    @container (max-width: 1150px) { .cols { grid-template-columns: 1fr 1fr; } .side { grid-column: 1 / -1; order: -1; position: static; } }
    @container (max-width: 700px) { .page { padding: 12px 8px; } .cols { grid-template-columns: minmax(0, 1fr); gap: 12px; } .col { gap: 12px; } }
  `];
}

if (!customElements.get("msh-kiosk-beheer-card")) customElements.define("msh-kiosk-beheer-card", MshKioskBeheerCard);
