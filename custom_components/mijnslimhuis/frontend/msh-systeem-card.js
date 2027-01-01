// Mijn Slim Huis: dashboard Systeem als één kaart (Mijn Slim Huis en toegang, instellingen, computer, updates).
// Aan/uit is een vierkantje met vinkje; getallen hebben − en + knoppen; knoppen met gevolgen vragen eerst "Zeker?".
import { LitElement, html, nothing, css } from "./lit.js";
import { num, ms, fx, hoofd, timeFmt, baseStyles, followConfig, navigate } from "./msh-common.js";
import "./msh-contracten.js";
import { zoekBackup, haalBackup, IN_APPLE_APP } from "./msh-backup.js";

const GOOD = "#4fae7f", BAD = "#d9604a", WAIT = "#e3b341";
const OFF = ["unknown", "unavailable", ""];
// dezelfde namen als op mijnslimhuis.nl/blokken-simulatie
const BLOCK_RULES = { golf: "De golf volgen", speling: "Elke 24 uur, met 6 uur speling", kalenderdag: "Vast, per kalenderdag" };
const BLOCK_HINTS = {
  golf: "Groen in een dal van de prijs, rood op een piek. Er begint altijd binnen 30 uur een nieuw groen en een nieuw rood blok. Dit raden wij aan.",
  speling: "Het volgende blok begint 18 tot 30 uur na het vorige, op het beste moment daarbinnen.",
  kalenderdag: "Elke dag een groen en een rood blok. Zit er meer dan 30 uur tussen, dan komt er een extra blok bij.",
};

class MshSysteemCard extends LitElement {
  static properties = {
    hass: { attribute: false },
    _config: { state: true },
    _ask: { state: true },        // knop die op bevestiging wacht
    _busy: { state: true },       // {entity: tekst} tijdens of na een actie
    _draft: { state: true },      // getallen die nog worden verstuurd
    _bk: { state: true },         // backup die klaarstaat om te downloaden (zoekBackup), of "zoek"
    _sb: { state: true },         // zijbalk van een andere gebruiker: {users, userId, shown, hidden, keep, msg}
  };

  constructor() {
    super();
    this._ask = null; this._busy = {}; this._draft = {}; this._timers = {}; this._stand = {};
  }

  setConfig(config) { this._config = config || {}; }
  getCardSize() { return 12; }
  updated() { followConfig(this, "slimhuis-systeem"); }

  _st(id) { return id ? this.hass?.states[id] : undefined; }
  _on(id) { return this._st(id)?.state === "on"; }

  /** Beheervelden: voor het beheer-account, of voor iedereen als 'beheervelden tonen' aan staat. */
  get _admin() {
    const c = this._config;
    return (c.admin_id && this.hass.user?.id === c.admin_id) || this._on(c.show_admin);
  }

  /** Klasse voor een vlak met beheervelden: grijs zolang de familie het niet ziet. */
  get _hid() { return this._on(this._config.show_admin) ? "" : "hid"; }

  _flash(id, text) {
    this._busy = { ...this._busy, [id]: text };
    clearTimeout(this._timers[id]);
    this._timers[id] = setTimeout(() => { const b = { ...this._busy }; delete b[id]; this._busy = b; }, 4000);
  }

  async _call(id, domain, service, data = {}) {
    try {
      await this.hass.callService(domain, service, { entity_id: id, ...data });
      return true;
    } catch (e) {
      this._flash(id, `Lukt niet: ${e?.message || e}`);
      return false;
    }
  }

  // ---------- bouwstenen ----------

  _check(id, label, hint = "", icon = "") {
    const st = this._st(id);
    if (!st) return nothing;
    // bij het herladen is de schakelaar even weg: het vinkje houdt dan zijn laatste stand
    const weg = OFF.includes(st.state), on = (weg ? this._stand[id] : (this._stand[id] = st.state)) === "on";
    return html`<label class="ck">
      <input type="checkbox" .checked=${on} ?disabled=${weg}
        @change=${(e) => this._call(id, "switch", e.target.checked ? "turn_on" : "turn_off")}>
      <span class="grow"><span>${label}</span>
        ${hint ? html`<div class="hint">${hint}</div>` : nothing}${this._note(id)}</span>
    </label>`;
  }

  _note(id) { return this._busy[id] ? html`<div class="hint flash">${this._busy[id]}</div>` : nothing; }

  /** Knop; met `confirm` eerst een vraag met Ja en Nee in de kaart zelf. */
  _button(id, label, icon, confirm = "", kind = "") {
    if (!this._st(id)) return nothing;
    const press = async () => {
      this._ask = null;
      if (!await this._call(id, "button", "press")) return;
      this._flash(id, "Gedaan.");
    };
    if (this._ask === id) {
      return html`<div class="ask"><span>${confirm}</span>
        <span class="btns"><button class="btn ${kind}" @click=${press}><ha-icon icon=${icon}></ha-icon>Ja, ${label.toLowerCase()}</button>
        <button class="btn quiet" @click=${() => { this._ask = null; }}>Nee</button></span></div>`;
    }
    return html`<button class="btn ${kind}" @click=${() => (confirm ? (this._ask = id) : press())}>
      <ha-icon icon=${icon}></ha-icon>${label}</button>`;
  }

  /** Knop alleen voor beheerders. Familie ziet hem grijs, met bij een tik wat er moet gebeuren; button.py weigert het ook. */
  _adminButton(id, label, icon, confirm = "", kind = "") {
    return this.hass.user?.is_admin ? this._button(id, label, icon, confirm, kind) : this._st(id) ? this._locked(label, icon) : nothing;
  }

  _locked(label, icon) {
    return html`<button class="btn locked" aria-disabled="true" @click=${() => this._flash("admin_only", "Log in als admin.")}>
      <ha-icon icon=${icon}></ha-icon>${label}</button>`;
  }

  _number(row) {
    const st = this._st(row.entity);
    if (!st) return nothing;
    const a = st.attributes, step = row.step || num(a.step) || 1;
    const dec = row.decimals ?? (step < 1 ? 2 : 0);
    const cur = this._draft[row.entity] ?? num(st.state);
    const clamp = (v) => Math.min(num(a.max) ?? Infinity, Math.max(num(a.min) ?? -Infinity, Math.round(v / 0.01) * 0.01));
    const send = (v) => {
      v = clamp(v);
      this._draft = { ...this._draft, [row.entity]: v };
      clearTimeout(this._timers["n" + row.entity]);
      this._timers["n" + row.entity] = setTimeout(async () => {
        await this._call(row.entity, "number", "set_value", { value: v });
        const d = { ...this._draft }; delete d[row.entity]; this._draft = d;
      }, 700);
    };
    const typed = (e) => {
      const v = num(String(e.target.value).replace(/[^\d,.\-−]/g, "").replace("−", "-").replace(",", "."));
      if (v === null) { e.target.value = cur === null ? "" : fx(cur, dec); return; }
      send(v);
    };
    return html`<div class="field">
      <span class="grow">${row.icon ? html`<ha-icon icon=${row.icon}></ha-icon>` : nothing}${row.name}
        ${row.unit ? html`<span class="sub"> ${row.unit}</span>` : nothing}${this._note(row.entity)}</span>
      <span class="stepper">
        <button aria-label="Minder" @click=${() => send((cur ?? 0) - step)}>−</button>
        <input inputmode="decimal" .value=${cur === null ? "" : fx(cur, dec)} @change=${typed}
          @keydown=${(e) => e.key === "Enter" && e.target.blur()} aria-label=${row.name}>
        <button aria-label="Meer" @click=${() => send((cur ?? 0) + step)}>+</button>
      </span>
    </div>`;
  }

  _select(row) {
    const st = this._st(row.entity);
    if (!st) return nothing;
    const opts = st.attributes.options || [];
    const label = (o) => row.labels?.[o] ?? this.hass.formatEntityState?.(st, o) ?? o;
    const pick = (o) => o !== st.state && this._call(row.entity, "select", "select_option", { option: o });
    const control = row.style === "seg"
      ? html`<span class="seg" role="radiogroup" aria-label=${row.name}>${opts.map((o) => html`<button role="radio"
          aria-checked=${o === st.state ? "true" : "false"} class=${o === st.state ? "on" : ""} @click=${() => pick(o)}>${label(o)}</button>`)}</span>`
      : html`<span class="selwrap"><select @change=${(e) => pick(e.target.value)} aria-label=${row.name}>
          ${opts.map((o) => html`<option value=${o} ?selected=${o === st.state}>${label(o)}</option>`)}</select></span>`;
    return html`<div class="field ${row.wide ? "wide" : ""}"><span class="grow">${row.icon ? html`<ha-icon icon=${row.icon}></ha-icon>` : nothing}${row.name}${this._note(row.entity)}</span>${control}</div>`;
  }

  _status(label, value, colour, icon) {
    return html`<div class="item"><span class="dot" style="background:${colour || "transparent"}"></span>
      ${icon ? html`<ha-icon icon=${icon}></ha-icon>` : nothing}<span class="grow">${label}</span><span class="val">${value}</span></div>`;
  }

  // ---------- zijbalk van een andere gebruiker (alleen HA-admins) ----------

  static FIXED_PANELS = ["profile", "config", "notfound"];

  async _sbLoad(userId) {
    try {
      const res = await this.hass.callWS({ type: "mijnslimhuis/sidebar/get" });
      const users = res.users || [];
      const pick = users.find((u) => u.id === userId) || users.find((u) => u.name.toLowerCase() === "familie")
        || users.find((u) => !u.is_admin) || users[0];
      this._sb = { users, ...this._sbFor(pick) };
    } catch (e) {
      this._sb = { users: [], msg: `Lukt niet: ${e?.message || e}` };
    }
  }

  /** Standaarddashboard zoals HA het kiest: eigen keuze van de gebruiker, anders die van het systeem, anders Home. */
  _sbDefault(user) {
    let d = user.default_panel || this.hass.systemData?.default_panel || "home";
    if (d === "lovelace" && !this.hass.panels?.lovelace?.config) d = "home";
    return d;
  }

  /** Zoals de zijbalk van HA zelf: verborgen = in hiddenPanels, of standaard onzichtbaar en niet in de volgorde.
   *  Het standaarddashboard staat in HA altijd bovenaan en is nooit verborgen: dat zetten we vast als eerste. */
  _sbFor(user) {
    if (!user) return { userId: null, def: null, shown: [], hidden: [], keep: [] };
    const sb = user.sidebar || {}, order = sb.panelOrder || [], hid = new Set(sb.hiddenPanels || []);
    const title = (p) => this.hass.localize?.(`panel.${p.title}`) || p.title;
    const panels = Object.values(this.hass.panels || {})
      .filter((p) => p.title && p.show_in_sidebar !== false && !MshSysteemCard.FIXED_PANELS.includes(p.url_path)
        && (user.is_admin || !p.require_admin))
      .map((p) => ({ url: p.url_path, title: title(p), icon: p.icon, dv: p.default_visible !== false,
        lock: user.is_admin && p.url_path === "slimhuis-systeem" }));   // een beheerder houdt Systeem altijd
    const known = new Set(panels.map((p) => p.url));
    const defUrl = this._sbDefault(user);
    const def = panels.find((p) => p.url === defUrl) || null;
    const rest = panels.filter((p) => p !== def);
    const isShown = (p) => p.lock || (!hid.has(p.url) && (p.dv || order.includes(p.url)));
    const rank = (p) => { const i = order.indexOf(p.url); return i < 0 ? 1e6 : i; };
    return {
      userId: user.id, def,
      shown: rest.filter(isShown).sort((a, b) => rank(a) - rank(b) || a.title.localeCompare(b.title)),
      hidden: rest.filter((p) => !isShown(p)).sort((a, b) => a.title.localeCompare(b.title)),
      keep: [...hid].filter((u) => !known.has(u)),   // verborgen panelen die deze gebruiker niet kan zien: laten staan
    };
  }

  _sbMove(i, d) {
    const shown = [...this._sb.shown];
    [shown[i], shown[i + d]] = [shown[i + d], shown[i]];
    this._sb = { ...this._sb, shown, msg: "" };
    this._sbSave();
  }

  _sbToggle(p, hide) {
    const b = this._sb;
    this._sb = { ...b, msg: "",
      shown: hide ? b.shown.filter((x) => x !== p) : [...b.shown, p],
      hidden: hide ? [...b.hidden, p].sort((x, y) => x.title.localeCompare(y.title)) : b.hidden.filter((x) => x !== p) };
    this._sbSave();
  }

  /** Elke klik wordt meteen opgeslagen (geen knop). Opslaan na elkaar, zodat de laatste klik altijd wint. */
  _sbSave() {
    const b = this._sb;
    const sidebar = { panelOrder: [...(b.def ? [b.def.url] : []), ...b.shown.map((p) => p.url)],
      hiddenPanels: [...b.hidden.map((p) => p.url), ...b.keep] };
    this._sbQueue = (this._sbQueue || Promise.resolve()).then(async () => {
      try {
        await this.hass.callWS({ type: "mijnslimhuis/sidebar/set", user_id: b.userId,
          panel_order: sidebar.panelOrder, hidden_panels: sidebar.hiddenPanels });
        const u = b.users.find((x) => x.id === b.userId);
        if (u) u.sidebar = { ...(u.sidebar || {}), ...sidebar };   // bij wisselen van gebruiker klopt de lijst dan nog
      } catch (e) {
        if (this._sb?.userId === b.userId) this._sb = { ...this._sb, msg: `Lukt niet: ${e?.message || e}` };
      }
    });
  }

  _sidebar() {
    if (!this.hass.user?.is_admin) return nothing;
    if (this._sb === undefined) { this._sb = null; this._sbLoad(); }
    const b = this._sb;
    if (!b) return nothing;
    const row = (p, i, hidden) => html`<div class="item sbrow ${hidden ? "off" : ""}">
      ${p.icon ? html`<ha-icon icon=${p.icon}></ha-icon>` : nothing}<span class="grow">${p.title}</span>
      ${hidden ? nothing : html`
        <button class="ib" aria-label="Omhoog" ?disabled=${i === 0} @click=${() => this._sbMove(i, -1)}><ha-icon icon="mdi:arrow-up"></ha-icon></button>
        <button class="ib" aria-label="Omlaag" ?disabled=${i === b.shown.length - 1} @click=${() => this._sbMove(i, 1)}><ha-icon icon="mdi:arrow-down"></ha-icon></button>`}
      ${p.lock ? html`<span class="ib" aria-hidden="true"><ha-icon icon="mdi:eye-outline" style="visibility:hidden"></ha-icon></span>`
        : html`<button class="ib" aria-label=${hidden ? "Tonen" : "Verbergen"} title=${hidden ? "Tonen" : "Verbergen"}
        @click=${() => this._sbToggle(p, !hidden)}><ha-icon icon=${hidden ? "mdi:eye-off-outline" : "mdi:eye-outline"}></ha-icon></button>`}
    </div>`;
    return html`<section class="box hid">
      <h2>Zijbalk</h2>
      ${b.users.length ? html`<div class="field"><span class="grow"><ha-icon icon="mdi:account-outline"></ha-icon>Gebruiker</span>
        <span class="selwrap"><select aria-label="Gebruiker" @change=${(e) => { this._sb = { ...b, ...this._sbFor(b.users.find((u) => u.id === e.target.value)), msg: "" }; }}>
          ${b.users.map((u) => html`<option value=${u.id} ?selected=${u.id === b.userId}>${u.name}</option>`)}</select></span></div>
        <div class="list">${b.def ? html`<div class="item sbrow">
            ${b.def.icon ? html`<ha-icon icon=${b.def.icon}></ha-icon>` : nothing}<span class="grow">${b.def.title}</span>
            <span class="std" title="Standaarddashboard: opent als eerste en staat altijd bovenaan">Standaard</span></div>` : nothing}
          ${b.shown.map((p, i) => row(p, i, false))}</div>
        ${b.hidden.length ? html`<div class="ghd">Verborgen</div><div class="list">${b.hidden.map((p, i) => row(p, i, true))}</div>` : nothing}
        <p class="hint block">Het standaarddashboard opent als eerste en staat altijd bovenaan. Wijzigingen gelden meteen, ook op een open scherm van de gebruiker.</p>` : nothing}
      ${b.msg ? html`<div class="hint flash">${b.msg}</div>` : nothing}
    </section>`;
  }

  /** Kiosk aan of uit, en de weg naar de eigen beheerpagina (alleen HA-admins). */
  _kioskBox() {
    const c = this._config;
    if (!this.hass.user?.is_admin || !this._st(c.kiosk)) return nothing;
    return html`<section class="box hid"><h2>Kiosk</h2>
      <p class="txt">Een tablet aan de muur met de stroomprijs, het verbruik van nu en de slimme regels.</p>
      ${this._check(c.kiosk, "Kiosk", "In ontwikkeling, gebruik alleen in overleg met Johan.", "mdi:tablet-dashboard")}
      ${this._on(c.kiosk) && this.hass.panels?.["slimhuis-kiosk-beheer"] ? html`<div class="btns"><button class="btn"
        @click=${() => navigate("/slimhuis-kiosk-beheer")}><ha-icon icon="mdi:tablet-dashboard"></ha-icon>Kiosk instellen</button></div>` : nothing}</section>`;
  }

  // ---------- kolommen ----------

  _mijnSlimHuis() {
    const c = this._config, adm = this._admin, f = timeFmt(this.hass);
    const until = this._st(c.access_until), untilT = until && !OFF.includes(until.state) ? ms(until.state) : null;
    const remoteOn = this._on(c.remote_access);
    return html`<section class="box">
      <a class="logo" href=${c.help_mail} title="Mail Mijn Slim Huis"><img src=${this.hass.themes?.darkMode ? c.logo_dark : c.logo} alt="Mijn Slim Huis de Kempen"></a>
      <p class="txt">Hulp nodig? Tik op het logo of op de knop om Mijn Slim Huis te mailen.</p>
      <div class="btns">
        <a class="btn" href=${c.help_mail}><ha-icon icon="mdi:email-outline"></ha-icon>Mail Mijn Slim Huis</a>
        <a class="btn quiet" href="https://mijnslimhuis.nl" target="_blank" rel="noopener"><ha-icon icon="mdi:open-in-new"></ha-icon>mijnslimhuis.nl</a>
      </div>
      ${adm ? html`<div class="part ${this._hid}">
        <div class="ghd">Toegang op afstand</div>
        ${this._check(c.remote_access, "Mijn Slim Huis mag op afstand beheren", "Vinkje uit: het admin-account kan buitenshuis niet meer inloggen, alleen nog thuis. Andere accounts blijven werken.", "mdi:remote-desktop")}
        ${untilT ? html`<p class="txt"><b>Tijdelijke toegang</b> tot ${f.dm(untilT)} om ${f.hm(untilT)}</p>
          <div class="btns">${this._button(c.access_stop, "Tijdelijke toegang stoppen", "mdi:account-cancel")}</div>${this._note(c.access_stop)}`
        : !remoteOn ? html`<div class="btns">${this._button(c.access_start, "24 uur toegang geven", "mdi:account-clock",
          "Mijn Slim Huis 24 uur toegang geven? Daarna gaat de toegang vanzelf weer dicht.")}</div>${this._note(c.access_start)}` : nothing}
        <div class="sp"></div>
        ${this._check(c.show_admin, "Beheervelden ook voor familie tonen", "", "mdi:account-group-outline")}</div>` : nothing}
    </section>`;
  }

  _settings() {
    const c = this._config, adm = this._admin, dynOn = this._on(c.dynamic_price);
    if (!c.show_house && !c.dynamic_price && !c.house_style && !c.festive && !c.show_battery_24h) return nothing;
    const n = (r) => this._number(r), s = (r) => this._select(r);
    return html`<section class="box">
      <h2>Instellingen</h2>
      ${c.show_house || c.house_style || c.festive || c.show_battery_24h ? html`<div class="ghd">Start</div>
        ${c.show_house ? this._check(c.show_house, "Huisverbruik tonen", "", "mdi:home-lightning-bolt-outline") : nothing}
        ${c.show_battery_24h ? this._check(c.show_battery_24h, "Batterij tonen in Afgelopen 24 uur", "", "mdi:home-battery-outline") : nothing}
        ${s({ entity: c.house_style, name: "Huis", icon: "mdi:home-variant-outline",
          labels: { modern: "Modern plat dak", hollands: "Hollands baksteen", schuur: "Schuurwoning", aanbouw: "Kap met aanbouw",
            bungalow: "Bungalow", kasteel: "Kasteel", tent: "Tent", wit: "Wit huis", blokjes: "Bouwsteentjes" } })}
        ${c.festive ? this._check(c.festive, "Feestelijk", "", "mdi:party-popper") : nothing}
        ${adm && this._st(c.show_phases) ? html`<div class="part ${this._hid}">
          ${this._check(c.show_phases, "Fases tonen (L1, L2, L3)", !c.phases_found && !c.phases_disabled
            ? "De P1-meter geeft geen vermogen per fase door, dus er is niets te tonen."
            : c.phases_disabled ? "Niet alle fasesensoren staan aan. Zet ze aan bij het apparaat van de P1-meter in Home Assistant en open Start daarna opnieuw."
            : c.phases_volt_disabled ? "Grafiekje onderaan Start met inkoop en verkoop per fase. Wil je ook het voltage zien? Zet de spanningssensoren aan bij het apparaat van de P1-meter in Home Assistant en open Start daarna opnieuw."
            : "Grafiekje onderaan Start met inkoop, verkoop en voltage per fase.", "mdi:chart-bar")}
          ${this._on(c.show_phases) && this._st(c.phase_fuse) ? html`
            ${s({ entity: c.phase_fuse, name: "Zekering per fase", style: "seg", labels: { 25: "25 A", 35: "35 A" }, icon: "mdi:fuse" })}
            <p class="hint block">Boven ${(num(this._st(c.phase_fuse).state) || 25) * 200} W wordt de balk rood.</p>` : nothing}</div>` : nothing}` : nothing}
      ${c.dynamic_price ? html`
        <div class="ghd">Stroomprijzen en kosten</div>
        ${this._check(c.dynamic_price, "Dynamische stroomprijzen tonen", dynOn ? ""
          : "Heb je een dynamisch contract? Zet dit aan voor de actuele stroomprijs op Start en een eigen dashboard Stroomprijzen.", "mdi:cash-clock")}
        ${this._check(c.costs, "Kosten tonen", c.contracten ? "Dashboard Kosten in de zijbalk. Je tarieven staan hieronder bij Kosten."
          : "Wat je stroom per dag, maand en jaar kost. Je vult dan je hele contract in, met ingangsdatum.", "mdi:currency-eur")}
        ${dynOn && !c.contracten ? html`
          <div class="ghd">Leverancier en opslagen</div>
          ${s({ entity: c.supplier, name: "Leverancier", icon: "mdi:domain" })}
          ${this._check(c.auto_tariffs, "Tarieven automatisch bijwerken", "Nieuwe opslagen van je leverancier gaan vanzelf in. Wat je zelf hebt ingevuld, blijft staan.", "mdi:cloud-sync-outline")}
          ${n({ entity: c.markup, name: "Inkoopopslag", unit: "ct/kWh", step: 0.1, decimals: 2, icon: "mdi:cash-plus" })}
          ${n({ entity: c.markup_sell, name: "Verkoopopslag", unit: "ct/kWh", step: 0.1, decimals: 2, icon: "mdi:cash-minus" })}
          ${n({ entity: c.vat, name: "Btw", unit: "%", step: 1, decimals: 0, icon: "mdi:percent-outline" })}
          ${this._check(c.vat_sell, "Btw ook over verkoop", "", "mdi:percent-circle-outline")}
          ${s({ entity: c.resolution, name: "Prijs per", style: "seg", labels: { uur: "Uur", kwartier: "Kwartier" }, icon: "mdi:clock-outline" })}
          <p class="hint block">Opslagen zijn inclusief btw. Staat je leverancier er niet tussen? Kies Eigen opslag.</p>
          <div class="btns">
            ${this._button(c.tariffs_fill, "Tarieven invullen", "mdi:auto-fix", "De nieuwste tarieven van je leverancier ophalen bij mijnslimhuis.nl en invullen? Getallen die je zelf hebt aangepast worden overschreven.")}
          </div>${this._note(c.tariffs_fill)}` : nothing}
        ${dynOn ? html`
          <div class="ghd">Weergave</div>
          ${s({ entity: c.start_chart, name: "Prijs op Start", style: "seg", labels: { inkoop: "Inkoop", verkoop: "Verkoop", beide: "Beide" }, icon: "mdi:chart-bar" })}
          ${s({ entity: c.block_rule, name: "Blokken kiezen", icon: "mdi:chart-bell-curve", labels: BLOCK_RULES, wide: true })}
          ${BLOCK_HINTS[this._st(c.block_rule)?.state] ? html`<p class="hint block">${BLOCK_HINTS[this._st(c.block_rule).state]}</p>` : nothing}
          ${n({ entity: c.solar_threshold, name: "Zon-drempel", unit: "W", step: 100, decimals: 0, icon: "mdi:solar-power-variant" })}
          ${this._check(c.colourblind, "Kleurenblind-vriendelijke kleuren", "", "mdi:eye-outline")}
          ${adm && this._st(c.blocks_reset) ? html`<div class="part ${this._hid}"><div class="btns">
            ${this._button(c.blocks_reset, "Blokken opnieuw plannen", "mdi:calendar-refresh", "Alle goedkoopste en duurste blokken vergeten en opnieuw kiezen? Ook blokken die nu lopen.")}
          </div>${this._note(c.blocks_reset)}</div>` : nothing}` : nothing}` : nothing}
    </section>`;
  }

  _regels() {
    const c = this._config;
    if (!this._st(c.smart_rules) || (this._st(c.dynamic_price)?.state === "off" && !this._on(c.smart_rules))) return nothing;
    return html`<section class="box"><h2>Slimme regels</h2>
      ${this._check(c.smart_rules, "Slimme regels", "In ontwikkeling, gebruik alleen in overleg met Johan.", "mdi:auto-mode")}</section>`;
  }

  _contract() {
    const c = this._config;
    if (!c.contracten) return nothing;
    return html`<msh-contracten .hass=${this.hass}>
      ${this._st(c.auto_tariffs) ? this._check(c.auto_tariffs, "Tarieven automatisch bijwerken", "Nieuwe tarieven van je leverancier gaan vanzelf in op hun datum. Wat je zelf hebt ingevuld, blijft staan.", "mdi:cloud-sync-outline") : nothing}
    </msh-contracten>`;
  }

  /** Backup downloaden: geen knop van de integratie, Home Assistant geeft het bestand (msh-backup.js). */
  _backupDownload() {
    if (!this._config.last_backup) return nothing;
    if (!this.hass.user?.is_admin) return this._locked("Backup downloaden", "mdi:download");
    const b = this._bk, f = timeFmt(this.hass);
    const fout = (e) => { this._bk = null; this._flash("backup_download", e?.message || String(e)); };
    const zoek = async () => {
      this._bk = "zoek";
      try { this._bk = await zoekBackup(this.hass); } catch (e) { fout(e); }
    };
    const haal = async () => {
      try { await haalBackup(this.hass, b); this._bk = null; this._flash("backup_download", "De download is gestart."); } catch (e) { fout(e); }
    };
    const mb = b?.bytes / 1e6;
    return b && b !== "zoek" ? html`<div class="ask">
        <span>Backup van ${f.when(b.tijd)} downloaden (${mb < 1000 ? `${fx(Math.max(mb, 1), 0)}\u00a0MB` : `${fx(mb / 1000, 1)}\u00a0GB`})?</span>
        <span class="hint">Het bestand is niet versleuteld, dus bewaar het op een veilige plek. In de backup staan wachtwoorden.${IN_APPLE_APP
            ? " Kies na het downloaden Bewaar in Bestanden, anders is het bestand weer weg." : ""}</span>
        <span class="btns"><button class="btn" @click=${haal}><ha-icon icon="mdi:download"></ha-icon>Ja, downloaden</button>
        <button class="btn quiet" @click=${() => { this._bk = null; }}>Nee</button></span></div>`
      : html`<button class="btn" ?disabled=${b === "zoek"} @click=${zoek}><ha-icon icon="mdi:download"></ha-icon>${
        b === "zoek" ? "Backup zoeken…" : "Backup downloaden"}</button>`;
  }

  _computer() {
    const c = this._config, f = timeFmt(this.hass), adm = this._admin;
    const online = (id, label, icon) => {
      const st = this._st(id);
      return st ? this._status(label, st.state === "on" ? "Verbonden" : "Niet verbonden", st.state === "on" ? GOOD : BAD, icon) : nothing;
    };
    const val = (id, label, icon, d = 0) => {
      const st = this._st(id), v = st ? num(st.state) : null;
      return st ? this._status(label, v === null ? "–" : `${fx(v, d)} ${st.attributes.unit_of_measurement || ""}`.trim(), null, icon) : nothing;
    };
    const boot = this._st(c.booted), bootT = boot ? ms(boot.state) : null;
    const age = (t) => {
      const h = (Date.now() - t) / 3600000;
      return h < 1 ? "minder dan een uur" : h < 48 ? `${Math.floor(h)} uur` : `${Math.floor(h / 24)} dagen`;
    };
    const bk = this._st(c.last_backup), bkT = bk ? ms(bk.state) : null;
    const bkCol = bkT === null ? BAD : Date.now() - bkT < 2 * 86400000 ? GOOD : WAIT;
    const upd = this._st(c.updates), n = upd ? num(upd.state) : null;
    const lines = String(upd?.attributes.lijst || "").split("\n").map((l) => l.replace(/^-\s*/, "").replace(/\*/g, "")).filter(Boolean);
    return html`
      ${this._on(c.restart_required) ? html`<div class="alert warn"><ha-icon icon="mdi:restart-alert"></ha-icon>
        <span><b>Herstart nodig.</b> Er zijn instellingen gewijzigd die pas werken na Herstarten. ${this.hass.user?.is_admin
          ? "Home Assistant is dan een paar minuten weg." : "Log in als admin om dat te doen."}</span></div>` : nothing}
      <section class="box">
        <h2>Computer</h2>
        <div class="list">
          ${online(c.p1_online, "P1-meter", "mdi:meter-electric-outline")}
          ${online(c.tunnel, "Toegang van buiten", "mdi:cloud-lock-outline")}
          ${bk ? this._status("Laatste backup", bkT === null ? "Geen" : hoofd(f.when(bkT)), bkCol, "mdi:content-save-outline") : nothing}
          ${val(c.cpu_temp, "Temperatuur", "mdi:thermometer")}
          ${val(c.disk_free, "Schijf vrij", "mdi:harddisk", 1)}
          ${boot ? this._status("Draait sinds", bootT === null ? "–" : age(bootT), null, "mdi:timer-outline") : nothing}
        </div>
        <!-- alleen de admin kan hier iets mee: bij hem altijd een grijs vlak, net als Zijbalk -->
        <div class=${this.hass.user?.is_admin ? "part hid" : ""}><div class="btns paar">
          ${this._adminButton(c.backup, "Backup maken", "mdi:content-save", "Nu een backup maken?")}
          ${this._backupDownload()}
        </div>
        <div class="btns">
          ${this._adminButton(c.reboot, "Herstarten", "mdi:restart", "Computer herstarten? Home Assistant is een paar minuten weg.")}
          ${this._adminButton(c.shutdown, "Uitzetten", "mdi:power", "Computer uitzetten? Hij gaat pas weer aan als je op de aan-knop van het kastje drukt.", "danger")}
        </div>${this._note(c.backup)}${this._note(c.reboot)}${this._note(c.shutdown)}${this._note("backup_download")}${this._note("admin_only")}</div>
      </section>
      ${adm && upd ? html`<section class="box ${this._hid}">
        <div class="head"><h2>Updates</h2><span class="pill" style="background:${n ? "#3b78b0" : "#5f6368"}">${n ? `${n} beschikbaar` : "bijgewerkt"}</span></div>
        <p class="txt">${upd.attributes.advies || ""}</p>
        ${lines.length ? html`<div class="list">${lines.map((l) => {
          const [name, ver] = l.split(": ");
          return this._status(name, ver || "", null, "mdi:package-up");
        })}</div>` : nothing}
        ${this._check(c.auto_updates, "’s Nachts automatisch bijwerken", "", "mdi:weather-night")}
        <div class="btns">${this._button(c.updates_now, "Nu bijwerken", "mdi:download", "Alle veilige updates nu installeren? Home Assistant kan een paar keer herstarten.")}</div>${this._note(c.updates_now)}
      </section>` : nothing}`;
  }

  render() {
    if (!this.hass || !this._config) return nothing;
    return html`<div class="page"><div class="cols">
      <div class="col">${this._mijnSlimHuis()}${this._sidebar()}${this._kioskBox()}</div>
      <div class="col">${this._settings()}${this._contract()}${this._regels()}</div>
      <div class="col">${this._computer()}</div>
    </div>${this._config.versie ? html`<div class="versie">Mijn Slim Huis ${this._config.versie}</div>` : nothing}</div>`;
  }

  static styles = [baseStyles, css`
    .cols { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; align-items: start; }
    .col { display: flex; flex-direction: column; gap: 16px; }
    .col:empty { display: none; }
    .versie { margin-top: 16px; text-align: center; font-size: 12px; color: var(--secondary-text-color); }
    .logo { display: block; padding: 2px 0 4px; }
    .logo img { width: 100%; max-width: 300px; height: auto; display: block; }
    .txt { font-size: 14px; line-height: 1.45; margin: 14px 0; color: var(--primary-text-color); }
    .txt b { font-weight: 500; }
    .ghd { font-size: 12px; color: var(--secondary-text-color); margin: 22px 0 2px; letter-spacing: .02em; }
    h2 + .ghd { margin-top: 10px; }
    .sp { height: 6px; }
    .hid { background-image: linear-gradient(rgba(127, 127, 127, .2), rgba(127, 127, 127, .2)); }
    .part.hid { margin: 14px -10px 0; padding: 2px 10px; border-radius: 10px; }
    .part.hid > .ghd:first-child { margin-top: 10px; }
    .part.hid > .btns { margin: 10px 0; }
    ha-icon { --mdc-icon-size: 20px; color: var(--secondary-text-color); flex: none; }
    .btn ha-icon { color: inherit; }
    .ck, .field, .item { display: flex; align-items: center; gap: 12px; padding: 10px 0; border-bottom: 1px solid var(--msh-line); font-size: 14px; }
    .ck { align-items: flex-start; cursor: pointer; }
    .ck:last-child, .field:last-child, .item:last-child { border-bottom: 0; }
    .grow { flex: 1; display: flex; flex-wrap: wrap; align-items: center; gap: 2px 10px; }
    .grow > .hint, .grow > .flash { flex-basis: 100%; }
    .ck .grow { padding-top: 1px; }
    .ck input { appearance: none; -webkit-appearance: none; flex: none; width: 22px; height: 22px; margin: 0; cursor: pointer;
      border: 2px solid var(--secondary-text-color); border-radius: 4px; display: grid; place-items: center; background: transparent; }
    .ck input:checked { background: var(--primary-color, #03a9f4); border-color: var(--primary-color, #03a9f4); }
    .ck input:checked::after { content: ""; width: 6px; height: 11px; border: solid #fff; border-width: 0 2.5px 2.5px 0;
      transform: translateY(-1px) rotate(45deg); }
    .ck input:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); outline-offset: 2px; }
    .btns.paar + .btns, .part.hid > .btns.paar + .btns { margin-top: 8px; }
    .part.hid > .btns.paar { margin-bottom: 0; }
    .part.hid > .btns + .flash { margin: -2px 0 10px; }
    .btns.paar > .btn { padding-left: 10px; padding-right: 10px; }   /* zo passen ze ook op een telefoon naast elkaar */
    .btns + .flash { margin-top: 8px; }
    .btn.locked { background: var(--msh-field); color: var(--secondary-text-color); cursor: default; }
    .hint { font-size: 12.5px; color: var(--secondary-text-color); line-height: 1.4; }
    .hint.block { margin: 6px 0 4px; }
    .flash { color: var(--primary-color, #03a9f4); }
    .stepper { display: inline-flex; align-items: center; border-radius: 8px; background: var(--msh-field); overflow: hidden; flex: none; }
    .stepper button { font: inherit; font-size: 18px; width: 36px; height: 36px; border: 0; background: transparent;
      color: var(--primary-text-color); cursor: pointer; }
    .stepper button:hover { background: rgba(127, 127, 127, .15); }
    .stepper input { width: 64px; height: 36px; border: 0; background: transparent; color: var(--primary-text-color);
      font: inherit; font-size: 14px; text-align: center; font-variant-numeric: tabular-nums; }
    .seg { display: inline-flex; background: var(--msh-field); border-radius: 8px; padding: 3px; gap: 2px; flex: none; }
    .seg button { font: inherit; font-size: 13px; padding: 6px 11px; border-radius: 6px; border: 0; background: transparent;
      color: var(--secondary-text-color); cursor: pointer; }
    .seg button.on { background: var(--msh-card); color: var(--primary-text-color); box-shadow: 0 1px 2px rgba(0, 0, 0, .25); }
    .field.wide { flex-wrap: wrap; }   /* lange keuzes: op een smal scherm onder de naam */
    .field.wide .selwrap, .field.wide select { max-width: none; }
    .field.wide > .grow { flex: 1 0 auto; }   /* naam met icoon op één regel */
    .field.wide .selwrap { flex: 0 1 auto; margin-left: auto; }
    .selwrap { position: relative; flex: none; }
    .selwrap::after { content: ""; position: absolute; right: 12px; top: 50%; width: 6px; height: 6px; margin-top: -5px;
      border: solid var(--secondary-text-color); border-width: 0 1.5px 1.5px 0; transform: rotate(45deg); pointer-events: none; }
    select { appearance: none; -webkit-appearance: none; font: inherit; font-size: 14px; color: var(--primary-text-color);
      background: var(--msh-field); border: 0; border-radius: 8px; padding: 9px 32px 9px 12px; min-width: 150px; max-width: 210px; }
    select option { color: #000; }
    .item .val { color: var(--secondary-text-color); font-variant-numeric: tabular-nums; white-space: nowrap; }
    .sbrow { padding: 4px 0; gap: 8px; }
    .std { font-size: 12px; padding: 2px 9px; border-radius: 10px; white-space: nowrap; margin-right: 6px;
      color: var(--primary-color, #03a9f4); border: 1px solid currentColor; }
    .sbrow.off .grow { color: var(--secondary-text-color); }
    .ib { border: 0; background: transparent; padding: 6px; border-radius: 6px; cursor: pointer; display: inline-flex; }
    .ib:hover { background: rgba(127, 127, 127, .15); }
    .ib:disabled { opacity: .3; cursor: default; background: transparent; }
    .dot { width: 8px; height: 8px; border-radius: 50%; flex: none; }
    .list { margin-top: 8px; }
    .ask { display: flex; flex-direction: column; gap: 4px; font-size: 14px; padding: 12px; border-radius: 10px;
      background: var(--msh-field); flex-basis: 100%; }
    .ask .btns { margin-top: 6px; }
    @container (max-width: 1000px) { .cols { grid-template-columns: 1fr 1fr; } .col:last-child { grid-column: 1 / -1; } }
    @container (max-width: 700px) {
      .page { padding: 12px 8px; }
      .cols { grid-template-columns: 1fr; gap: 12px; } .col { gap: 12px; }
      .box { padding: 16px; }
      select { min-width: 0; max-width: 170px; }
    }
  `];
}

if (!customElements.get("msh-systeem-card")) {
  customElements.define("msh-systeem-card", MshSysteemCard);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: "msh-systeem-card", name: "Mijn Slim Huis: Systeem", description: "Dashboard Systeem van Mijn Slim Huis." });
}
