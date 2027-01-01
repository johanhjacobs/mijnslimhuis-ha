// Mijn Slim Huis: blok Kosten op Systeem. De bewoner vult hier per ingangsdatum zijn tarieven in, of kiest zijn
// dynamische leverancier uit de lijst van mijnslimhuis.nl. Alleen als Kosten aan staat. De stroomprijzen en het dashboard Kosten rekenen daarmee
// (contracten.py). Een nieuw tarief is een nieuwe regel, dus oude kosten blijven staan.
// Daaronder Netbeheer: alleen kiezen welke netbeheerder je hebt, en vanaf wanneer (verhuisd). En Belasting, alleen om te zien.
import { LitElement, html, nothing, css } from "./lit.js";
import { num, fx, baseStyles, navigate, energyStatIds } from "./msh-common.js";

const datum = (iso) => { const [j, m, d] = iso.split("-").map(Number); return `${d}-${m}-${j}`; };
const eur = (v) => `€\u00a0${fx(v, 2)}`;
const vandaag = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };

// veld -> [naam, eenheid, decimalen, maal (van bewaard naar getoond)]
const CT = ["ct/kWh", 3, 100], EUR = ["€", 2, 1];
const VELDEN = {
  inkoop: ["Inkoop", ...CT], inkoop_dal: ["Inkoop dal", ...CT],
  verkoop: ["Vergoeding voor verkoop", ...CT], verkoop_dal: ["Vergoeding voor verkoop, dal", ...CT],
  verkoopkosten: ["Kosten voor verkoop", ...CT],
  opslag_inkoop: ["Inkoopopslag", ...CT], opslag_verkoop: ["Verkoopopslag", ...CT],
  btw: ["Btw", "%", 1, 1],
  vast_maand: ["Vaste leveringskosten per maand", ...EUR],
};
const AANSLUITING = { "1x10": "t/m 1x10A", "3x25": "t/m 3x25A (meeste huizen)", "3x35": "3x35A", "3x50": "3x50A", "3x63": "3x63A", "3x80": "3x80A" };
const PER_KWH = ["inkoop", "inkoop_dal", "verkoop", "verkoop_dal", "verkoopkosten"];
const DYNAMISCH = ["opslag_inkoop", "opslag_verkoop", "btw"];
const VAN_LIJST = ["opslag_inkoop", "opslag_verkoop", "vast_maand"];                    // en btw_verkoop en afrekening
const GASVERBRUIK = { "0-500": "Minder dan 500 m³", "500-4000": "500 tot 4000 m³ (meeste huizen)", "4000+": "Meer dan 4000 m³" };
const ANDERS = "anders";
/** Getal zoals getypt ("24,5") naar een getal; null als het leeg is, NaN als het geen getal is. */
const lees = (tekst) => {
  const t = String(tekst ?? "").trim().replace("−", "-");
  if (!t) return null;
  return /^-?\d*[.,]?\d+$/.test(t) ? parseFloat(t.replace(",", ".")) : NaN;
};
const toon = (v, dec) => (v === null || v === undefined ? "" : fx(v, dec).replace("−", "-").replace(/(,\d\d)0$/, "$1").replace(/,0+$/, ""));

class MshContracten extends LitElement {
  static properties = { hass: { attribute: false }, _d: { state: true }, _f: { state: true }, _weg: { state: true }, _n: { state: true }, _g: { state: true }, _gasmeter: { state: true }, _fout: { state: true } };

  updated() {
    if (this.hass && this._d === undefined) { this._d = null; this._laad(); }
  }

  async _laad() {
    energyStatIds(this.hass).then((e) => { this._gasmeter = !!e?.gas.length; });
    try { this._d = await this.hass.callWS({ type: "mijnslimhuis/contracten/lees" }); } catch (e) { this._d = { fout: e?.message || String(e) }; }
  }

  async _bewaar(lijst, wat = "contracten") {
    try {
      const r = await this.hass.callWS({ type: `mijnslimhuis/${wat}/bewaar`, [wat]: lijst });
      this._d = { ...this._d, [wat]: r[wat] };
      this._f = this._n = this._g = null; this._weg = null; this._fout = "";
    } catch (e) { this._fout = `Lukt niet: ${e?.message || e}`; }
  }

  /** Formulier openen: een bestaand contract, of een nieuw met wat we al weten. */
  _open(c) {
    const l = this._d.contracten, v = this._d.voorstel, vorige = l[l.length - 1];
    const basis = c || {
      vanaf: l.length ? vandaag() : `${vandaag().slice(0, 7)}-01`, soort: vorige?.soort || v.soort, naam: "",
    };
    const tekst = {};
    for (const k of Object.keys(VELDEN)) tekst[k] = this._tekst(k, basis[k]);
    this._fout = ""; this._weg = null; this._n = this._g = null;
    this._f = { oud: c?.vanaf || null, vanaf: basis.vanaf, soort: basis.soort, naam: basis.naam || "", dal: !!c && (c.inkoop_dal ?? c.verkoop_dal ?? null) !== null, tekst,
      leverancier: c?.leverancier || (c?.soort === "dynamisch" ? ANDERS : ""), btw_verkoop: !!basis.btw_verkoop, afrekening: basis.afrekening || "uur",
      leeg: c?.soort === "dynamisch" && c.opslag_inkoop === null };
  }

  _tekst(k, v) { return toon(v === null || v === undefined ? null : v * VELDEN[k][3], VELDEN[k][2]); }

  /** Wat de lijst van mijnslimhuis.nl zegt voor deze leverancier op de ingangsdatum. */
  _lijst(f) {
    const l = this._d.leveranciers.find((x) => x.id === f.leverancier)?.tarieven;
    return l && (l.findLast((t) => t.vanaf <= (f.vanaf || vandaag())) || l[0]);
  }

  /** Staan de bedragen in het formulier nog zoals in de lijst? */
  _volgtLijst(f, t = this._lijst(f)) {
    return !!t && f.btw_verkoop === t.btw_verkoop && f.afrekening === t.afrekening && VAN_LIJST.every((k) => f.tekst[k] === this._tekst(k, t[k]));
  }

  _uitLijst(f) {
    const t = this._lijst(f);
    if (!t) return f;
    return { ...f, leeg: false, btw_verkoop: t.btw_verkoop, afrekening: t.afrekening, tekst: { ...f.tekst, ...Object.fromEntries(VAN_LIJST.map((k) => [k, this._tekst(k, t[k])])) } };
  }

  /** Andere datum: bedragen die uit de lijst kwamen gaan mee, eigen bedragen blijven staan. */
  _vanaf(vanaf) {
    const f = this._f, nieuw = { ...f, vanaf };
    this._f = f.soort === "dynamisch" && this._volgtLijst(f) ? this._uitLijst(nieuw) : nieuw;
  }

  _klaar() {
    const f = this._f, c = { vanaf: f.vanaf, soort: f.soort, naam: f.naam.trim() };
    if (!f.vanaf) { this._fout = "Vul de ingangsdatum in."; return; }
    const dyn = f.soort === "dynamisch", eigen = f.leverancier === ANDERS;
    if (dyn && !f.leverancier) { this._fout = "Kies je leverancier."; return; }
    if (dyn) Object.assign(c, { leverancier: eigen ? null : f.leverancier, naam: eigen ? c.naam : "", btw_verkoop: f.btw_verkoop, afrekening: f.afrekening });
    for (const [k, [naam, , , maal]] of Object.entries(VELDEN)) {
      const weg = DYNAMISCH.includes(k) ? !dyn : PER_KWH.includes(k) && (f.soort !== "vast" || (k.endsWith("_dal") && !f.dal));
      const v = weg ? null : lees(f.tekst[k]);
      if (Number.isNaN(v)) { this._fout = `${naam}: dit is geen getal.`; return; }
      c[k] = v === null ? null : Math.round(v * 1e6 / maal) / 1e6;
    }
    if (dyn && !f.leeg && (c.opslag_inkoop === null || c.opslag_verkoop === null)) { this._fout = "Vul de opslagen in. Is er geen opslag, vul dan 0 in."; return; }
    if (f.soort === "vast" && c.inkoop === null) { this._fout = "Vul de inkoopprijs per kWh in."; return; }
    if (f.soort === "vast" && f.dal && c.inkoop_dal === null) { this._fout = "Vul ook de inkoopprijs voor dal in, of kies enkeltarief."; return; }
    const rest = this._d.contracten.filter((x) => x.vanaf !== f.oud);
    if (rest.some((x) => x.vanaf === f.vanaf)) { this._fout = `Er is al een contract vanaf ${datum(f.vanaf)}. Pas dat aan of kies een andere datum.`; return; }
    this._bewaar([...rest, c]);
  }

  /** Energiebelasting per kWh op deze datum; vóór de eerste bekende datum de eerste. */
  _belasting(iso) {
    const l = this._d.belasting;                                                     // oudste eerst
    return l.findLast((b) => b.vanaf <= (iso || vandaag())) || l[0];
  }

  /** Onder de inkoopprijs: wat het met energiebelasting samen is, zodat je het met je contract kunt vergelijken. */
  _metBelasting() {
    const f = this._f, j = this._belasting(f.vanaf), eb = j.energiebelasting * 100;
    const som = (k) => { const v = lees(f.tekst[k]); return v === null || Number.isNaN(v) ? null : `${toon(v + eb, 3)} ct`; };
    const n = som("inkoop"), dal = f.dal ? som("inkoop_dal") : null;
    return html`<p class="hint">De energiebelasting (${toon(eb, 3)} ct in ${j.vanaf.slice(0, 4)}) komt er vanzelf bij${
      n || dal ? html`: samen <b>${[n, dal && `dal ${dal}`].filter(Boolean).join(", ")}</b>` : nothing}. Staat op je contract alleen een prijs met energiebelasting? Trek die er dan af.</p>`;
  }

  _openNetbeheer(n) {
    const l = this._d.netbeheer, vorige = l[l.length - 1], c = this._d.contracten[0];
    const basis = n || { vanaf: l.length ? vandaag() : c?.vanaf || `${vandaag().slice(0, 7)}-01`, netbeheerder: vorige?.netbeheerder || "", aansluiting: vorige?.aansluiting || "3x25" };
    this._fout = ""; this._weg = null; this._f = this._g = null;
    this._n = { oud: n?.vanaf || null, vanaf: basis.vanaf, netbeheerder: basis.netbeheerder || "", aansluiting: basis.aansluiting };
  }

  _klaarNetbeheer() {
    const f = this._n;
    if (!f.vanaf) { this._fout = "Vul de ingangsdatum in."; return; }
    if (!f.netbeheerder) { this._fout = "Kies je netbeheerder."; return; }
    const n = { vanaf: f.vanaf, netbeheerder: f.netbeheerder, aansluiting: f.aansluiting };
    const rest = this._d.netbeheer.filter((x) => x.vanaf !== f.oud);
    if (rest.some((x) => x.vanaf === f.vanaf)) { this._fout = `Er is al een regel vanaf ${datum(f.vanaf)}. Pas die aan of kies een andere datum.`; return; }
    const ervoor = rest.findLast((x) => x.vanaf < f.vanaf);
    if (!f.oud && ervoor?.netbeheerder === f.netbeheerder && ervoor.aansluiting === f.aansluiting) { this._fout = "Deze netbeheerder heb je al. Een nieuwe regel is alleen nodig als je verhuist."; return; }
    this._bewaar([...rest, n], "netbeheer");
  }

  _openGas(g) {
    const l = this._d.gas, vorige = g || l[l.length - 1], basis = g || { vanaf: l.length ? vandaag() : this._d.contracten.at(-1)?.vanaf || `${vandaag().slice(0, 7)}-01` };
    this._fout = ""; this._weg = null; this._f = this._n = null;
    this._g = { oud: g?.vanaf || null, vanaf: basis.vanaf, naam: vorige?.naam ?? this._d.contracten.at(-1)?.naam ?? "", verbruik: vorige?.verbruik || "500-4000",
      netbeheerder: vorige?.netbeheerder || "", prijs: g ? toon(g.prijs * 100, 3) : "", vast: toon(vorige?.vast_maand, 2) };
  }

  _klaarGas() {
    const f = this._g, prijs = lees(f.prijs), vast = lees(f.vast);
    if (!f.vanaf) { this._fout = "Vul de ingangsdatum in."; return; }
    if (prijs === null) { this._fout = "Vul de gasprijs in."; return; }
    if (Number.isNaN(prijs)) { this._fout = "Gasprijs: dit is geen getal."; return; }
    if (prijs < 5) { this._fout = "De gasprijs is in centen per m³, bijvoorbeeld 55,4."; return; }
    if (Number.isNaN(vast)) { this._fout = "Vaste leveringskosten: dit is geen getal."; return; }
    const rest = this._d.gas.filter((x) => x.vanaf !== f.oud);
    if (rest.some((x) => x.vanaf === f.vanaf)) { this._fout = `Er is al een gasprijs vanaf ${datum(f.vanaf)}. Pas die aan of kies een andere datum.`; return; }
    this._bewaar([...rest, { vanaf: f.vanaf, naam: f.naam.trim(), prijs: Math.round(prijs * 1e4) / 1e6, vast_maand: vast, verbruik: f.verbruik, netbeheerder: f.netbeheerder || null }], "gas");
  }

  /** Netbeheerkosten voor gas op deze datum, per maand. Zonder eigen keuze geldt de netbeheerder van de stroom. */
  _gasNet(g) {
    const wie = g.netbeheerder || this._d.netbeheer.findLast((n) => n.vanaf <= g.vanaf)?.netbeheerder || "enexis";
    const n = this._d.netbeheerders.find((x) => x.id === wie), t = n.gas[g.verbruik], dag = g.vanaf > vandaag() ? g.vanaf : vandaag();
    return { naam: n.naam, bedrag: (t.findLast(([d]) => d <= dag) || t[0])[1] };
  }

  _formGas() {
    const f = this._g, zet = (d) => { this._g = { ...this._g, ...d }; }, kies = (...a) => this._kies(...a);
    const j = this._belasting(f.vanaf), eb = j.gasbelasting * 100, p = lees(f.prijs), net = f.vanaf && this._gasNet(f);
    const getal = (k, naam, eenheid, voor) => html`<label class="field"><span class="grow">${naam}<span class="sub"> ${eenheid}</span></span>
      <span class="in">${voor ? html`<span class="sub">${voor}</span>` : nothing}<input inputmode="decimal" .value=${f[k]} placeholder="–" @input=${(e) => zet({ [k]: e.target.value })}></span></label>`;
    return html`<div class="form">
      <label class="field"><span class="grow">Geldt vanaf</span><input type="date" .value=${f.vanaf} @change=${(e) => zet({ vanaf: e.target.value })}></label>
      <label class="field"><span class="grow">Leverancier</span><input class="naam" maxlength="60" .value=${f.naam} @input=${(e) => zet({ naam: e.target.value })}></label>
      ${getal("prijs", "Gasprijs", "ct/m³")}
      <p class="hint">Inclusief btw en zonder energiebelasting. De energiebelasting (${toon(eb, 3)} ct in ${j.vanaf.slice(0, 4)}) komt er vanzelf bij${
        p === null || Number.isNaN(p) ? nothing : html`: samen <b>${toon(p + eb, 3)} ct</b>`}. Staat op je contract alleen een prijs met energiebelasting? Trek die er dan af.</p>
      ${getal("vast", "Vaste leveringskosten per maand", "", "€")}
      <label class="field wrap"><span class="grow">Gasverbruik per jaar</span>${kies(f.verbruik, Object.entries(GASVERBRUIK), (verbruik) => zet({ verbruik }))}</label>
      <label class="field wrap"><span class="grow">Netbeheerder</span>${kies(f.netbeheerder || "zelfde", [["zelfde", "Dezelfde als voor stroom"], ...this._d.netbeheerders.map((x) => [x.id, x.naam])],
        (n) => zet({ netbeheerder: n === "zelfde" ? "" : n }))}</label>
      ${net ? html`<p class="hint">Netbeheerkosten voor gas: <b>${eur(net.bedrag)} per maand</b> bij ${net.naam}. Die komen er vanzelf bij.</p>` : nothing}
      ${this._fout ? html`<p class="hint let" role="alert">${this._fout}</p>` : nothing}
      <div class="btns"><button class="btn" @click=${() => this._klaarGas()}><ha-icon icon="mdi:check"></ha-icon>Opslaan</button>
        <button class="btn quiet" @click=${() => { this._g = null; this._fout = ""; }}>Annuleren</button></div>
    </div>`;
  }

  _regelGas(g, i, lijst) {
    const tot = lijst[i - 1]?.vanaf, sleutel = `g${g.vanaf}`, net = this._gasNet(g);
    if (this._weg === sleutel) return this._weghalen(`Gasprijs vanaf ${datum(g.vanaf)} weghalen?`, () => this._bewaar(this._d.gas.filter((x) => x !== g), "gas"));
    return html`<div class="item"><span class="grow"><span>${tot ? `${datum(g.vanaf)} tot ${datum(tot)}` : `Vanaf ${datum(g.vanaf)}`}${g.naam ? html` <b>${g.naam}</b>` : nothing}</span>
        <span class="hint">gasprijs zonder energiebelasting ${toon(g.prijs * 100, 3)}\u00a0ct per m³</span>
        <span class="hint">${g.vast_maand === null ? "Nog leeg: vaste leveringskosten" : `vaste leveringskosten ${eur(g.vast_maand)} per maand`}</span>
        <span class="hint">netbeheerkosten ${eur(net.bedrag)} per maand (${net.naam})</span></span>
      ${this._knoppen(sleutel, () => this._openGas(g))}</div>`;
  }

  /** Alleen voor wie gas heeft: een gasmeter in het Energiedashboard, of al eens een gasprijs ingevuld. */
  _gas() {
    const lijst = [...this._d.gas].reverse();
    if (!this._gasmeter && !lijst.length) return nothing;
    return html`<h3>Gas</h3>
      ${this._g ? this._formGas() : html`
        <p class="hint">Vul je gasprijs in, dan telt gas mee in Kosten. Nu alleen voor een vast of variabel contract.</p>
        ${lijst.map((g, i) => this._regelGas(g, i, lijst))}
        <div class="btns"><button class="btn" @click=${() => this._openGas(null)}><ha-icon icon="mdi:plus"></ha-icon>${lijst.length ? "Nieuwe gasprijs" : "Gasprijs invullen"}</button></div>`}`;
  }

  /** De bedragen van een netbeheerder tussen twee datums: "€ 39,65 per maand, vanaf 1-1-2027 € 45,85". */
  _bedragen(id, aansluiting, vanaf, tot) {
    const alle = this._d.netbeheerders.find((x) => x.id === id).tarieven[aansluiting];
    const begin = alle.findLast(([d]) => d <= vanaf) || alle[0];
    return [`${eur(begin[1])} per maand`, ...alle.filter(([d]) => d > begin[0] && d > vanaf && (!tot || d < tot)).map(([d, b]) => `vanaf ${datum(d)} ${eur(b)}`)].join(", ");
  }

  _formNetbeheer() {
    const f = this._n, zet = (d) => { this._n = { ...this._n, ...d }; }, kies = (...a) => this._kies(...a);
    return html`<div class="form">
      <label class="field"><span class="grow">Geldt vanaf</span><input type="date" .value=${f.vanaf} @change=${(e) => zet({ vanaf: e.target.value })}></label>
      <label class="field wrap"><span class="grow">Netbeheerder</span>${kies(f.netbeheerder, [["", "Kies"], ...this._d.netbeheerders.map((x) => [x.id, x.naam])], (netbeheerder) => zet({ netbeheerder }))}</label>
      <label class="field wrap"><span class="grow">Aansluiting</span>${kies(f.aansluiting, Object.entries(AANSLUITING), (aansluiting) => zet({ aansluiting }))}</label>
      ${f.netbeheerder && f.vanaf ? html`<p class="hint">Netbeheerkosten: <b>${this._bedragen(f.netbeheerder, f.aansluiting, f.vanaf)}</b>.</p>` : nothing}
      <p class="hint">Je netbeheerder staat op je energierekening. Hij hangt af van waar je woont, niet van je leverancier. De meeste huizen hebben 3x25A.</p>
      ${this._fout ? html`<p class="hint let" role="alert">${this._fout}</p>` : nothing}
      <div class="btns"><button class="btn" @click=${() => this._klaarNetbeheer()}><ha-icon icon="mdi:check"></ha-icon>Opslaan</button>
        <button class="btn quiet" @click=${() => { this._n = null; this._fout = ""; }}>Annuleren</button></div>
    </div>`;
  }

  _regelNetbeheer(n, i, lijst) {
    const tot = lijst[i - 1]?.vanaf, sleutel = `n${n.vanaf}`;                         // lijst staat nieuwste eerst
    if (this._weg === sleutel) return this._weghalen(`Netbeheerkosten vanaf ${datum(n.vanaf)} weghalen?`, () => this._bewaar(this._d.netbeheer.filter((x) => x !== n), "netbeheer"));
    const naam = this._d.netbeheerders.find((x) => x.id === n.netbeheerder)?.naam;
    const bedrag = naam ? this._bedragen(n.netbeheerder, n.aansluiting, n.vanaf, tot) : n.netbeheer_maand === null ? "nog leeg" : `${eur(n.netbeheer_maand)} per maand`;
    return html`<div class="item"><span class="grow"><span>${tot ? `${datum(n.vanaf)} tot ${datum(tot)}` : `Vanaf ${datum(n.vanaf)}`} <b>${naam || "Zelf ingevuld bedrag"}</b></span>
        <span class="hint">netbeheerkosten ${bedrag}</span>
        ${naam ? nothing : html`<span class="hint">Kies je netbeheerder, dan gaan de bedragen van elk jaar vanzelf.</span>`}</span>
      ${this._knoppen(sleutel, () => this._openNetbeheer(n), lijst.length > 1)}</div>`;
  }

  /** Wat de overheid vaststelt: dit jaar en eerder, en vanaf december ook het volgende jaar. */
  _overheid() {
    const nu = vandaag(), tot = nu.slice(5, 7) === "12" ? `${Number(nu.slice(0, 4)) + 1}-01-01` : nu;
    return [...this._d.belasting].reverse().filter((b) => b.vanaf <= tot).map((b) => html`<div class="item"><span class="grow">
      <span>Vanaf ${datum(b.vanaf)}</span>
      <span class="hint">belastingkorting ${eur(b.vermindering_maand)} per maand, energiebelasting ${toon(b.energiebelasting * 100, 3)} ct per kWh${this._gasmeter || this._d.gas.length ? `, gas ${toon(b.gasbelasting * 100, 3)} ct per m³` : ""}</span></span></div>`);
  }

  _weghalen(vraag, ja) {
    return html`<div class="ask"><span>${vraag}</span>
      <span class="btns"><button class="btn danger" @click=${ja}>Ja, weghalen</button>
      <button class="btn quiet" @click=${() => { this._weg = null; }}>Nee</button></span>
      ${this._fout ? html`<span class="hint let">${this._fout}</span>` : nothing}</div>`;
  }

  _knoppen(sleutel, open, weg = true) {
    return html`<button class="ib" aria-label="Aanpassen" title="Aanpassen" @click=${open}><ha-icon icon="mdi:pencil-outline"></ha-icon></button>
      ${weg ? html`<button class="ib" aria-label="Weghalen" title="Weghalen" @click=${() => { this._weg = sleutel; this._fout = ""; }}><ha-icon icon="mdi:delete-outline"></ha-icon></button>` : nothing}`;
  }

  _veld(k, naam = VELDEN[k][0], f = this._f, zet = (tekst) => { this._f = { ...f, tekst }; }, leeg = "–") {
    const eenheid = VELDEN[k][1];
    return html`<label class="field"><span class="grow">${naam}<span class="sub"> ${eenheid === "ct/kWh" ? eenheid : ""}</span></span>
      <span class="in">${eenheid === "€" ? html`<span class="sub">€</span>` : nothing}<input inputmode="decimal" .value=${f.tekst[k]} placeholder=${leeg}
        @input=${(e) => zet({ ...f.tekst, [k]: e.target.value })}>${eenheid === "%" ? html`<span class="sub">%</span>` : nothing}</span></label>`;
  }

  _seg(keuzes, nu, kies, label) {
    return html`<span class="seg" role="radiogroup" aria-label=${label}>${keuzes.map(([k, t]) => html`<button role="radio" type="button"
      aria-checked=${k === nu ? "true" : "false"} class=${k === nu ? "on" : ""} @click=${() => kies(k)}>${t}</button>`)}</span>`;
  }

  _naam(label) {
    return html`<label class="field"><span class="grow">${label}</span><input class="naam" maxlength="60" .value=${this._f.naam} @input=${(e) => { this._f = { ...this._f, naam: e.target.value }; }}></label>`;
  }

  _kies(waarde, keuzes, bij) {
    return html`<select @change=${(e) => bij(e.target.value)}>${keuzes.map(([k, t]) => html`<option value=${k} ?selected=${k === waarde} ?disabled=${!k}>${t}</option>`)}</select>`;
  }

  /** Dynamisch: de leverancier kiezen vult de rest in; alles is aan te passen. */
  _dynamisch(zet) {
    const f = this._f, t = this._lijst(f), lijst = this._d.leveranciers.map((x) => [x.id, x.naam]);
    // niet meer in de lijst: wel laten staan wat gekozen was
    if (f.leverancier && f.leverancier !== ANDERS && !t) lijst.push([f.leverancier, f.naam || f.leverancier]);
    return html`
      <label class="field wrap"><span class="grow">Leverancier</span>${this._kies(f.leverancier, [["", "Kies"], ...lijst, [ANDERS, "Andere leverancier"]],
        (leverancier) => { this._f = this._uitLijst({ ...this._f, leverancier, leeg: false }); })}</label>
      ${!f.leverancier ? html`<p class="hint">Kies je leverancier, dan vullen we zijn opslagen en vaste leveringskosten in.</p>` : html`
        ${f.leverancier === ANDERS ? this._naam("Naam") : nothing}
        <p class="hint">${t ? "De opslagen en de vaste leveringskosten komen van mijnslimhuis.nl/stroomtarieven. Klopt iets niet met je contract, pas het dan aan. Jouw bedragen blijven dan staan."
          : "Je vindt de opslagen op je contract, vaak als inkoopvergoeding. Vul ze in per kWh, inclusief btw en zonder energiebelasting."}</p>
        ${f.leeg ? html`<p class="hint">De opslagen zijn hier leeg: we rekenen met de prijzen die toen zijn bewaard.</p>` : nothing}
        ${this._veld("opslag_inkoop")}${this._veld("opslag_verkoop")}
        <p class="hint">Dit komt boven op de beursprijs. Houdt je leverancier bij verkoop iets in, zet er dan een min voor.</p>
        ${this._veld("btw", undefined, undefined, undefined, toon(this._d.btw, 1))}
        <div class="field wrap"><span class="grow">Btw ook over verkoop</span>${this._seg([[true, "ja"], [false, "nee"]], f.btw_verkoop, (btw_verkoop) => zet({ btw_verkoop }), "Btw ook over verkoop")}</div>
        <div class="field wrap"><span class="grow">Prijs per</span>${this._seg([["uur", "uur"], ["kwartier", "kwartier"]], f.afrekening, (afrekening) => zet({ afrekening }), "Prijs per")}</div>`}`;
  }

  _formulier() {
    const f = this._f, zet = (d) => { this._f = { ...this._f, ...d }; };
    return html`<div class="form">
      <label class="field"><span class="grow">Geldt vanaf</span><input type="date" .value=${f.vanaf} @change=${(e) => this._vanaf(e.target.value)}></label>
      <div class="field wrap"><span class="grow">Soort</span>${this._seg([["vast", "vast of variabel"], ["dynamisch", "dynamisch"]], f.soort, (soort) => zet({ soort }), "Soort contract")}</div>
      ${f.soort === "vast" ? html`
        ${this._naam("Leverancier")}
        <div class="field wrap"><span class="grow">Tarief</span>${this._seg([[false, "enkel"], [true, "normaal en dal"]], f.dal, (dal) => zet({ dal }), "Tarief")}</div>
        <p class="hint">Prijzen per kWh, inclusief btw en zonder energiebelasting.</p>
        ${this._veld("inkoop", f.dal ? "Inkoop normaal" : "Inkoop")}${f.dal ? this._veld("inkoop_dal") : nothing}
        ${this._metBelasting()}
        ${this._veld("verkoop", f.dal ? "Vergoeding voor verkoop, normaal" : undefined)}${f.dal ? this._veld("verkoop_dal") : nothing}
        ${this._veld("verkoopkosten")}
        <p class="hint">Op je contract heten deze laatste terugleververgoeding en terugleverkosten.</p>`
      : this._dynamisch(zet)}
      ${f.soort === "vast" || f.leverancier ? html`${this._veld("vast_maand")}
        <p class="hint">Alleen voor stroom, inclusief btw. Netbeheerkosten en belasting komen er vanzelf bij.</p>` : nothing}
      ${f.soort === "dynamisch" && this._lijst(f) && !this._volgtLijst(f) ? html`<div class="btns"><button class="btn quiet" @click=${() => { this._f = this._uitLijst(this._f); }}><ha-icon icon="mdi:auto-fix"></ha-icon>Bedragen van mijnslimhuis.nl invullen</button></div>` : nothing}
      ${this._fout ? html`<p class="hint let" role="alert">${this._fout}</p>` : nothing}
      <div class="btns"><button class="btn" @click=${() => this._klaar()}><ha-icon icon="mdi:check"></ha-icon>Opslaan</button>
        <button class="btn quiet" @click=${() => { this._f = null; this._fout = ""; }}>Annuleren</button></div>
    </div>`;
  }

  _regel(c, i, lijst) {
    const ct = (v) => `${toon(v * 100, 3)}\u00a0ct`, volgende = lijst[i - 1];           // lijst staat nieuwste eerst
    const prijs = c.soort === "dynamisch" ? (c.opslag_inkoop === null ? "dynamisch, met de prijzen die toen zijn bewaard"
      : `dynamisch per ${c.afrekening || "uur"}, inkoopopslag ${ct(c.opslag_inkoop)}, verkoopopslag ${ct(c.opslag_verkoop)}`)
      : `inkoop zonder energiebelasting ${ct(c.inkoop)}${c.inkoop_dal !== null ? ` / dal ${ct(c.inkoop_dal)}` : ""}, verkoop ${ct((c.verkoop || 0) - (c.verkoopkosten || 0))}${
        c.verkoop_dal !== null ? ` / dal ${ct(c.verkoop_dal - (c.verkoopkosten || 0))}` : ""}`;
    if (this._weg === c.vanaf) {
      return this._weghalen(`Contract vanaf ${datum(c.vanaf)} weghalen? De kosten van die periode worden dan opnieuw berekend met het contract ervoor.`,
        () => this._bewaar(this._d.contracten.filter((x) => x !== c)));
    }
    return html`<div class="item"><span class="grow"><span>${volgende ? `${datum(c.vanaf)} tot ${datum(volgende.vanaf)}` : `Vanaf ${datum(c.vanaf)}`}${c.naam ? html` <b>${c.naam}</b>` : nothing}</span>
        <span class="hint">${prijs}</span>
        ${c.vast_maand !== null ? html`<span class="hint">vaste leveringskosten ${eur(c.vast_maand)} per maand</span>`
          : html`<span class="hint">Nog leeg: vaste leveringskosten</span>`}</span>
      ${this._knoppen(c.vanaf, () => this._open(c))}</div>`;
  }

  render() {
    const d = this._d;
    if (!d) return nothing;
    if (d.fout) return html`<section class="box"><h2>Kosten</h2><p class="hint let">Lukt niet: ${d.fout}</p></section>`;
    const lijst = [...d.contracten].reverse(), net = [...d.netbeheer].reverse();
    const dyn = d.contracten.some((c) => c.soort === "dynamisch");
    return html`<section class="box"><h2>Kosten</h2>
      <p class="hint">${d.dynamisch_aan ? "Hiermee rekenen we je stroomprijs en je kosten uit." : "Hiermee rekent Kosten uit wat je energie kost."}
        Verandert er iets, voeg dan een regel toe met de nieuwe datum. Eerdere dagen houden zo hun eigen tarief.</p>
      <h3>Energieleverancier</h3>
      ${this._f ? this._formulier() : html`
        <p class="hint">Wat je leverancier bepaalt. Nieuwe regel als je tarief verandert of je overstapt.</p>
        ${d.dynamisch_aan && !dyn ? html`<p class="hint">Je hebt nog geen dynamisch contract ingevuld. Zolang rekent je stroomprijs met wat er bij Stroomprijzen stond.</p>` : nothing}
        ${lijst.map((c, i) => this._regel(c, i, lijst))}
        <div class="btns"><button class="btn" @click=${() => this._open(null)}><ha-icon icon="mdi:plus"></ha-icon>${lijst.length ? "Nieuw tarief of contract" : "Energieleverancier invullen"}</button></div>`}
      <slot></slot>
      ${this._gas()}
      <h3>Netbeheer</h3>
      ${this._n ? this._formNetbeheer() : html`
        <p class="hint">Kies welke netbeheerder je hebt. De bedragen van elk jaar komen vanzelf. Verhuis je, voeg dan een regel toe.</p>
        ${net.map((n, i) => this._regelNetbeheer(n, i, net))}
        <div class="btns"><button class="btn" @click=${() => this._openNetbeheer(null)}><ha-icon icon="mdi:plus"></ha-icon>${net.length ? "Verhuisd? Nieuwe regel" : "Netbeheerder kiezen"}</button></div>`}
      <h3>Belasting</h3>
      <p class="hint">Stelt de overheid vast, voor elk huis gelijk. Dit gaat vanzelf.</p>
      ${this._overheid()}
      <div class="btns"><button class="btn quiet" @click=${() => navigate("/slimhuis-kosten")}><ha-icon icon="mdi:currency-eur"></ha-icon>Naar dashboard Kosten</button></div>
    </section>`;
  }

  static styles = [baseStyles, css`
    :host { container-type: normal; }
    .field, .item { display: flex; align-items: center; gap: 12px; padding: 9px 0; border-bottom: 1px solid var(--msh-line); font-size: 14px; }
    .wrap { flex-wrap: wrap; }
    .grow { flex: 1; }
    .wrap > .grow { min-width: max-content; }
    .item .grow { display: flex; flex-direction: column; gap: 2px; }
    b { font-weight: 500; }
    h3 { margin: 18px 0 0; font-size: 14px; font-weight: 500; }
    .hint { font-size: 12.5px; color: var(--secondary-text-color); line-height: 1.4; margin: 8px 0; }
    .item .hint { margin: 0; }
    .let { color: var(--error-color, #d9604a); }
    input { font: inherit; font-size: 14px; height: 36px; border: 0; border-radius: 8px; padding: 0 10px; background: var(--msh-field);
      color: var(--primary-text-color); color-scheme: light dark; }
    select { font: inherit; font-size: 14px; height: 36px; max-width: 100%; border: 0; border-radius: 8px; padding: 0 8px; background: var(--msh-field);
      color: var(--primary-text-color); color-scheme: light dark; }
    select option { background: var(--msh-card); color: var(--primary-text-color); }
    input:focus-visible, select:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); }
    .in { display: inline-flex; align-items: center; gap: 6px; flex: none; }
    .in input { width: 92px; text-align: right; font-variant-numeric: tabular-nums; }
    .naam { width: 170px; }
    slot { display: block; margin-top: 12px; }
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
