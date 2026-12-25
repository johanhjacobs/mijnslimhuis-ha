// Mijn Slim Huis: geschiedenis van een apparaat op Slimme regels (klik op het apparaat). Boven de meting als die er is
// (temperatuur of vermogen), eronder in dezelfde kleuren als de tijdlijn wat het apparaat deed.
import { html, svg, nothing, css } from "./lit.js";
import { ms, watt, fx, timeFmt } from "./msh-common.js";

const HOUR = 3600000;
export const PERIODES = [[6, "6 uur"], [24, "24 uur"], [168, "7 dagen"]];

/** Meting per uur of vijf minuten uit de statistiek: een vermogenssensor geeft anders honderdduizenden punten. */
async function statistiek(hass, id, uren, van, tot) {
  const lang = uren > 24, half = (lang ? HOUR : 300000) / 2;
  const res = await hass.callWS({ type: "recorder/statistics_during_period", start_time: new Date(van).toISOString(),
    end_time: new Date(tot).toISOString(), statistic_ids: [id], period: lang ? "hour" : "5minute", types: ["mean"], units: { power: "W", temperature: "°C" } });
  return (res[id] || []).map((r) => ({ t: (typeof r.start === "number" ? r.start : Date.parse(r.start)) + half, v: r.mean })).filter((p) => Number.isFinite(p.v));
}

async function geschiedenis(hass, id, van, tot, attributen) {
  const res = await hass.callWS({ type: "history/history_during_period", start_time: new Date(van).toISOString(), end_time: new Date(tot).toISOString(),
    entity_ids: [id], minimal_response: !attributen, no_attributes: !attributen, significant_changes_only: false });
  return (res[id] || []).map((r) => ({ t: Math.max((r.lu ?? r.lc ?? 0) * 1000, van), s: r.s, a: r.a || {} }));
}

/** Eén lijn: {naam, trap, eenheid, p: [{t, v}]}; v is null waar het apparaat niet bereikbaar was. */
async function lijn(hass, m, uren, van, tot) {
  const st = hass.states[m.id], kw = st?.attributes.unit_of_measurement === "kW" ? 1000 : 1;
  let p = [];
  if (!m.trap && !m.attr) { try { p = await statistiek(hass, m.id, uren, van, tot); } catch (e) { /* dan de geschiedenis */ } }
  if (!p.length) {
    p = (await geschiedenis(hass, m.id, van, tot, !!m.attr)).map((r) => {
      const v = parseFloat(m.attr ? r.a[m.attr] : r.s);
      return { t: r.t, v: Number.isFinite(v) ? v * kw : null };
    });
  }
  const nu = parseFloat(m.attr ? st?.attributes[m.attr] : st?.state);
  if (p.length && Number.isFinite(nu)) p.push({ t: tot, v: nu * kw });
  return { ...m, p };
}

/** Alles van een apparaat over de laatste `uren`. */
export async function laadHistorie(hass, a, uren) {
  const tot = Date.now(), van = tot - uren * HOUR;
  const [stand, ...lijnen] = await Promise.all([
    geschiedenis(hass, a.status, van, tot, true).catch(() => []),
    ...(a.metingen || []).map((m) => lijn(hass, m, uren, van, tot).catch(() => ({ ...m, p: [] }))),
  ]);
  return { van, tot, uren, stand, lijnen: lijnen.filter((l) => l.p.some((p) => p.v !== null)) };
}

/** Aaneengesloten stukken van dezelfde soort: [{v, t, naam, bg, dun}]. soort(stand, reden) geeft null als het onbekend is. */
export function stukken(rijen, tot, soort) {
  const uit = [];
  rijen.forEach((r, i) => {
    const t = rijen[i + 1]?.t ?? tot, k = soort(r.s, r.a.reden), vorig = uit[uit.length - 1];
    if (!k || t <= r.t) return;
    if (vorig && vorig.t === r.t && vorig.naam === k.naam) vorig.t = t; else uit.push({ v: r.t, t, ...k });
  });
  return uit;
}

const duur = (d) => {
  const min = Math.round(d / 60000), u = Math.floor(min / 60);
  return u >= 48 ? `${fx(u / 24, 1)} dagen` : u ? `${u} uur${min % 60 && u < 24 ? ` ${min % 60} min` : ""}` : min ? `${min} min` : "Heel even";
};

/** Mooie schaal: vermogen altijd vanaf nul, temperatuur alleen het stuk dat voorkomt. */
function schaal(waarden, graden) {
  let lo = Math.min(...waarden), hi = Math.max(...waarden);
  if (graden) { lo -= 1; hi += 1; } else { lo = Math.min(0, lo); hi = Math.max(0, hi); }
  const ruw = Math.max(hi - lo, graden ? 4 : 100) / 4, mag = 10 ** Math.floor(Math.log10(ruw));
  const stap = [1, 2, 5, 10].map((k) => k * mag).find((k) => k >= ruw);
  lo = Math.floor(lo / stap) * stap; hi = Math.max(Math.ceil(hi / stap) * stap, lo + stap);
  const lijst = []; for (let v = lo; v <= hi + 1e-9; v += stap) lijst.push(v);
  return { lo, hi, stap, lijst };
}

/** Het venster. h = {uren, data, hv}; hv is het aangewezen tijdstip. */
export function historieVenster(hass, a, h, { soort, kies, wijs, sluit }) {
  const f = timeFmt(hass), d = h.data;
  let inhoud = html`<div class="hempty">${d ? "Nog geen gegevens." : "Even laden…"}</div>`;
  const banden = d ? stukken(d.stand, d.tot, soort) : [];
  if (banden.length || d?.lijnen.length) {
    const x = (t) => (t - d.van) / (d.tot - d.van) * 100, lang = d.uren > 24;
    const graden = a.soort === "warmte", waarden = d.lijnen.flatMap((l) => l.p.map((p) => p.v)).filter((v) => v !== null);
    const s = waarden.length ? schaal(waarden, graden) : null, y = (v) => (s.hi - v) / (s.hi - s.lo) * 100;
    const getal = (v) => (graden ? `${fx(v, Number.isInteger(Math.round(v * 10) / 10) ? 0 : 1)} °C` : `${v < -0.5 ? "−" : ""}${watt(v)} W`);
    const as = (v) => (graden ? `${fx(v, s.stap < 1 ? 1 : 0)}°` : Math.abs(v) >= 1000 ? `${fx(v / 1000, s.stap < 1000 ? 1 : 0)} kW` : v ? `${fx(v, 0)} W` : "0");
    const kleur = (l, i) => (d.lijnen.length > 1 && i === 0 ? "var(--secondary-text-color)" : "var(--primary-color, #03a9f4)");
    const pad = (l) => {
      let uit = "", vorige = null;
      for (const p of l.p) {
        if (p.v !== null) {
          const q = `${x(p.t).toFixed(2)} ${y(p.v).toFixed(2)}`;
          uit += vorige === null ? `M${q}` : l.trap ? `H${x(p.t).toFixed(2)}V${y(p.v).toFixed(2)}` : `L${q}`;
        } else if (vorige !== null && l.trap) uit += `H${x(p.t).toFixed(2)}`;
        vorige = p.v;
      }
      return uit;
    };
    const elke = lang ? 24 * HOUR : d.uren > 6 ? 6 * HOUR : HOUR, streep = [];
    if (lang) for (let t = f.midnight(d.tot); t > d.van; t = f.midnight(t - HOUR)) streep.push(t);
    else for (let t = Math.ceil(d.van / HOUR) * HOUR; t < d.tot; t += HOUR) if (f.hour(t) % (elke / HOUR) === 0) streep.push(t);
    const beweeg = (e) => {
      const r = e.currentTarget.getBoundingClientRect();
      wijs(d.van + Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) * (d.tot - d.van));
    };
    const bij = (l, t) => {                               // waarde op dat moment: de laatste (trap) of de dichtstbijzijnde
      if (l.trap) return l.p.filter((p) => p.t <= t).pop()?.v ?? null;
      return l.p.reduce((b, p) => (!b || Math.abs(p.t - t) < Math.abs(b.t - t) ? p : b), null)?.v ?? null;
    };
    const hv = h.hv, stuk = hv && banden.find((b) => b.v <= hv && hv < b.t);
    const tijd = (t) => (lang ? f.when(t) : f.hm(t));
    const totaal = new Map();
    for (const b of banden) {
      const o = totaal.get(b.naam) || { ...b, d: 0, n: 0 };
      totaal.set(b.naam, { ...o, d: o.d + b.t - b.v, n: o.n + 1 });
    }
    inhoud = html`<div class="hgraf ${s ? "" : "kaal"}" @pointermove=${beweeg} @pointerdown=${beweeg}
        @pointerleave=${(e) => { if (e.pointerType === "mouse") wijs(null); }}>
        ${s ? html`<div class="hlijn"><svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label=${d.lijnen.map((l) => l.naam).join(" en ")}>
          ${s.lijst.map((v) => svg`<line x1="0" x2="100" y1=${y(v)} y2=${y(v)} stroke="var(--msh-line)" stroke-width="1" vector-effect="non-scaling-stroke"></line>`)}
          ${d.lijnen.map((l, i) => svg`<path d=${pad(l)} fill="none" stroke=${kleur(l, i)} stroke-width="2" stroke-linejoin="round"
            stroke-dasharray=${d.lijnen.length > 1 && i === 0 ? "5 4" : "none"} vector-effect="non-scaling-stroke"></path>`)}</svg>
          ${s.lijst.map((v) => html`<span class="hy" style="top:${y(v)}%">${as(v)}</span>`)}</div>` : nothing}
        <div class="hband" role="img" aria-label=${banden.map((b) => `${tijd(b.v)} ${b.naam}`).join(", ")}>${banden.map((b) => html`<i class=${b.dun ? "dun" : ""}
          style="left:${x(b.v)}%;width:${x(b.t) - x(b.v)}%;background:${b.bg}"></i>`)}</div>
        ${streep.map((t) => html`<span class="hx" style="left:${x(t)}%">${lang ? f.wd(t) : f.hm(t)}</span>`)}
        ${hv ? html`<i class="hnu" style="left:${x(hv)}%"></i><div class="htip" style=${x(hv) > 50 ? `right:${100 - x(hv)}%;margin-right:10px` : `left:${x(hv)}%;margin-left:10px`}>
          <div class="sub">${tijd(hv)}</div>${stuk ? html`<b>${stuk.naam}</b>` : nothing}
          ${d.lijnen.map((l) => { const v = bij(l, hv); return v === null ? nothing : html`<div>${d.lijnen.length > 1 || graden ? `${l.naam} ` : ""}${getal(v)}</div>`; })}</div>` : nothing}
      </div>
      ${d.lijnen.length > 1 ? html`<div class="legend">${d.lijnen.map((l, i) => html`<span><i class="hs ${i === 0 ? "stip" : ""}" style="color:${kleur(l, i)}"></i>${l.naam}</span>`)}</div>` : nothing}
      <div class="hsom">${[...totaal.values()].sort((p, q) => q.d - p.d).map((b) => html`<div><div class="lab"><i class=${b.dun ? "dun" : ""} style="background:${b.bg}"></i>${b.naam}</div>
        <div class="hval">${duur(b.d)}</div>${b.tel ? html`<div class="sub">${b.n} keer</div>` : nothing}</div>`)}</div>`;
  }
  return html`<dialog class="hven" aria-label=${`Geschiedenis van ${a.naam}`} @close=${sluit} @click=${(e) => { if (e.target === e.currentTarget) e.currentTarget.close(); }}>
    <div class="hin">
      <div class="hkop"><h2>${a.naam}</h2>
        <button class="hx1" aria-label="Sluiten" @click=${(e) => e.currentTarget.closest("dialog").close()}><ha-icon icon="mdi:close"></ha-icon></button>
        <div class="hseg" role="group" aria-label="Periode">${PERIODES.map(([u, t]) => html`<button class=${u === h.uren ? "on" : ""}
          aria-pressed=${u === h.uren ? "true" : "false"} @click=${() => kies(u)}>${t}</button>`)}</div></div>
      ${inhoud}
    </div></dialog>`;
}

export const historieStyles = css`
  .hven { border: 0; padding: 0; width: min(760px, calc(100vw - 32px)); max-width: none; max-height: 90vh; overflow: auto; border-radius: var(--ha-card-border-radius, 12px);
    background: var(--card-background-color, #1c1c1c); color: var(--primary-text-color); box-shadow: 0 12px 40px rgba(0, 0, 0, .35); }
  .hven::backdrop { background: rgba(0, 0, 0, .45); }
  .hin { padding: 18px 20px 20px; }
  .hkop { display: flex; align-items: center; gap: 10px 12px; flex-wrap: wrap; margin-bottom: 20px; }
  .hkop h2 { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .hx1 { order: 3; display: grid; place-items: center; width: 36px; height: 36px; border-radius: 50%; border: 0; cursor: pointer; background: var(--msh-field); color: inherit; }
  .hseg { order: 2; display: flex; gap: 2px; padding: 3px; border-radius: 10px; background: var(--msh-field); }
  .hseg button { font: inherit; font-size: 13px; white-space: nowrap; border: 0; background: transparent; color: var(--secondary-text-color); padding: 7px 12px; border-radius: 8px; cursor: pointer; }
  .hseg button.on { background: var(--card-background-color, #1c1c1c); color: var(--primary-text-color); box-shadow: 0 1px 3px rgba(0, 0, 0, .2); }
  .hx1:focus-visible, .hseg button:focus-visible { outline: 2px solid var(--primary-color, #03a9f4); }
  .hgraf { position: relative; margin: 0 0 30px 44px; touch-action: pan-y; cursor: crosshair; }
  .hgraf.kaal { margin-left: 0; padding-top: 58px; }
  .hlijn { position: relative; height: 200px; margin-bottom: 14px; }
  .hlijn svg { width: 100%; height: 100%; display: block; overflow: visible; }
  .hy { position: absolute; right: 100%; margin-right: 8px; transform: translateY(-50%); font-size: 11px; color: var(--secondary-text-color); white-space: nowrap; }
  .hx { position: absolute; bottom: -20px; transform: translateX(-50%); font-size: 11px; color: var(--secondary-text-color); white-space: nowrap; font-variant-numeric: tabular-nums; }
  .hband { position: relative; height: 24px; }
  .hband i { position: absolute; top: 0; bottom: 0; } .hband i.dun { top: 9px; bottom: 9px; }
  .hnu { position: absolute; top: 0; bottom: 0; width: 1px; background: var(--primary-text-color); opacity: .6; pointer-events: none; }
  .htip { position: absolute; top: 0; pointer-events: none; white-space: nowrap; background: var(--card-background-color, #2a2a2a); border: 1px solid var(--msh-line); border-radius: 8px;
    padding: 6px 10px; font-size: 13px; line-height: 1.4; box-shadow: 0 4px 14px rgba(0, 0, 0, .25); z-index: 1; }
  .htip b { font-weight: 500; }
  .hempty { height: 180px; display: grid; place-items: center; color: var(--secondary-text-color); }
  .legend i.hs { width: 18px; height: 0; border-radius: 0; border-top: 2px solid currentColor; vertical-align: 4px; } .legend i.hs.stip { border-top-style: dashed; }
  .hsom { display: flex; flex-wrap: wrap; gap: 14px 32px; margin-top: 16px; }
  .hsom .lab i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 6px; } .hsom .lab i.dun { height: 4px; vertical-align: 3px; }
  .hval { font-size: 18px; font-weight: 500; font-variant-numeric: tabular-nums; }
  @media (max-width: 600px) { .hven { width: 100vw; margin: auto 0 0; border-radius: 16px 16px 0 0; } .hin { padding: 16px 16px 24px; }
    .hx1 { order: 1; } .hseg { flex: 1 1 100%; } .hseg button { flex: 1; } }
`;
