// Mijn Slim Huis: wanneer stond het scherm van de kiosk aan? Tijdlijn van 24 uur op de beheerpagina, uit de geschiedenis van
// de sensor Kiosk scherm (binary_sensor.py), met erbij waardoor het aanging (kiosk_wekken.py).
import { LitElement, html, svg, nothing, css } from "./lit.js";
import { timeFmt } from "./msh-common.js";

const HOUR = 3600000, MIN = 60000, UREN = 24, VERS = 5 * MIN, KORT = 6, KNIPPER = 90000;
const WAARDOOR = { bericht: "Bericht", proefbericht: "Proefbericht", automatisering: "Automatisering", hand: "Aangeraakt, of door een andere melding",
  herstart: "Stond al aan toen Home Assistant startte" };

/** Wat hield het scherm aan toen het toch uitging? Zo is te zien waar het misgaat. */
const HIELD = { beide: "film en stroom liepen", film: "alleen de film liep", stroom: "alleen de stroom liep", nee: "niets hield het aan" };
const hield = (a) => (a.aanhouden ? ` (${HIELD[a.aanhouden] || a.aanhouden}, ${duur(a.geladen * 1000)} na het laden)` : "");

/** Een automatisering die het scherm aan houdt, wekt het na elk automatisch slot meteen weer. Dat tonen we als één stuk. */
export function aaneen(S) {
  const uit = [];
  for (const s of S) {
    const gat = uit[uit.length - 1], voor = uit[uit.length - 2];
    if (s.aan && s.a.waardoor === "automatisering" && voor?.aan && gat.aan === false && gat.tot - gat.van < KNIPPER) { uit.pop(); voor.tot = s.tot; (voor.kort ??= []).push({ t: gat.van, ...s.a }); } else uit.push({ ...s });
  }
  return uit;
}

/** Van de punten uit de geschiedenis naar stukken [{van, tot, aan, a}]; aan is null als het niet bekend is. */
export function stukken(punten, begin, eind) {
  const uit = [];
  punten.forEach((p, i) => {
    const van = Math.max(p.t, begin), tot = Math.min(punten[i + 1]?.t ?? eind, eind), aan = p.s === "on" ? true : p.s === "off" ? false : null;
    if (tot <= van) return;
    const vorig = uit[uit.length - 1];
    if (vorig && vorig.aan === aan && vorig.tot === van) vorig.tot = tot;
    else uit.push({ van, tot, aan, a: p.a || {}, eerder: p.t <= begin });
  });
  return uit;
}

export const duur = (t) => { const m = Math.max(1, Math.round(t / MIN)); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} u${m % 60 ? ` ${String(m % 60).padStart(2, "0")}` : ""}`; };

class MshScherm extends LitElement {
  static properties = { hass: { attribute: false }, entity: {}, _punten: { state: true }, _alles: { state: true }, _fout: { state: true } };

  updated() {
    const st = this.hass?.states[this.entity];
    if (!st || this._bezig) return;
    if (this._gehaald && this._gezien === st.last_updated && Date.now() - this._gehaald < VERS) return;
    this._haal(st.last_updated);
  }

  async _haal(gezien) {
    this._bezig = true;
    const eind = Date.now();
    try {
      const res = await this.hass.callWS({ type: "history/history_during_period", start_time: new Date(eind - UREN * HOUR).toISOString(),
        end_time: new Date(eind).toISOString(), entity_ids: [this.entity], minimal_response: false, no_attributes: false, significant_changes_only: false });
      this._punten = (res[this.entity] || []).map((r) => ({ t: (r.lu ?? r.lc) * 1000, s: r.s, a: r.a }));
      this._fout = false;
    } catch (e) { this._fout = true; }
    this._gehaald = Date.now(); this._gezien = gezien; this._bezig = false;
  }

  render() {
    if (!this.hass) return nothing;
    if (this._fout) return html`<p>De geschiedenis is er nu niet. Staat de Recorder van Home Assistant aan?</p>`;
    if (!this._punten) return nothing;
    const nu = Date.now(), begin = nu - UREN * HOUR, f = timeFmt(this.hass), x = (t) => (t - begin) / (UREN * HOUR) * 1000;
    const S = aaneen(stukken(this._punten, begin, nu)), aan = S.filter((s) => s.aan).reverse(), som = aan.reduce((n, s) => n + s.tot - s.van, 0);
    const uren = [];
    for (let t = Math.ceil(begin / HOUR) * HOUR; t < nu; t += HOUR) if (+f.hm(t).slice(0, 2) % 6 === 0) uren.push(t);
    const waarom = (s) => (s.a.waardoor === "bericht" && s.a.bericht ? `Bericht: ${s.a.bericht}` : WAARDOOR[s.a.waardoor] || "");
    return html`<div class="kop"><b>Laatste 24 uur</b><span>${aan.length ? `${duur(som)} aan, ${aan.length} keer` : "niet aan geweest"}</span></div>
      <svg viewBox="0 0 1000 34" preserveAspectRatio="none" role="img" aria-label="Wanneer het scherm aan was">
        ${S.filter((s) => s.aan !== null).map((s) => svg`<rect class=${s.aan ? "aan" : "uit"} x=${x(s.van)} width=${Math.max(s.aan ? 3 : 0, x(s.tot) - x(s.van))} y=${s.aan ? 0 : 14} height=${s.aan ? 34 : 6}/>`)}</svg>
      <div class="as">${uren.map((t) => html`<span style="left:${x(t) / 10}%">${f.hm(t)}</span>`)}</div>
      ${(this._alles ? aan : aan.slice(0, KORT)).map((s) => html`<div class="rij"><span>${s.eerder ? "eerder" : f.hm(s.van)} tot ${s.tot === nu ? "nu" : f.hm(s.tot)}</span>
        <span class="w">${waarom(s)}${s.kort ? html`<br>${s.kort.length} keer kort zwart, laatst om ${f.hm(s.kort[s.kort.length - 1].t)}${hield(s.kort[s.kort.length - 1])}` : nothing}</span><span>${duur(s.tot - s.van)}</span></div>`)}
      <div class="meer">${aan.length > KORT ? html`<button @click=${() => { this._alles = !this._alles; }}>${this._alles ? "Minder tonen" : `Alle ${aan.length} tonen`}</button>` : nothing}
        <button @click=${() => this.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId: this.entity } }))}>Eerdere dagen</button></div>`;
  }

  static styles = css`
    :host { display: block; padding: 14px 0 6px; font-size: 14px; color: var(--primary-text-color); }
    p { margin: 0; font-size: 12.5px; color: var(--secondary-text-color); }
    .kop { display: flex; justify-content: space-between; gap: 12px; margin-bottom: 8px; } .kop b { font-weight: 500; } .kop span { color: var(--secondary-text-color); }
    svg { display: block; width: 100%; height: 34px; border-radius: 6px; background: var(--msh-field, rgba(127, 127, 127, .15)); }
    .aan { fill: #488fc2; } .uit { fill: rgba(127, 127, 127, .35); }
    .as { position: relative; height: 20px; font-size: 11.5px; color: var(--secondary-text-color); margin-bottom: 4px; }
    .as span { position: absolute; top: 4px; transform: translateX(-50%); } .as span:first-child { transform: translateX(-30%); }
    .rij { display: flex; gap: 12px; padding: 7px 0; border-bottom: 1px solid var(--msh-line, rgba(127, 127, 127, .2)); font-variant-numeric: tabular-nums; }
    .rij .w { flex: 1; color: var(--secondary-text-color); overflow-wrap: anywhere; } .rij span:first-child { min-width: 104px; } .rij span:last-child { white-space: nowrap; }
    .meer { display: flex; gap: 18px; padding-top: 8px; } .meer button { border: 0; background: none; padding: 6px 0; font: inherit; color: var(--primary-color, #03a9f4); cursor: pointer; }`;
}
customElements.get("msh-scherm") || customElements.define("msh-scherm", MshScherm);
