// Mijn Slim Huis: blok Stroomcontract op Systeem. De bewoner vult hier per ingangsdatum zijn tarieven in;
// het dashboard Kosten rekent daarmee (kosten.py). Een nieuw tarief is een nieuwe regel, dus oude kosten blijven staan.
import { LitElement, html, nothing, css } from "./lit.js";
import { num, fx, baseStyles, navigate } from "./msh-common.js";

const datum = (iso) => { const [j, m, d] = iso.split("-").map(Number); return `${d}-${m}-${j}`; };
const vandaag = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };

// veld -> [naam, eenheid, decimalen, maal (van bewaard naar getoond)]
const CT = ["ct/kWh", 3, 100], EUR = ["€", 2, 1];
const VELDEN = {
  inkoop: ["Inkoop", ...CT], inkoop_dal: ["Inkoop dal", ...CT],
  verkoop: ["Vergoeding voor verkoop", ...CT], verkoop_dal: ["Vergoeding voor verkoop, dal", ...CT],
  verkoopkosten: ["Kosten voor verkoop", ...CT],
  vast_maand: ["Vaste leveringskosten per maand", ...EUR], netbeheer_maand: ["Netbeheerkosten per maand", ...EUR],
  vermindering_maand: ["Vermindering energiebelasting per maand (belastingkorting)", ...EUR],
};
const PER_KWH = ["inkoop", "inkoop_dal", "verkoop", "verkoop_dal", "verkoopkosten"];
/** Getal zoals getypt ("24,5") naar een getal; null als het leeg is, NaN als het geen getal is. */
const lees = (tekst) => {
  const t = String(tekst ?? "").trim().replace("−", "-");
  if (!t) return null;
  return /^-?\d*[.,]?\d+$/.test(t) ? parseFloat(t.replace(",", ".")) : NaN;
};
const toon = (v, dec) => (v === null || v === undefined ? "" : fx(v, dec).replace("−", "-").replace(/(,\d\d)0$/, "$1").replace(/,0+$/, ""));

class MshContracten extends LitElement {
  static properties = { hass: { attribute: false }, _d: { state: true }, _f: { state: true }, _weg: { state: true }, _fout: { state: true } };

  updated() {
    if (this.hass && this._d === undefined) { this._d = null; this._laad(); }
  }

  async _laad() {
    try { this._d = await this.hass.callWS({ type: "mijnslimhuis/contracten/lees" }); } catch (e) { this._d = { fout: e?.message || String(e) }; }
  }

  /** Na de knop Tarieven invullen. Staat het formulier open, dan blijft staan wat daar is getypt. */
  ververs() { return this._laad(); }

  async _bewaar(lijst) {
    try {
      const r = await this.hass.callWS({ type: "mijnslimhuis/contracten/bewaar", contracten: lijst });
      this._d = { ...this._d, contracten: r.contracten };
      this._f = null; this._weg = null; this._fout = "";
    } catch (e) { this._fout = `Lukt niet: ${e?.message || e}`; }
  }

  /** Formulier openen: een bestaand contract, of een nieuw met de vaste kosten van het vorige. */
  _open(c) {
    const l = this._d.contracten, v = this._d.voorstel, vorige = l[l.length - 1];
    const basis = c || {
      vanaf: l.length ? vandaag() : `${vandaag().slice(0, 7)}-01`, soort: vorige?.soort || v.soort, naam: vorige ? "" : v.leverancier,
      netbeheer_maand: vorige?.netbeheer_maand ?? null, vast_maand: vorige ? null : v.vast_maand, vermindering_maand: v.vermindering_maand,
    };
    const tekst = {};
    for (const [k, [, , dec, maal]] of Object.entries(VELDEN)) tekst[k] = toon(basis[k] === null || basis[k] === undefined ? null : basis[k] * maal, dec);
    this._fout = ""; this._weg = null;
    this._f = { oud: c?.vanaf || null, vanaf: basis.vanaf, soort: basis.soort, naam: basis.naam || "", dal: !!c && (c.inkoop_dal ?? c.verkoop_dal ?? null) !== null, tekst };
  }

  _klaar() {
    const f = this._f, c = { vanaf: f.vanaf, soort: f.soort, naam: f.naam.trim() };
    if (!f.vanaf) { this._fout = "Vul de ingangsdatum in."; return; }
    for (const [k, [naam, , , maal]] of Object.entries(VELDEN)) {
      const weg = PER_KWH.includes(k) && (f.soort !== "vast" || (k.endsWith("_dal") && !f.dal));
      let v = weg ? null : lees(f.tekst[k]);
      if (k === "vermindering_maand" && v) v = Math.abs(v);       // op een contract staat hij vaak met een min
      if (Number.isNaN(v)) { this._fout = `${naam}: dit is geen getal.`; return; }
      c[k] = v === null ? null : Math.round(v * 1e6 / maal) / 1e6;
    }
    if (f.soort === "vast" && c.inkoop === null) { this._fout = "Vul de inkoopprijs per kWh in."; return; }
    if (f.soort === "vast" && f.dal && c.inkoop_dal === null) { this._fout = "Vul ook de inkoopprijs voor dal in, of kies enkeltarief."; return; }
    const rest = this._d.contracten.filter((x) => x.vanaf !== f.oud);
    if (rest.some((x) => x.vanaf === f.vanaf)) { this._fout = `Er is al een contract vanaf ${datum(f.vanaf)}. Pas dat aan of kies een andere datum.`; return; }
    this._bewaar([...rest, c]);
  }

  _veld(k, naam = VELDEN[k][0]) {
    const f = this._f, eenheid = VELDEN[k][1];
    return html`<label class="field"><span class="grow">${naam}<span class="sub"> ${eenheid === "€" ? "" : eenheid}</span></span>
      <span class="in">${eenheid === "€" ? html`<span class="sub">€</span>` : nothing}<input inputmode="decimal" .value=${f.tekst[k]} placeholder="–"
        @input=${(e) => { this._f = { ...f, tekst: { ...f.tekst, [k]: e.target.value } }; }}></span></label>`;
  }

  _seg(keuzes, nu, kies, label) {
    return html`<span class="seg" role="radiogroup" aria-label=${label}>${keuzes.map(([k, t]) => html`<button role="radio" type="button"
      aria-checked=${k === nu ? "true" : "false"} class=${k === nu ? "on" : ""} @click=${() => kies(k)}>${t}</button>`)}</span>`;
  }

  _formulier() {
    const f = this._f, zet = (d) => { this._f = { ...this._f, ...d }; };
    return html`<div class="form">
      <label class="field"><span class="grow">Geldt vanaf</span><input type="date" .value=${f.vanaf} @change=${(e) => zet({ vanaf: e.target.value })}></label>
      <label class="field"><span class="grow">Leverancier</span><input class="naam" maxlength="60" .value=${f.naam} @input=${(e) => zet({ naam: e.target.value })}></label>
      <div class="field wrap"><span class="grow">Soort</span>${this._seg([["vast", "vast of variabel"], ["dynamisch", "dynamisch"]], f.soort, (soort) => zet({ soort }), "Soort contract")}</div>
      ${f.soort === "vast" ? html`
        <div class="field wrap"><span class="grow">Tarief</span>${this._seg([[false, "enkel"], [true, "normaal en dal"]], f.dal, (dal) => zet({ dal }), "Tarief")}</div>
        <p class="hint">Prijzen per kWh, inclusief btw en energiebelasting.</p>
        ${this._veld("inkoop", f.dal ? "Inkoop normaal" : "Inkoop")}${f.dal ? this._veld("inkoop_dal") : nothing}
        ${this._veld("verkoop", f.dal ? "Vergoeding voor verkoop, normaal" : undefined)}${f.dal ? this._veld("verkoop_dal") : nothing}
        ${this._veld("verkoopkosten")}
        <p class="hint">Op je contract heten deze laatste terugleververgoeding en terugleverkosten.</p>`
      : html`<p class="hint">De prijs per kWh komt vanzelf uit Stroomprijzen, met de opslagen die je hierboven bij Stroomprijzen hebt ingesteld.</p>
        ${this._d.dynamisch_aan ? nothing : html`<p class="hint let">Zet daarvoor eerst Dynamische stroomprijzen tonen aan.</p>`}`}
      ${this._veld("vast_maand")}${this._veld("netbeheer_maand")}${this._veld("vermindering_maand")}
      <p class="hint">De vermindering energiebelasting is een vaste korting van de overheid, voor elk huis met een stroomaansluiting. Hij gaat van je kosten af.</p>
      <p class="hint">Alleen voor stroom, inclusief btw. Wat je leeg laat, telt niet mee. Netbeheerkosten verschillen per netbeheerder en aansluiting. Je vindt ze op je contract of rekening, soms als bedragen voor diensten van de distributiesysteembeheerder.</p>
      ${this._fout ? html`<p class="hint let" role="alert">${this._fout}</p>` : nothing}
      <div class="btns"><button class="btn" @click=${() => this._klaar()}><ha-icon icon="mdi:check"></ha-icon>Opslaan</button>
        <button class="btn quiet" @click=${() => { this._f = null; this._fout = ""; }}>Annuleren</button></div>
    </div>`;
  }

  _regel(c, i, lijst) {
    const ct = (v) => `${toon(v * 100, 3)} ct`, volgende = lijst[i - 1];           // lijst staat nieuwste eerst
    const prijs = c.soort === "dynamisch" ? "dynamisch, prijs van het moment"
      : `inkoop ${ct(c.inkoop)}${c.inkoop_dal !== null ? ` / dal ${ct(c.inkoop_dal)}` : ""}, verkoop ${ct((c.verkoop || 0) - (c.verkoopkosten || 0))}${
        c.verkoop_dal !== null ? ` / dal ${ct(c.verkoop_dal - (c.verkoopkosten || 0))}` : ""}`;
    const leeg = [["vast_maand", "vaste leveringskosten"], ["netbeheer_maand", "netbeheerkosten"], ["vermindering_maand", "vermindering energiebelasting (belastingkorting)"]]
      .filter(([k]) => c[k] === null).map(([, naam]) => naam);
    if (this._weg === c.vanaf) {
      return html`<div class="ask"><span>Contract vanaf ${datum(c.vanaf)} weghalen? De kosten van die periode worden dan opnieuw berekend met het contract ervoor.</span>
        <span class="btns"><button class="btn danger" @click=${() => this._bewaar(this._d.contracten.filter((x) => x !== c))}>Ja, weghalen</button>
        <button class="btn quiet" @click=${() => { this._weg = null; }}>Nee</button></span>
        ${this._fout ? html`<span class="hint let">${this._fout}</span>` : nothing}</div>`;
    }
    return html`<div class="item"><span class="grow"><span>${volgende ? `${datum(c.vanaf)} tot ${datum(volgende.vanaf)}` : `Vanaf ${datum(c.vanaf)}`}${c.naam ? html` <b>${c.naam}</b>` : nothing}</span>
        <span class="hint">${prijs}</span>
        ${leeg.length ? html`<span class="hint">Nog leeg: ${leeg.join(", ")}</span>` : nothing}</span>
      <button class="ib" aria-label="Aanpassen" title="Aanpassen" @click=${() => this._open(c)}><ha-icon icon="mdi:pencil-outline"></ha-icon></button>
      <button class="ib" aria-label="Weghalen" title="Weghalen" @click=${() => { this._weg = c.vanaf; this._fout = ""; }}><ha-icon icon="mdi:delete-outline"></ha-icon></button></div>`;
  }

  render() {
    const d = this._d;
    if (!d) return nothing;
    if (d.fout) return html`<section class="box"><h2>Stroomcontract</h2><p class="hint let">Lukt niet: ${d.fout}</p></section>`;
    const lijst = [...d.contracten].reverse();
    return html`<section class="box"><h2>Stroomcontract</h2>
      ${this._f ? this._formulier() : html`
        <p class="hint">Hiermee rekent Kosten uit wat je stroom kost. Verandert je tarief of stap je over, voeg dan een contract toe met de nieuwe datum. De kosten van eerder blijven zo kloppen.</p>
        ${lijst.map((c, i) => this._regel(c, i, lijst))}
        <div class="btns"><button class="btn" @click=${() => this._open(null)}><ha-icon icon="mdi:plus"></ha-icon>${lijst.length ? "Nieuw tarief of contract" : "Contract invullen"}</button>
          <button class="btn quiet" @click=${() => navigate("/slimhuis-kosten")}><ha-icon icon="mdi:currency-eur"></ha-icon>Naar Kosten</button></div>`}
    </section>`;
  }

  static styles = [baseStyles, css`
    :host { container-type: normal; }
    .field, .item { display: flex; align-items: center; gap: 12px; padding: 9px 0; border-bottom: 1px solid var(--msh-line); font-size: 14px; }
    .wrap { flex-wrap: wrap; }
    .grow { flex: 1; }
    .item .grow { display: flex; flex-direction: column; gap: 2px; }
    b { font-weight: 500; }
    .hint { font-size: 12.5px; color: var(--secondary-text-color); line-height: 1.4; margin: 8px 0; }
    .item .hint { margin: 0; }
    .let { color: var(--error-color, #d9604a); }
    input { font: inherit; font-size: 14px; height: 36px; border: 0; border-radius: 8px; padding: 0 10px; background: var(--msh-field);
      color: var(--primary-text-color); color-scheme: light dark; }
    input:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); }
    .in { display: inline-flex; align-items: center; gap: 6px; flex: none; }
    .in input { width: 92px; text-align: right; font-variant-numeric: tabular-nums; }
    .naam { width: 170px; }
    .seg { display: inline-flex; background: var(--msh-field); border-radius: 8px; padding: 3px; gap: 2px; flex: none; }
    .seg button { font: inherit; font-size: 13px; padding: 6px 11px; border-radius: 6px; border: 0; background: transparent; color: var(--secondary-text-color); cursor: pointer; }
    .seg button.on { background: var(--msh-card); color: var(--primary-text-color); box-shadow: 0 1px 2px rgba(0, 0, 0, .25); }
    .ib { border: 0; background: transparent; padding: 8px; border-radius: 6px; cursor: pointer; display: inline-flex; color: var(--secondary-text-color); }
    .ib:hover { background: rgba(127, 127, 127, .15); }
    .ib ha-icon { --mdc-icon-size: 20px; }
    .ask { padding: 12px; margin: 8px 0; border-radius: 10px; background: var(--msh-field); font-size: 14px; line-height: 1.4; }
  `];
}

if (!customElements.get("msh-contracten")) customElements.define("msh-contracten", MshContracten);
