// Mijn Slim Huis: dashboard Kosten als één kaart. Wat de stroom kost per maand en per dag; klik op een dag voor de kwartieren.
// Al het rekenwerk doet de integratie (kosten.py); de tarieven vult de bewoner in op Systeem (msh-contracten.js).
import { LitElement, html, svg, nothing, css } from "./lit.js";
import { BUY, SELL, blokje, ruil, stapel, fx, timeFmt, baseStyles, followConfig, navigate } from "./msh-common.js";

const VASTE = "#8a94a0", KWARTIER = 900;
const MAANDEN = ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september", "oktober", "november", "december"];
const WEEK = ["zo", "ma", "di", "wo", "do", "vr", "za"];
const euro = (v, d = 2) => { const t = fx(Math.abs(v), d); return `€ ${v < 0 && /[1-9]/.test(t) ? "−" : ""}${t}`; };
const kwh = (v) => fx(v, Math.abs(v) < 10 ? 2 : 1);
const ct = (v) => (v === null ? "–" : fx(v * 100, 1));
// datums zonder tijd rekenen we in UTC, dan speelt zomertijd geen rol
const D = (iso) => new Date(`${iso}T00:00:00Z`);
const iso = (d) => d.toISOString().slice(0, 10);
const plusDag = (i, n) => { const d = D(i); d.setUTCDate(d.getUTCDate() + n); return iso(d); };
const plusMaand = (i, n) => { const d = D(i); return iso(new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + n, 1))); };
const dagNaam = (i) => { const d = D(i); return `${WEEK[d.getUTCDay()]} ${d.getUTCDate()} ${MAANDEN[d.getUTCMonth()]}`; };
const datum = (i) => { const [j, m, d] = i.split("-").map(Number); return `${d}-${m}-${j}`; };
/** Is er voor (een deel van) deze dag of periode een bedrag? Ontbreken alle metingen, dan zijn er alleen vaste kosten. */
const bekend = (d) => d.kwartieren > d.zonder_tarief || (!d.kwartieren && d.vast_eur !== 0);
/** De kWh die bij het bedrag horen; is er geen enkel bedrag, dan alles. */
const kwhBij = (d, soort) => d[soort] - (bekend(d) ? d[`${soort}_zonder`] : 0);
const netto = (d) => d.inkoop_eur - d.verkoop_eur + d.vast_eur;

class MshKostenCard extends LitElement {
  static properties = {
    hass: { attribute: false }, _config: { state: true },
    _zicht: { state: true },       // {soort: "maand" | "jaar" | "dag", begin: iso}
    _data: { state: true }, _hover: { state: true }, _fout: { state: true },
  };

  constructor() { super(); this._hover = null; this._data = null; }
  setConfig(config) { this._config = config || {}; }
  getCardSize() { return 12; }

  connectedCallback() {
    super.connectedCallback();
    // elk kwartier komt er één bij; ook verversen als je terugkomt op de pagina
    this._klok = setInterval(() => this._laad(), 5 * 60000);
    this._zichtbaar = () => { if (!document.hidden) this._laad(); };
    document.addEventListener("visibilitychange", this._zichtbaar);
    if (this._zicht) this._laad();
  }
  disconnectedCallback() {
    super.disconnectedCallback();
    clearInterval(this._klok); clearTimeout(this._weg);
    document.removeEventListener("visibilitychange", this._zichtbaar);
  }
  updated() {
    followConfig(this, "slimhuis-kosten");
    if (this.hass && !this._zicht) this._ga("maand", `${this._vandaag.slice(0, 7)}-01`);
  }

  get _vandaag() { return timeFmt(this.hass).day(Date.now()); }

  _ga(soort, begin) {
    this._zicht = { soort, begin }; this._hover = null; this._laad();
    if (this.getBoundingClientRect().top < 0) this.scrollIntoView({ block: "start" });     // onderaan op een dag getikt
  }

  async _laad() {
    const z = this._zicht;
    if (!z || !this.hass) return;
    const type = `mijnslimhuis/kosten/${z.soort === "dag" ? "dag" : "periode"}`;
    const vraag = z.soort === "dag" ? { dag: z.begin }
      : { van: z.begin, tot: plusMaand(z.begin, z.soort === "jaar" ? 12 : 1), per: z.soort === "jaar" ? "maand" : "dag" };
    try {
      const data = await this.hass.callWS({ type, ...vraag });
      if (this._zicht === z) { this._data = { z, ...data }; this._fout = ""; }
    } catch (e) { if (this._zicht === z) this._fout = e?.message || String(e); }
  }

  // ---------- kop ----------

  _titel() {
    const { soort, begin } = this._zicht, d = D(begin);
    if (soort === "jaar") return String(d.getUTCFullYear());
    if (soort === "maand") return `${MAANDEN[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
    return begin === this._vandaag ? `vandaag, ${dagNaam(begin)}` : dagNaam(begin);
  }

  _kop() {
    const { soort, begin } = this._zicht, nu = this._vandaag;
    const stap = (n) => (soort === "dag" ? plusDag(begin, n) : plusMaand(begin, soort === "jaar" ? 12 * n : n));
    const eerste = this._data?.eerste ?? this._eerste;
    if (eerste) this._eerste = eerste;
    const terug = !eerste || begin > eerste, verder = stap(1) <= nu;
    const kies = (s) => {
      if (s === soort) return;
      if (s === "jaar") this._ga("jaar", `${begin.slice(0, 4)}-01-01`);
      else if (s === "maand") this._ga("maand", soort === "dag" ? `${begin.slice(0, 7)}-01` : begin.slice(0, 4) === nu.slice(0, 4) ? `${nu.slice(0, 7)}-01` : `${begin.slice(0, 4)}-12-01`);
      else this._ga("dag", begin.slice(0, 7) === nu.slice(0, 7) || soort === "jaar" ? nu : begin);
    };
    return html`<div class="head">
      <div class="nav"><button aria-label="Vorige" ?disabled=${!terug} @click=${() => this._ga(soort, stap(-1))}><ha-icon icon="mdi:chevron-left"></ha-icon></button>
        <h2>${this._titel()}</h2>
        <button aria-label="Volgende" ?disabled=${!verder} @click=${() => this._ga(soort, stap(1))}><ha-icon icon="mdi:chevron-right"></ha-icon></button></div>
      <span class="seg" role="radiogroup" aria-label="Periode">${[["dag", "dag"], ["maand", "maand"], ["jaar", "jaar"]].map(([k, t]) => html`<button role="radio"
        aria-checked=${k === soort ? "true" : "false"} class=${k === soort ? "on" : ""} @click=${() => kies(k)}>${t}</button>`)}</span>
    </div>`;
  }

  _cijfers(t) {
    const weet = bekend(t);
    const vak = (kleur, naam, bedrag, sub) => html`<div class="cijfer"><span class="lab">${blokje(kleur)}${naam}</span>
      <span class="mid">${weet ? bedrag : "–"}</span><span class="sub">${sub}</span></div>`;
    return html`<div class="cijfers">
      <div class="cijfer samen"><span class="lab">${netto(t) < 0 ? "Samen verdiend" : "Samen"}${!weet ? "" : !this._data.contracten ? ", met dynamische prijzen"
        : t.voor_contract ? `, vanaf ${datum(this._data.vanaf)}` : ""}</span><span class="big">${weet ? euro(Math.abs(netto(t))) : "–"}</span></div>
      ${vak(BUY, "Inkoop", euro(t.inkoop_eur), `${kwh(kwhBij(t, "inkoop"))} kWh`)}
      ${vak(SELL, "Verkoop", euro(-t.verkoop_eur), `${kwh(kwhBij(t, "verkoop"))} kWh`)}
      ${vak(VASTE, "Vaste kosten", euro(t.vast_eur), t.vast_eur < 0 ? "vermindering is hoger" : t.vast_eur ? "na vermindering" : "niet ingevuld")}
    </div>`;
  }

  /** Wat er ontbreekt of geschat is. Alleen tonen wat speelt. */
  _meldingen(t, begin) {
    const d = this._data, uit = [];
    const uren = (n) => (n < 4 ? `${n * 15} minuten` : `${fx(n / 4, n % 4 && n < 40 ? 1 : 0)} uur`);
    const knop = html`<button class="link" @click=${() => navigate(this._config.systeem_url || "/slimhuis-systeem")}>Naar Stroomcontract op Systeem</button>`;
    if (!d.contracten) {
      // zonder contract rekenen we met de bewaarde dynamische prijzen: bij een vast of variabel contract klopt dat niet
      uit.push(t.kwartieren > t.zonder_tarief
        ? html`<b>Deze bedragen zijn gerekend met dynamische prijzen.</b> Heb je een vast of variabel contract, dan kloppen ze niet. Vul je contract in, dan tellen ook de vaste kosten mee. ${knop}`
        : html`<b>Vul je contract in.</b> Dan zie je hier ook wat je stroom kost. ${knop}`);
    }
    const buiten = `De ${kwh(t.inkoop_zonder)} kWh inkoop${t.verkoop_zonder >= 0.005 ? ` en ${kwh(t.verkoop_zonder)} kWh verkoop` : ""} zonder prijs ${
      bekend(t) ? "tellen niet mee in de bedragen hierboven" : "hebben dus nog geen bedrag"}.`;
    if (t.voor_contract) uit.push(html`<b>Vóór ${datum(d.vanaf)} is er geen contract ingevuld.</b> ${buiten} Voeg je vorige contract toe, dan rekenen we die dagen ook uit. ${knop}`);
    else if (t.zonder_tarief && (d.contracten || bekend(t))) uit.push(html`<b>Van ${uren(t.zonder_tarief)} is de prijs niet bekend.</b> ${buiten}
      ${d.contracten && !d.dynamisch_aan ? html`Zet Dynamische stroomprijzen tonen aan op Systeem. ${knop}` : nothing}`);
    if (t.ontbreekt) uit.push(html`<b>Van ${uren(t.ontbreekt)} zijn er geen metingen.</b> Het echte bedrag is dus hoger of lager.`);
    if (t.geschat) uit.push(html`Van ${uren(t.geschat)} is het verbruik geschat: het totaal klopt, de verdeling over de kwartieren niet precies.`);
    if (t.klok) uit.push(html`Je meter geeft normaal en dal niet apart door. We rekenen dal van 23:00 tot 07:00 en in het weekend.`);
    if (begin < "2027-01-01") uit.push(html`Tot 2027 wordt verkoop op je rekening verrekend met inkoop (salderen). Dat zit hier niet in.`);
    return uit.length ? html`<div class="meldingen">${uit.map((m) => html`<div class="alert warn"><ha-icon icon="mdi:information-outline"></ha-icon><span>${m}</span></div>`)}</div>` : nothing;
  }

  // ---------- grafiek ----------

  /** Staven rond nul. H = [{delen: [[bedrag, kleur]], netto}] of null waar niets is. */
  _staven(H, { assen, label, klik, streep, hoogte = 220 }) {
    const W = 1000, top = 6;
    const som = (h, s) => (h ? h.delen.reduce((a, [v]) => (v * s > 0 ? a + Math.abs(v) : a), 0) : 0);
    const op = Math.max(0, ...H.map((h) => som(h, 1))), neer = Math.max(0, ...H.map((h) => som(h, -1)));
    const bereik = Math.max(op + neer, 0.004), ruw = bereik / 4, mag = 10 ** Math.floor(Math.log10(ruw));
    const stap = [1, 2, 5, 10].map((k) => k * mag).find((k) => k >= ruw * 0.999);
    const ymax = Math.max(Math.ceil(op / stap - 1e-9), neer ? 0 : 1) * stap, ymin = -Math.ceil(neer / stap - 1e-9) * stap;
    const y = (v) => top + (ymax - v) / (ymax - ymin) * (hoogte - 2 * top), bw = W / H.length, tussen = H.length > 60 ? 0.06 : 0.14;
    const lijnen = []; for (let v = ymin; v <= ymax + stap / 100; v += stap) lijnen.push(Math.abs(v) < stap / 100 ? 0 : v);
    const dec = stap >= 1 ? 0 : stap >= 0.1 ? 1 : stap >= 0.01 ? 2 : 3;
    const wijs = (e) => {
      const r = e.currentTarget.getBoundingClientRect(), i = Math.max(0, Math.min(H.length - 1, Math.floor((e.clientX - r.left) / r.width * H.length)));
      clearTimeout(this._weg); this._hover = H[i] ? i : null;
    };
    const los = (e) => {
      clearTimeout(this._weg);
      if (e.pointerType === "mouse") { if (e.type === "pointerleave") this._hover = null; } else this._weg = setTimeout(() => { this._hover = null; }, 2000);
    };
    return html`<div class="plot"><div class="yax" style="height:${hoogte}px">${lijnen.map((v) => html`<span style="top:${y(v)}px">${euro(v, dec)}</span>`)}</div>
      <div class="area"><div class="staven ${H.length > 60 ? "fijn" : ""}"><svg viewBox="0 0 ${W} ${hoogte}" preserveAspectRatio="none" style="height:${hoogte}px" class=${klik ? "klik" : ""} role="img" aria-label=${label}
        @pointermove=${wijs} @pointerdown=${wijs} @pointerup=${los} @pointercancel=${los} @pointerleave=${los} @click=${() => klik && this._hover !== null && klik(this._hover)}>
        <defs><pattern id="geen" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="3" height="8" fill="var(--secondary-text-color)"></rect></pattern></defs>
        ${lijnen.map((v) => svg`<line x1="0" x2=${W} y1=${y(v)} y2=${y(v)} stroke="var(--msh-line)" stroke-width=${v === 0 ? 1.5 : 1} vector-effect="non-scaling-stroke"></line>`)}
        ${H.map((h, i) => {
          if (!h) return nothing;
          const x = (i + tussen) * bw, w = bw * (1 - 2 * tussen);
          return h.leeg ? svg`<rect x=${x} width=${w} y=${top} height=${hoogte - 2 * top} fill="url(#geen)" opacity=${this._hover === i ? 0.4 : 0.18}></rect>` : nothing;
        })}</svg><div class="balken">${H.map((h, i) => {
          if (!h || h.leeg) return nothing;
          const links = (i + tussen) / H.length * 100, breed = (1 - 2 * tussen) / H.length * 100, vaag = this._hover !== null && this._hover !== i;
          return stapel(h.delen, { y, hoogte, links, breed, vaag });
        })}<b class="nul" style="top:${y(0) / hoogte * 100}%"></b>${streep ? this._lijn(H, y, hoogte) : nothing}</div></div>
        <div class="xax">${assen.map(([deel, t]) => html`<span style="left:${deel * 100}%">${t}</span>`)}</div></div></div>`;
  }

  /** Samen als lijn met een punt per dag of maand; onderbroken waar geen bedrag bekend is. */
  _lijn(H, y, hoogte) {
    let pad = "", los = true;
    H.forEach((h, i) => {
      if (!h || h.leeg) { los = true; return; }
      pad += `${los ? "M" : "L"}${(i + 0.5) / H.length * 1000} ${y(h.netto)}`; los = false;
    });
    return html`<svg class="samenlijn" viewBox="0 0 1000 ${hoogte}" preserveAspectRatio="none" aria-hidden="true">
      <path class="rand" d=${pad || "M0 0"} vector-effect="non-scaling-stroke"></path><path d=${pad || "M0 0"} vector-effect="non-scaling-stroke"></path></svg>
      ${H.map((h, i) => (h && !h.leeg ? html`<i class="punt ${this._hover === i ? "aan" : ""}" style="left:${(i + 0.5) / H.length * 100}%;top:${y(h.netto) / hoogte * 100}%"></i>` : nothing))}`;
  }

  /** Bedragen van de hele periode; hv = wat er wordt aangewezen. De plek van alles blijft gelijk, zie ruil(). */
  _legenda(t, hv, { samen = false, geen = false } = {}) {
    if (!bekend(t)) return html`<div class="legend"><span><i class="geen"></i>${ruil("geen prijs", hv && `geen prijs, ${kwh(hv.inkoop || 0)} kWh inkoop`)}</span></div>`;
    const zonder = hv && !(hv.bekend ?? bekend(hv)), nu = hv && !zonder ? hv : null, bedrag = (f) => ruil(euro(f(t)), nu && euro(f(nu)));
    return html`<div class="legend ${zonder ? "zonder" : ""}">${geen ? html`<span><i class="geen"></i>geen prijs</span>` : nothing}
      <span>${blokje(BUY)}inkoop ${bedrag((d) => d.inkoop_eur)}</span><span>${blokje(SELL)}verkoop ${bedrag((d) => -d.verkoop_eur)}</span>
      ${t.vast_eur ? html`<span>${blokje(VASTE)}vast ${bedrag((d) => d.vast_eur || 0)}</span>` : nothing}${samen ? html`<span><i class="lijn"></i>samen ${bedrag(netto)}</span>` : nothing}${
      zonder ? html`<span class="melding"><i class="geen"></i>geen prijs, ${kwh(hv.inkoop || 0)} kWh inkoop</span>` : nothing}</div>`;
  }

  // ---------- maand en jaar ----------

  _periode() {
    const { items, z } = this._data, jaar = z.soort === "jaar";
    if (!items.length) return html`<section class="box">${this._kop()}<p class="leeg">Hier zijn nog geen metingen van.</p></section>`;
    const t = {};
    for (const k of Object.keys(items[0])) if (k !== "begin") t[k] = items.reduce((a, d) => a + d[k], 0);
    const plek = new Map(items.map((d) => [d.begin, d])), tot = plusMaand(z.begin, jaar ? 12 : 1), H = [];
    for (let b = z.begin; b < tot; b = jaar ? plusMaand(b, 1) : plusDag(b, 1)) {
      const d = plek.get(b);
      H.push(d ? { d, leeg: !bekend(d), netto: netto(d), delen: [[d.inkoop_eur, BUY], [d.vast_eur, VASTE], [-d.verkoop_eur, SELL]] } : null);
    }
    const open = (d) => this._ga(jaar ? "maand" : "dag", d.begin), hv = this._hover !== null ? H[this._hover]?.d : null;
    const naam = (d) => (jaar ? MAANDEN[D(d.begin).getUTCMonth()] : dagNaam(d.begin));
    const langste = items.map(naam).reduce((a, b) => (b.length > a.length ? b : a), "");
    const assen = H.map((_, i) => [(i + 0.5) / H.length, jaar ? MAANDEN[i][0].toUpperCase() : i + 1]).filter((_, i) => jaar || i === 0 || (i + 1) % 5 === 0);
    const teken = (d) => (d.ontbreekt || d.zonder_tarief ? html`<span class="onv" title="Niet compleet">*</span>` : nothing);
    return html`<section class="box">${this._kop()}${this._cijfers(t)}</section>
      ${this._meldingen(t, z.begin)}
      <section class="box"><div class="head"><h2>${ruil(jaar ? "Per maand" : "Per dag", hv && naam(hv), langste)}</h2>${this._legenda(t, hv, { samen: true, geen: items.some((d) => !bekend(d)) })}</div>
        ${this._staven(H, { assen, streep: true, label: `Kosten ${jaar ? "per maand" : "per dag"} in ${this._titel()}`, klik: (i) => H[i] && open(H[i].d) })}
        <p class="hint">Tik op een ${jaar ? "maand voor de dagen" : "dag voor de kwartieren"}.</p></section>
      <section class="box"><div class="tabel" role="table">
        <div class="rij kop" role="row"><span>${jaar ? "Maand" : "Dag"}</span><span>Inkoop</span><span>Verkoop</span><span class="breed">Vast</span><span>Samen</span></div>
        ${[...items].reverse().map((d) => html`<button class="rij" role="row" @click=${() => open(d)}><span>${naam(d)}${teken(d)}</span>
          <span>${bekend(d) ? euro(d.inkoop_eur) : "–"}<small>${kwh(kwhBij(d, "inkoop"))} kWh</small></span><span>${bekend(d) ? euro(-d.verkoop_eur) : "–"}<small>${kwh(kwhBij(d, "verkoop"))} kWh</small></span>
          <span class="breed">${bekend(d) ? euro(d.vast_eur) : "–"}</span><span class="s">${bekend(d) ? euro(netto(d)) : html`<span class="gp">geen prijs</span>`}</span></button>`)}
      </div>${items.some((d) => d.ontbreekt || d.zonder_tarief) ? html`<p class="hint">* niet compleet: er ontbreken metingen of prijzen.</p>` : nothing}</section>`;
  }

  // ---------- één dag ----------

  _dag() {
    const { dag: t, kwartieren: K, van, tot, z } = this._data, f = timeFmt(this.hass);
    if (!t) return html`<section class="box">${this._kop()}<p class="leeg">Hier zijn nog geen metingen van.</p></section>`;
    const n = Math.round((tot - van) / KWARTIER), H = Array(n).fill(null);
    for (const k of K) H[(k.start - van) / KWARTIER] = { k, leeg: !k.bekend, netto: k.inkoop_eur - k.verkoop_eur, delen: [[k.inkoop_eur, BUY], [-k.verkoop_eur, SELL]] };
    const tijd = (k) => `${f.hm(k.start * 1000)}–${f.hm((k.start + KWARTIER) * 1000)}`;
    const hv = this._hover !== null ? H[this._hover]?.k : null;
    const assen = []; for (let i = 0; i < n; i += 4) { const u = f.hour((van + i * KWARTIER) * 1000); if (u % 6 === 0) assen.push([i / n, f.hm((van + i * KWARTIER) * 1000)]); }
    const cel = (k, wat) => (k.bekend ? html`${euro(k[`${wat}_eur`] * (wat === "verkoop" ? -1 : 1))}<small>${fx(k[wat] || 0, 2)} kWh <span>× ${ct(k[`${wat}prijs`])} ct</span></small>` : html`–<small>${fx(k[wat] || 0, 2)} kWh</small>`);
    return html`<section class="box">${this._kop()}${this._cijfers(t)}</section>
      ${this._meldingen(t, z.begin)}
      <section class="box"><div class="head"><h2>${ruil("Per kwartier", hv && tijd(hv), K.length ? tijd(K[0]) : "")}</h2>${this._legenda({ ...t, vast_eur: 0 }, hv, { geen: t.zonder_tarief > 0 })}</div>
        ${this._staven(H, { assen, label: `Kosten per kwartier op ${dagNaam(z.begin)}` })}
        <p class="hint dagtip">${hv?.bekend ? html`${kwh(hv.inkoop || 0)} kWh inkoop × ${ct(hv.inkoopprijs)} ct, ${kwh(hv.verkoop || 0)} kWh verkoop × ${ct(hv.verkoopprijs)} ct` : "Wijs een kwartier aan voor de kWh en de prijs."}</p></section>
      <section class="box"><div class="tabel dag" role="table"><div class="rij kop" role="row"><span>Kwartier</span><span>Inkoop</span><span>Verkoop</span><span>Samen</span></div>
        ${[...K].reverse().map((k) => html`<div class="rij" role="row"><span>${f.hm(k.start * 1000)}<span class="breed">–${f.hm((k.start + KWARTIER) * 1000)}</span>${k.geschat ? html`<small>geschat</small>` : nothing}</span><span>${cel(k, "inkoop")}</span><span>${cel(k, "verkoop")}</span>
          <span class="s">${k.bekend ? euro(k.inkoop_eur - k.verkoop_eur) : html`<span class="gp">geen prijs</span>`}</span></div>`)}</div></section>`;
  }

  render() {
    if (!this.hass || !this._config || !this._zicht) return nothing;
    const d = this._data, klopt = d && d.z === this._zicht;
    if (this._fout) return html`<div class="page"><section class="box">${this._kop()}<p class="leeg">Lukt niet: ${this._fout}</p></section></div>`;
    if (!klopt) return html`<div class="page"><section class="box">${this._kop()}<p class="leeg">Laden…</p></section></div>`;
    return html`<div class="page">${d.z.soort === "dag" ? this._dag() : this._periode()}
      <p class="voet">Alleen stroom, inclusief btw en energiebelasting. Dit is een berekening uit je eigen meter; de rekening van je leverancier gaat voor. Bonussen zijn niet meegerekend.</p></div>`;
  }

  static styles = [baseStyles, css`
    .page { max-width: 1000px; }
    :host { --samen: #f2683c; }   /* lijn Samen: warm koraal, los van blauw en paars */
    .nav { display: flex; align-items: center; gap: 4px; margin-left: -8px; }
    .nav h2 { font-size: 18px; min-width: 150px; text-align: center; }
    .nav button { border: 0; background: transparent; color: var(--primary-text-color); padding: 8px; border-radius: 50%; cursor: pointer; display: inline-flex; }
    .nav button:hover { background: var(--msh-field); } .nav button:disabled { opacity: .25; cursor: default; background: transparent; }
    .seg { display: inline-flex; background: var(--msh-field); border-radius: 8px; padding: 3px; gap: 2px; }
    .seg button { font: inherit; font-size: 13px; padding: 6px 14px; border-radius: 6px; border: 0; background: transparent; color: var(--secondary-text-color); cursor: pointer; }
    .seg button.on { background: var(--msh-card); color: var(--primary-text-color); box-shadow: 0 1px 2px rgba(0, 0, 0, .25); }
    .cijfers { display: grid; grid-template-columns: 1.4fr 1fr 1fr 1fr; gap: 16px; margin-top: 18px; align-items: end; }
    .cijfer { display: flex; flex-direction: column; gap: 4px; }
    .cijfer .lab i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 6px; vertical-align: -1px; }
    .samen { align-self: start; } .big, .mid { white-space: nowrap; }
    .meldingen { display: flex; flex-direction: column; gap: 8px; }
    .link { font: inherit; font-size: 14px; border: 0; background: transparent; padding: 0; text-decoration: underline; }
    .legend .lijn { width: 16px; height: 3px; vertical-align: 3px; background: var(--samen); } .legend { font-variant-numeric: tabular-nums; }
    .legend .geen { background: repeating-linear-gradient(135deg, var(--secondary-text-color) 0 2px, transparent 2px 4px); opacity: .6; }
    .gp { font-weight: 400; font-size: 13px; color: var(--secondary-text-color); }
    .plot { display: flex; gap: 8px; margin-top: 14px; } .area { flex: 1; }
    .yax { position: relative; width: 58px; flex: none; font-size: 11.5px; color: var(--secondary-text-color); }
    .yax span { position: absolute; right: 0; transform: translateY(-50%); white-space: nowrap; font-variant-numeric: tabular-nums; }
    svg { display: block; width: 100%; touch-action: pan-y; } svg.klik { cursor: pointer; }
    .samenlijn { inset: 0; height: 100%; fill: none; stroke: var(--samen); stroke-width: 2.5; stroke-linejoin: round; stroke-linecap: round; }
    .samenlijn .rand { stroke: var(--msh-card); stroke-width: 5; }
    .punt { width: 8px; height: 8px; border-radius: 50%; transform: translate(-50%, -50%); background: var(--samen); border: 1.5px solid var(--msh-card); }
    .punt.aan { width: 12px; height: 12px; }
    .xax { position: relative; height: 18px; font-size: 11.5px; color: var(--secondary-text-color); margin-top: 4px; }
    .xax span { position: absolute; transform: translateX(-50%); } .xax span:first-child { transform: none; }
    .legend { position: relative; } .legend.zonder > :not(.melding) { visibility: hidden; }
    .legend .melding { position: absolute; left: 0; top: 0; white-space: nowrap; color: var(--primary-text-color); }
    .hint, .voet { font-size: 12.5px; line-height: 1.4; color: var(--secondary-text-color); margin: 8px 0 0; } .voet { margin: 0 4px; }
    .leeg { color: var(--secondary-text-color); font-size: 14px; margin: 18px 0 4px; }
    .rij { display: grid; grid-template-columns: 1.4fr 1fr 1fr .8fr 1fr; gap: 10px; width: 100%; padding: 9px 0; font: inherit; font-size: 14px; text-align: right; align-items: baseline;
      color: inherit; background: transparent; border: 0; border-bottom: 1px solid var(--msh-line); font-variant-numeric: tabular-nums; }
    .dag .rij { grid-template-columns: 1fr 1.3fr 1.3fr .8fr; }
    .rij:last-child { border-bottom: 0; } button.rij { cursor: pointer; } button.rij:hover { background: var(--msh-field); }
    .rij > :first-child { text-align: left; } .rij small { display: block; font-size: 12px; color: var(--secondary-text-color); }
    .rij small span { white-space: nowrap; } .kop { font-size: 12.5px; color: var(--secondary-text-color); } .s { font-weight: 500; } .onv { color: var(--secondary-text-color); margin-left: 2px; }
    @container (max-width: 600px) {
      .dagtip { min-height: 2.8em; }   /* twee regels bij aanwijzen: de tabel eronder blijft staan */
      .punt { width: 6px; height: 6px; border-width: 1px; }
      .fijn .balk { border-radius: 1px; } .fijn .balk::before { opacity: 1; }   /* 96 kwartieren op een telefoon: te smal voor een rand */
      .page { padding: 12px 8px; gap: 12px; } .box { padding: 16px 14px; }
      .cijfers { grid-template-columns: repeat(3, 1fr); gap: 14px 8px; } .samen { grid-column: 1 / -1; } .mid { font-size: 19px; }
      .breed { display: none; } .rij { grid-template-columns: 1.3fr 1fr 1fr .9fr; gap: 6px; font-size: 13px; } .rij small { font-size: 11px; } .rij small span { display: block; }
      .nav h2 { font-size: 16px; min-width: 120px; } .seg button { padding: 6px 10px; }
      .yax { width: 46px; font-size: 11px; }
    }
  `];
}

if (!customElements.get("msh-kosten-card")) {
  customElements.define("msh-kosten-card", MshKostenCard);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: "msh-kosten-card", name: "Mijn Slim Huis: Kosten", description: "Dashboard Kosten van Mijn Slim Huis." });
}
