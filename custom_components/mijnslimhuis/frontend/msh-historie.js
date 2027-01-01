// Mijn Slim Huis: geschiedenis van een apparaat op Slimme regels (klik op het apparaat). Boven de meting als die er is
// (temperatuur of vermogen), eronder in dezelfde kleuren als de tijdlijn wat het apparaat deed.
// Een meting is wat we instellen (sturing) of wat het oplevert (resultaat, uitgang: true). twee: {op, neer}, elk {naam, som, kleur},
// is een vermogen met een betekenis boven en onder nul, zoals ontladen en laden.
import { html, svg, nothing, css } from "./lit.js";
import { ms, watt, fx, timeFmt, lijntje, sleutel } from "./msh-common.js";

const HOUR = 3600000;
export const PERIODES = [[6, "6 uur"], [24, "24 uur"], [168, "7 dagen"]];

/** Meting per uur of vijf minuten uit de statistiek: een vermogenssensor geeft anders honderdduizenden punten. */
async function statistiek(hass, id, uren, van, tot, fijn) {
  const lang = uren > 24 && !fijn, half = (lang ? HOUR : 300000) / 2;
  const res = await hass.callWS({ type: "recorder/statistics_during_period", start_time: new Date(van).toISOString(),
    end_time: new Date(tot).toISOString(), statistic_ids: [id], period: lang ? "hour" : "5minute", types: ["mean"], units: { power: "W", temperature: "°C" } });
  return (res[id] || []).map((r) => ({ t: (typeof r.start === "number" ? r.start : Date.parse(r.start)) + half, v: r.mean })).filter((p) => Number.isFinite(p.v));
}

export async function geschiedenis(hass, id, van, tot, attributen) {
  const res = await hass.callWS({ type: "history/history_during_period", start_time: new Date(van).toISOString(), end_time: new Date(tot).toISOString(),
    entity_ids: [id], minimal_response: !attributen, no_attributes: !attributen, significant_changes_only: false });
  return (res[id] || []).map((r) => ({ t: Math.max((r.lu ?? r.lc ?? 0) * 1000, van), s: r.s, a: r.a || {} }));
}

const ENERGIE = { Wh: 0.001, kWh: 1, MWh: 1000 };
const DUN = ["off", "idle", "standby", "inactive", "closed", "not_home", "stopped", "finished", "ready", "paused"];

/** Wat voor meting is dit? {type: "W" | "kWh" | "°C" | "getal" | "stand", eenheid, maal (naar die eenheid)} */
export function soortMeting(hass, m) {
  if (m.attr) return { type: "°C", eenheid: "°C", maal: 1 };
  const st = hass.states[m.id], e = st?.attributes.unit_of_measurement;
  if (e === "W" || e === "kW") return { type: "W", eenheid: "W", maal: e === "kW" ? 1000 : 1 };
  if (e in ENERGIE) return { type: "kWh", eenheid: "kWh", maal: ENERGIE[e] };
  if (e === "°C") return { type: "°C", eenheid: "°C", maal: 1 };
  if (e === "%" && st.attributes.device_class === "battery") return { type: "%", eenheid: "%", maal: 1 };
  return m.id.startsWith("sensor.") && (e || st?.attributes.state_class) ? { type: "getal", eenheid: e || "", maal: 1 } : { type: "stand" };
}
const naamVan = (hass, a, m, type) => m.naam || (type === "W" ? (a.soort === "zon" ? "Opwek" : "Vermogen") : type === "kWh" ? (a.soort === "zon" ? "Opwek" : "Verbruik")
  : type === "°C" ? "Gemeten" : hass.states[m.id]?.attributes.friendly_name || "Resultaat");
export const kwh = (v) => (Math.abs(v) < 0.005 ? "0" : fx(v, Math.abs(v) < 10 ? 2 : 1));
const toon = (type, eenheid, v) => (type === "W" ? `${v < -0.5 ? "−" : ""}${watt(v)} W` : type === "kWh" ? `${kwh(v)} kWh`
  : `${fx(v, type === "%" || Number.isInteger(Math.round(v * 10) / 10) ? 0 : 1)}${type === "%" ? "%" : eenheid ? ` ${eenheid}` : ""}`);

/** Verbruik tussen twee momenten in stukjes van vijf minuten of een uur: [{t, d (duur), v (kWh)}]. */
async function energie(hass, id, van, tot, lang, maal) {
  const haal = async (period, begin) => {
    const res = await hass.callWS({ type: "recorder/statistics_during_period", start_time: new Date(begin).toISOString(), end_time: new Date(tot).toISOString(),
      statistic_ids: [id], period, types: ["change"], units: { energy: "kWh" } });
    const d = period === "hour" ? HOUR : 300000;
    return (res[id] || []).map((r) => ({ t: typeof r.start === "number" ? r.start : Date.parse(r.start), d, v: r.change })).filter((r) => Number.isFinite(r.v));
  };
  // hele uren voor zeven dagen; het lopende uur staat nog niet in de uurstatistiek, dus dat stukje fijner
  const uren = lang ? await haal("hour", van) : [];
  const rest = await haal("5minute", uren.length ? uren[uren.length - 1].t + HOUR : van);
  if (uren.length || rest.length) return [...uren, ...rest];
  const p = (await geschiedenis(hass, id, van, tot)).map((r) => ({ t: r.t, v: parseFloat(r.s) })).filter((r) => Number.isFinite(r.v));
  return p.slice(1).map((r, i) => ({ t: r.t, d: 0, v: Math.max(0, r.v - p[i].v) * maal }));      // een teller die op nul springt telt niet
}

/** Verbruik volgens een kWh-teller in stukjes van vijf minuten. */
export const tellerStand = (hass, id, van, tot) => energie(hass, id, van, tot, false, ENERGIE[hass.states[id]?.attributes.unit_of_measurement] || 1);

/** Verbruik sinds middernacht (kWh), voor op de kaart; null als het niet te bepalen is. */
export async function verbruikVandaag(hass, id) {
  const van = timeFmt(hass).midnight(Date.now());
  const p = await energie(hass, id, van, Date.now(), false, ENERGIE[hass.states[id]?.attributes.unit_of_measurement] || 1);
  return p.length ? p.reduce((s, r) => s + r.v, 0) : null;
}

/** Wat het resultaat nu is, in woorden voor op de kaart; "" als er niets is. vandaag = Map van verbruikVandaag. */
export function resultaatNu(hass, a, vandaag) {
  const m = (a.metingen || []).find((x) => x.kaart) || (a.metingen || []).find((x) => x.uitgang), st = m && hass.states[m.id];
  if (!st || ["unavailable", "unknown"].includes(st.state)) return "";
  const k = soortMeting(hass, m);
  if (k.type === "stand") return hass.formatEntityState ? hass.formatEntityState(st) : st.state;
  if (k.type === "kWh") { const v = vandaag.get(m.id)?.v; return v === null || v === undefined ? "" : `${kwh(v)} kWh vandaag`; }
  const v = parseFloat(m.attr ? st.attributes[m.attr] : st.state) * k.maal;
  return Number.isFinite(v) ? `${k.type === "°C" ? (m.attr === "temperature" ? "ingesteld " : "gemeten ") : ""}${toon(k.type, k.eenheid, v)}` : "";
}

/** Eén meting. Lijn: p = [{t, v}], v is null waar het apparaat niet bereikbaar was. Staven: p = [{t, d, v}]. Stand: p = [{t, s}]. */
async function meting(hass, a, m, uren, van, tot) {
  const k = soortMeting(hass, m), st = hass.states[m.id], uit = { ...m, ...k, naam: naamVan(hass, a, m, k.type), p: [] };
  if (k.type === "stand") return { ...uit, p: await geschiedenis(hass, m.id, van, tot) };
  if (k.type === "kWh") return { ...uit, p: await energie(hass, m.id, van, tot, uren > 24, k.maal) };
  let p = [];
  if (!m.trap && !m.attr) { try { p = await statistiek(hass, m.id, uren, van, tot, !!m.twee || !!m.fijn); } catch (e) { /* dan de geschiedenis */ } }
  if (!p.length) {                       // losse wijzigingen: een waarde geldt tot de volgende
    uit.trap = true;
    p = (await geschiedenis(hass, m.id, van, tot, !!m.attr)).map((r) => {
      const v = parseFloat(m.attr ? r.a[m.attr] : r.s);
      return { t: r.t, v: Number.isFinite(v) ? v * k.maal : null };
    });
  }
  const nu = parseFloat(m.attr ? st?.attributes[m.attr] : st?.state);
  if (p.length && Number.isFinite(nu)) p.push({ t: tot, v: nu * k.maal });
  return { ...uit, p };
}

/** Alles van een apparaat over de laatste `uren`: wat het deed, wat we instelden en wat het opleverde. */
export async function laadHistorie(hass, a, uren) {
  const tot = Date.now(), van = tot - uren * HOUR;
  const [stand, ...alles] = await Promise.all([
    geschiedenis(hass, a.status, van, tot, !a.zonderReden).catch(() => []),
    ...(a.metingen || []).map((m) => meting(hass, a, m, uren, van, tot).catch(() => ({ type: "", p: [] }))),
  ]);
  return { van, tot, uren, stand, metingen: alles.filter((l) => l.p.some((p) => p.v !== null)) };
}

/** Verbruik in staven: per uur, bij zeven dagen per dag. */
function staven(m, d, f) {
  const uit = new Map();
  for (const r of m.p) {
    const b = d.uren > 24 ? f.midnight(r.t) : Math.floor(r.t / HOUR) * HOUR;
    uit.set(b, (uit.get(b) || 0) + r.v);
  }
  return [...uit].map(([b, v]) => ({ v: Math.max(b, d.van), t: Math.min(d.uren > 24 ? f.midnight(b + 26 * HOUR) : b + HOUR, d.tot), kwh: v }));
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

/** Mooie schaal: vermogen en verbruik altijd vanaf nul, een temperatuur alleen het stuk dat voorkomt. */
function schaal(waarden, type) {
  if (type === "%") return { lo: 0, hi: 100, stap: 25, lijst: [0, 25, 50, 75, 100] };
  const nul = type === "W" || type === "kWh";
  let lo = Math.min(...waarden), hi = Math.max(...waarden);
  if (nul) { lo = Math.min(0, lo); hi = Math.max(0, hi); } else if (type === "°C") { lo = lo >= 0 ? Math.max(0, lo - 1) : lo - 1; hi += 1; }
  const ruw = Math.max(hi - lo, { W: 100, kWh: 0.1, "°C": 4 }[type] || 1) / 4, mag = 10 ** Math.floor(Math.log10(ruw));
  const stap = [1, 2, 5, 10].map((k) => k * mag).find((k) => k >= ruw * 0.999);
  lo = Math.floor(lo / stap) * stap; hi = Math.max(Math.ceil(hi / stap - 1e-9) * stap, lo + stap);
  const lijst = []; for (let v = lo; v <= hi + stap / 1000; v += stap) lijst.push(v);
  return { lo, hi, stap, lijst };
}
const decimalen = (stap) => Math.max(0, Math.min(3, -Math.floor(Math.log10(stap) + 1e-9)));

/** Eén vlak van de grafiek: lijnen met dezelfde eenheid, of staven. Sturing en resultaat delen alleen een as als dat klopt. */
function vlak(v, d, x, f, klein, titel) {
  const s = schaal(v.staven ? v.staven.map((b) => b.kwh) : v.lijnen.flatMap((l) => l.p.map((p) => p.v)).filter((w) => w !== null), v.type);
  const y = (w) => (s.hi - w) / (s.hi - s.lo) * 100, dec = decimalen(s.stap);
  const as = (w) => (v.type === "°C" ? `${fx(w, dec)}°` : v.type === "%" ? `${w}%` : v.type === "W" ? (Math.abs(w) >= 1000 ? `${fx(w / 1000, s.stap < 1000 ? 1 : 0)} kW` : w ? `${fx(w, 0)} W` : "0") : fx(w, dec));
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
  // het vlak tussen de lijn en nul, apart voor boven (0) en onder (1); bij een gat begint een nieuw vlak
  const vul = (l, onder) => {
    let uit = "", eerste = null, vorige = null;
    const dicht = () => { if (vorige) uit += `L${x(vorige.t).toFixed(2)} ${y(0).toFixed(2)}Z`; eerste = vorige = null; };
    for (const p of l.p) {
      if (p.v === null) { if (vorige && l.trap) { uit += `H${x(p.t).toFixed(2)}`; vorige = p; } dicht(); continue; }
      const h = y(onder ? Math.min(0, p.v) : Math.max(0, p.v)).toFixed(2), b = x(p.t).toFixed(2);
      if (!eerste) { uit += `M${b} ${y(0).toFixed(2)}L${b} ${h}`; eerste = p; } else uit += l.trap ? `H${b}V${h}` : `L${b} ${h}`;
      vorige = p;
    }
    dicht();
    return uit;
  };
  return html`${titel ? html`<div class="htitel">${v.naam}</div>` : nothing}
    <div class="hlijn ${klein ? "klein" : ""}"><svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label=${v.naam}>
      ${s.lijst.map((w) => svg`<line x1="0" x2="100" y1=${y(w)} y2=${y(w)} stroke="var(--msh-line)" stroke-width="1" vector-effect="non-scaling-stroke"></line>`)}
      ${v.staven ? nothing : v.lijnen.filter((l) => l.twee).map((l) => [l.twee.op, l.twee.neer].map((k, i) => svg`<path d=${vul(l, i)} fill=${k.kleur}></path>`))}
      ${v.staven ? nothing : v.lijnen.filter((l) => !l.twee).map((l) => svg`<path d=${pad(l)} fill="none" stroke=${l.kleur} stroke-width="2" stroke-linejoin="round"
        stroke-dasharray=${l.stip ? "5 4" : "none"} vector-effect="non-scaling-stroke"></path>`)}</svg>
      ${v.staven ? v.staven.map((b) => html`<i class="hstaaf" style="left:${x(b.v)}%;width:calc(${x(b.t) - x(b.v)}% - 2px);top:${Math.min(y(b.kwh), y(0))}%;height:${Math.abs(y(0) - y(b.kwh))}%"></i>`) : nothing}
      ${s.lijst.map((w) => html`<span class="hy" style="top:${y(w)}%">${as(w)}</span>`)}</div>`;
}

const band = (banden, x, tijd) => html`<div class="hband" role="img" aria-label=${banden.map((b) => `${tijd(b.v)} ${b.naam}`).join(", ")}>${banden.map((b) => html`<i
  class=${b.dun ? "dun" : ""} style="left:${x(b.v)}%;width:${x(b.t) - x(b.v)}%;background:${b.bg}"></i>`)}</div>`;

const ACCENT = "var(--primary-color, #03a9f4)";

/** Vermogen in W over de tijd opgeteld tot kWh. */
const opgeteld = (p, tot) => p.reduce((s, q, i) => s + (q.v || 0) * ((p[i + 1]?.t ?? tot) - q.t), 0) / HOUR / 1000;

/** extra = [{naam, waarde, sub}] naast het verbruik. alleenNaam: bij de band alleen uitleg van de kleuren, niet hoe lang alles duurde. Het venster. h = {uren, data, hv}; hv is het aangewezen tijdstip. los = zonder venster, voor het detailscherm van de kiosk. */
export function historieVenster(hass, a, h, { soort, kies, wijs, sluit, los = false, bandnaam = "Slim geregeld", alleenNaam = false, extra = [] }) {
  const f = timeFmt(hass), d = h.data;
  let inhoud = html`<div class="hempty">${d ? "Nog geen gegevens." : "Even laden…"}</div>`;
  const banden = d ? stukken(d.stand, d.tot, soort) : [];
  if (banden.length || d?.metingen.length) {
    const x = (t) => (t - d.van) / (d.tot - d.van) * 100, lang = d.uren > 24, tijd = (t) => (lang ? f.when(t) : f.hm(t));
    // metingen met dezelfde eenheid in één vlak, tenzij ze een eigen vak hebben; een andere eenheid krijgt een eigen vlak eronder, op dezelfde tijdlijn
    const vlakken = [];
    for (const m of d.metingen) {
      if (m.type === "stand") continue;
      if (m.type === "kWh") { vlakken.push({ type: "kWh", eenheid: "kWh", naam: `${m.naam} per ${lang ? "dag" : "uur"} (kWh)`, kort: m.naam, staven: staven(m, d, f) }); continue; }
      const bij = vlakken.find((v) => v.lijnen && v.type === m.type && v.eenheid === m.eenheid && v.vak === m.vak);
      if (bij) { bij.lijnen.push(m); if (!m.vak) bij.naam += ` en ${m.naam.toLowerCase()}`; } else vlakken.push({ type: m.type, eenheid: m.eenheid, vak: m.vak, naam: m.vak || m.naam, lijnen: [m] });
    }
    for (const v of vlakken) v.lijnen = v.lijnen?.map((l) => ({ ...l, stip: v.lijnen.length > 1 && !l.uitgang, kleur: v.lijnen.length > 1 && !l.uitgang ? "var(--secondary-text-color)" : l.kleur || ACCENT }));
    const standen = d.metingen.filter((m) => m.type === "stand").map((m) => ({ naam: m.naam, banden: stukken(m.p.map((r) => ({ ...r, a: {} })), d.tot, (s) => {
      if (["unavailable", "unknown", ""].includes(s)) return null;
      const st = hass.states[m.id];
      return { naam: st && hass.formatEntityState ? hass.formatEntityState(st, s) : s, bg: ACCENT, dun: DUN.includes(s) };
    }) }));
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
    const hv = h.hv, toen = (lijst) => lijst.find((b) => b.v <= hv && hv < b.t), stuk = hv && toen(banden);
    const regels = !hv ? [] : [
      ...vlakken.flatMap((v) => (v.staven ? [[`${v.kort} dit${lang ? "e dag" : " uur"}`.replace("dite", "deze"), toen(v.staven)?.kwh ?? null, v]] : v.lijnen.map((l) => [l.naam, bij(l, hv), v, l.verschil, l.twee])))
        .filter(([, w]) => w !== null).map(([n, w, v, verschil, twee]) => twee ? (Math.abs(w) < 15 ? "Staat stil" : `${(w > 0 ? twee.op : twee.neer).naam} ${toon(v.type, v.eenheid, Math.abs(w))}`) : `${n} ${verschil && w > 0 ? "+" : ""}${toon(v.type, v.eenheid, w)}`),
      ...standen.map((s) => [s.naam, toen(s.banden)?.naam]).filter(([, w]) => w).map(([n, w]) => `${n}: ${w}`)];
    const som = (lijst, van = "") => {
      const totaal = new Map();
      for (const b of lijst) {
        const o = totaal.get(b.naam) || { ...b, d: 0, n: 0 };
        totaal.set(b.naam, { ...o, d: o.d + b.t - b.v, n: o.n + 1 });
      }
      return [...totaal.values()].sort((p, q) => q.d - p.d).map((b) => html`<div><div class="lab merk"><i class=${b.dun ? "dun" : ""} style="background:${b.bg}"></i><span>${van ? `${van}: ` : ""}${b.naam}</span></div>
        <div class="hval">${duur(b.d)}</div>${b.tel ? html`<div class="sub">${b.n} keer</div>` : nothing}</div>`);
    };
    const titels = vlakken.length + standen.length > 1 || vlakken.some((v) => v.staven) || standen.length > 0;
    const twee = vlakken.flatMap((v) => (v.lijnen || []).filter((l) => l.twee));
    const samen = vlakken.filter((v) => v.lijnen?.length > 1).flatMap((v) => v.lijnen);
    inhoud = html`<div class="hgraf ${vlakken.length ? "" : "kaal"}" @pointermove=${beweeg} @pointerdown=${beweeg}
        @pointerleave=${(e) => { if (e.pointerType === "mouse") wijs(null); }}>
        ${vlakken.map((v) => vlak(v, d, x, f, vlakken.length > 1, titels))}
        ${standen.map((s) => html`<div class="htitel">${s.naam}</div>${band(s.banden, x, tijd)}`)}
        ${titels ? html`<div class="htitel">${bandnaam}</div>` : nothing}
        ${band(banden, x, tijd)}
        ${streep.map((t) => html`<span class="hx" style="left:${x(t)}%">${lang ? f.wd(t) : f.hm(t)}</span>`)}
        ${hv ? html`<i class="hnu" style="left:${x(hv)}%"></i><div class="htip" style=${x(hv) > 50 ? `right:${100 - x(hv)}%;margin-right:10px` : `left:${x(hv)}%;margin-left:10px`}>
          <div class="sub">${tijd(hv)}</div>${stuk ? html`<b>${alleenNaam ? `${bandnaam}: ${stuk.naam.toLowerCase()}` : stuk.naam}</b>` : nothing}${regels.map((r) => html`<div>${r}</div>`)}</div>` : nothing}
      </div>
      ${alleenNaam ? html`<div class="legend">${[...new Map(banden.map((b) => [b.naam, b])).values()].map((b) => sleutel(html`<i class=${b.dun ? "dun" : ""} style="background:${b.bg}"></i>`, b.naam))}</div>` : nothing}
      ${samen.length ? html`<div class="legend">${samen.map((l) => sleutel(lijntje(l.kleur, l.stip), l.naam))}</div>` : nothing}
      <div class="hsom">${twee.flatMap((l) => [l.twee.neer, l.twee.op].map((k, i) => html`<div><div class="lab merk"><i style="background:${k.kleur}"></i><span>${k.som}</span></div>
        <div class="hval">${kwh(opgeteld(l.p.map((p) => ({ t: p.t, v: Math.max(0, i ? p.v : -p.v) })), d.tot))} kWh</div></div>`))}${vlakken.flatMap((v) => (v.lijnen || []).filter((l) => l.som)).map((l) => html`<div><div class="lab merk"><i style="background:${l.kleur}"></i><span>${l.som === true ? "Verbruik" : l.som}</span></div>
        <div class="hval">${kwh(l.totaal ?? opgeteld(l.p, d.tot))} kWh</div></div>`)}${vlakken.filter((v) => v.staven).map((v) => html`<div><div class="lab merk"><i style="background:${ACCENT}"></i><span>${v.kort}</span></div>
        <div class="hval">${kwh(v.staven.reduce((s, b) => s + b.kwh, 0))} kWh</div></div>`)}${extra.map((e) => html`<div><div class="lab">${e.naam}</div><div class="hval">${e.waarde}</div>${e.sub ? html`<div class="sub">${e.sub}</div>` : nothing}</div>`)}${standen.map((s) => som(s.banden, s.naam))}${alleenNaam ? nothing : som(banden)}</div>`;
  }
  const periode = html`<div class="hseg" role="group" aria-label="Periode">${PERIODES.map(([u, t]) => html`<button class=${u === h.uren ? "on" : ""}
    aria-pressed=${u === h.uren ? "true" : "false"} @click=${() => kies(u)}>${t}</button>`)}</div>`;
  if (los) return html`<div class="hlos">${periode}${inhoud}</div>`;
  return html`<dialog class="hven" aria-label=${`Geschiedenis van ${a.naam}`} @close=${sluit} @click=${(e) => { if (e.target === e.currentTarget) e.currentTarget.close(); }}>
    <div class="hin">
      <div class="hkop"><h2>${a.naam}</h2>
        <button class="hx1" aria-label="Sluiten" @click=${(e) => e.currentTarget.closest("dialog").close()}><ha-icon icon="mdi:close"></ha-icon></button>
        ${periode}</div>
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
  .hlijn.klein { height: 130px; }
  .htitel { font-size: 12px; color: var(--secondary-text-color); margin: 0 0 8px; } .hband + .htitel { margin-top: 12px; }
  .hstaaf { position: absolute; background: var(--primary-color, #03a9f4); border-radius: 2px 2px 0 0; min-width: 1px; }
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
  .hsom { display: grid; grid-template-columns: repeat(auto-fill, minmax(130px, 1fr)); gap: 14px 16px; margin-top: 16px; }
  .hval { font-size: 18px; font-weight: 500; font-variant-numeric: tabular-nums; }
  @media (max-width: 600px) { .hven { width: 100vw; margin: auto 0 0; border-radius: 16px 16px 0 0; } .hin { padding: 16px 16px 24px; }
    .hx1 { order: 1; } .hseg { flex: 1 1 100%; } .hseg button { flex: 1; } }
`;
