// Gedeelde stukken voor de kaarten Start en Systeem van Mijn Slim Huis.
import { css, html, nothing } from "./lit.js";

export const BUY = "#488fc2", SELL = "#9a6fd0", SELL_TEXT = "#b48ee6", SUN = "#e3b341";
export const BATT_CHARGE = "#f06292", BATT_DISCHARGE = "#4db6ac";

export const num = (v) => { const x = parseFloat(v); return Number.isFinite(x) ? x : null; };
export const ms = (v) => { const t = Date.parse(v); return Number.isNaN(t) ? null : t; };
/** Getal met een komma en een echt minteken. */
export const fx = (v, d = 1) => {
  const r = Math.round(v * 10 ** d) / 10 ** d;
  return (r === 0 ? (0).toFixed(d) : r.toFixed(d)).replace(".", ",").replace("-", "−");
};
/** Watt als heel getal, nergens een punt in de duizendtallen: 1240 (Johan 22-12). */
/** Bedrag, met het minteken achter het euroteken. */
export const euro = (v, d = 2) => { const t = fx(Math.abs(v), d); return `€\u00a0${v < 0 && /[1-9]/.test(t) ? "−" : ""}${t}`; };
export const watt = (v) => String(Math.round(Math.abs(v)));

/** Hoofdletter vooraan: elke regel en elke waarde begint ermee (Johan 1-1). Legenda's, eenheden en het vervolg van een regel niet. */
export const hoofd = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);
export const LEVELS = ["g2", "g1", "n", "d1", "d2"];
export const LABEL = { g2: "Goedkoop", g1: "Laag", n: "Gemiddeld", d1: "Hoog", d2: "Duur" };
const DARK = {
  normal: { g2: "#4fae7f", g1: "#3a7559", d1: "#9c7342", d2: "#cf5c43" },
  colourblind: { g2: "#3d8fd1", g1: "#2c6690", d1: "#b9801f", d2: "#e0661a" },
};
const LIGHT = {
  normal: { g2: "#16a34a", g1: "#4ade80", d1: "#f59e0b", d2: "#dc2626" },
  colourblind: { g2: "#0072b2", g1: "#56b4e9", d1: "#e69f00", d2: "#d55e00" },
};
export const levelColours = (dark, cb) => ({
  ...(dark ? DARK : LIGHT)[cb ? "colourblind" : "normal"], n: dark ? "#3b4450" : "#c3ccd5",
});
/** Prijsniveau ten opzichte van het gemiddelde van de dag (zelfde regel als Stroomprijzen). */
export const level = (v, avg) => {
  const r = (v - avg) / Math.max(Math.abs(avg), 10);
  return r <= -0.12 ? "g2" : r <= -0.05 ? "g1" : r < 0.05 ? "n" : r < 0.12 ? "d1" : "d2";
};

/** Negatieve prijzen: verkoop (kost geld) altijd gestreept, inkoop (levert geld op) altijd egaal, zodat het
 * verschil ook zonder kleur te zien is. Kleurenblind: verkoop zwart-wit. */
export const negColours = (dark, cb) => {
  const c = cb ? (dark ? "#ffffff" : "#111111") : dark ? "#ff4fa3" : "#b8006b";
  const gap = dark ? "#1c1c1c" : "#ffffff";
  return { sell: c, sellText: dark ? "#111111" : "#ffffff", buy: dark ? "#22d3ee" : "#007c89", buyText: dark ? "#111111" : "#ffffff",
    sellBar: `repeating-linear-gradient(135deg, ${c} 0 6px, ${gap} 6px 10px)` };
};
/** Aaneengesloten periodes onder nul uit [{s, e, v}] (v in ct), met de laagste prijs. */
export const negPeriods = (slots) => {
  const out = [];
  for (const x of slots) {
    if (x.v === null || Math.round(x.v * 10) >= 0) continue;
    const p = out[out.length - 1];
    if (p && p.e === x.s) { p.e = x.e; p.min = Math.min(p.min, x.v); } else out.push({ s: x.s, e: x.e, min: x.v });
  }
  return out;
};
/** Is de zon op? Uit de eerstvolgende zonsopkomst en -ondergang; een dag eerder of later scheelt maar een paar minuten. */
const sunUp = (hass, t) => {
  const DAY = 86400000, a = hass.states["sun.sun"]?.attributes, rise = Date.parse(a?.next_rising), set = Date.parse(a?.next_setting);
  const mod = (x) => ((x % DAY) + DAY) % DAY;
  return !rise || !set || mod(t - rise) < mod(set - rise);
};
/** Meldingen op Start en Stroomprijzen: gevuld als het nu zo is, met alleen een rand als het nog komt.
    Zonder thuisbatterij valt er alleen overdag iets te verkopen, van de zonnepanelen: de melding over verkopen gaat dan
    alleen over die uren. */
export const negAlerts = (hass, sellSlots, buySlots, colours, { battery, solar }) => {
  const selling = battery ? sellSlots : solar ? sellSlots.filter((x) => sunUp(hass, x.s) || sunUp(hass, x.e - 1)) : [];
  const f = timeFmt(hass), now = Date.now(), today = f.day(now);
  const end = (t) => (f.hm(t) === "00:00" ? "24:00" : f.hm(t));
  const make = (kind, slots, icon, title, soon, tip) => {
    const p = negPeriods(slots).find((x) => x.e > now);
    if (!p) return nothing;
    const on = p.s <= now, c = colours[kind], day = f.day(p.s) === today ? "vandaag" : "morgen";
    return html`<div class="neg ${on ? "on" : ""}" style="--c:${c};--t:${colours[`${kind}Text`]}">
      <i style="background:${kind === "sell" ? colours.sellBar : c}"></i><ha-icon icon=${icon}></ha-icon>
      <span><b>${on ? title : `${soon} ${day} ${f.hm(p.s)}–${end(p.e)}`}</b>
        ${on ? `Tot ${end(p.e)}. ` : ""}${tip} Laagste prijs ${fx(p.min)} ct.</span></div>`;
  };
  return [make("sell", selling, "mdi:transmission-tower-off", "Verkopen kost nu geld", "Verkopen kost geld:", "Gebruik je stroom liever zelf."),
    make("buy", buySlots, "mdi:cash-plus", "Stroom gebruiken levert nu geld op", "Stroom gebruiken levert geld op:", "Goed moment om te laden, wassen of verwarmen.")];
};
/** Strook onder een prijsgrafiek van s tot e: een regel voor verkoop en een voor inkoop, alleen als ze onder nul komen. */
export const negLanes = (sellSlots, buySlots, colours, s, e) => {
  const lane = (kind, slots, text) => {
    const ps = negPeriods(slots).filter((p) => p.e > s && p.s < e);
    if (!ps.length) return nothing;
    return html`<div class="nlane">${ps.map((p) => {
      const l = (Math.max(p.s, s) - s) / (e - s) * 100, r = (Math.min(p.e, e) - s) / (e - s) * 100;
      return html`<i style="left:${l}%;width:${r - l}%;background:${kind === "sell" ? colours.sellBar : colours[kind]};box-shadow:inset 0 0 0 1.5px ${colours[kind]}"></i>
        ${p === ps[ps.length - 1] ? html`<span style="color:${colours[kind]};${r > 55 ? `right:${100 - l}%;padding-right:6px` : `left:${r}%;padding-left:6px`}">${text}</span>` : nothing}`;
    })}</div>`;
  };
  return html`${lane("sell", sellSlots, "verkoop kost geld")}${lane("buy", buySlots, "inkoop levert geld op")}`;
};
export const negStyles = css`
  .neg { position: relative; overflow: hidden; border-radius: 10px; padding: 12px 14px 12px 28px; font-size: 14px; line-height: 1.4;
    display: flex; gap: 10px; align-items: flex-start; background: var(--msh-card); box-shadow: inset 0 0 0 2px var(--c); color: var(--primary-text-color); }
  .neg i { position: absolute; left: 0; top: 0; bottom: 0; width: 14px; }
  .neg ha-icon { --mdc-icon-size: 22px; flex: none; color: var(--c); }
  .neg b { display: block; font-size: 16px; font-weight: 700; color: var(--c); }
  .neg.on { background: var(--c); color: var(--t); } .neg.on b, .neg.on ha-icon { color: var(--t); }
  .nlane { position: relative; height: 14px; margin-top: 4px; }
  .nlane i { position: absolute; top: 0; bottom: 0; border-radius: 2px; }
  .nlane span { position: absolute; font-size: 11px; font-weight: 700; line-height: 14px; white-space: nowrap; }
  .negnum { background: var(--c); color: var(--t) !important; border-radius: 8px; padding: 0 6px; margin: 0 0 4px -6px; display: inline-block; flex: none; }
`;

const cache = {};
/** Tijden in de tijdzone van Home Assistant. */
export const timeFmt = (hass) => {
  const tz = hass?.config?.time_zone || "";
  if (cache[tz]) return cache[tz];
  const o = tz ? { timeZone: tz } : {};
  const time = new Intl.DateTimeFormat("nl-NL", { ...o, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  const wd = new Intl.DateTimeFormat("nl-NL", { ...o, weekday: "short" });
  const dm = new Intl.DateTimeFormat("nl-NL", { ...o, day: "numeric", month: "numeric" });
  const key = new Intl.DateTimeFormat("en-CA", { ...o, year: "numeric", month: "2-digit", day: "2-digit" });
  const parts = new Intl.DateTimeFormat("en-GB", { ...o, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  const hour = (t) => +parts.formatToParts(t).find((x) => x.type === "hour").value;
  const minute = (t) => +parts.formatToParts(t).find((x) => x.type === "minute").value;
  const f = {
    hm: (t) => time.format(t), wd: (t) => wd.format(t).replace(".", ""), dm: (t) => dm.format(t).replace("/", "-"),
    day: (t) => key.format(t), hour,
    /** Begin van de dag (middernacht) van tijdstip t. */
    midnight: (t) => { const s = Math.floor(t / 60000) * 60000; return s - (hour(t) * 60 + minute(t)) * 60000; },
    /** "vandaag 03:00", "gisteren 03:00" of "12-12 03:00". */
    when: (t) => {
      const today = f.day(Date.now()), yest = f.day(Date.now() - 86400000);
      const d = f.day(t);
      return `${d === today ? "vandaag" : d === yest ? "gisteren" : f.dm(t)} ${f.hm(t)}`;
    },
  };
  cache[tz] = f;
  return f;
};

/** Naar een ander dashboard zonder de pagina te herladen. */
export const navigate = (path) => {
  history.pushState(null, "", path);
  window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
};

/** Merktekens voor de legenda, allemaal even breed: een blokje in de stijl van de balken en een lijntje (stip = onderbroken). */
export const blokje = (kleur) => html`<i class="balk" style="--c:${kleur}"></i>`;
export const lijntje = (kleur, stip = false) => html`<i class="streep ${stip ? "stip" : ""}" style="--c:${kleur}"></i>`;

/** Eén regel in een .legend (of .lab.merk): merkteken en tekst, op één hoogte. */
export const sleutel = (teken, tekst, plek = "") => html`<span class=${plek}>${teken}<span>${tekst}</span></span>`;

/** Tekst die bij aanwijzen verandert zonder dat er iets verspringt: `rust` houdt altijd zijn plek, `nu` ligt eroverheen.
 * `ruimte` is de breedste tekst die eroverheen kan komen, als die breder is dan `rust`. */
export const ruil = (rust, nu = null, ruimte = "") => html`<span class="ruil ${nu === null ? "" : "nu"}"><span class="rust">${rust}</span>${
  ruimte ? html`<span class="ruimte" aria-hidden="true">${ruimte}</span>` : nothing}${nu === null ? nothing : html`<span class="wijst">${nu}</span>`}</span>`;

/** Langste tekst van een rij, als `ruimte` voor ruil(). */
export const langste = (teksten) => teksten.reduce((a, b) => (b.length > a.length ? b : a), "");

/** Eén gestapelde balk rond nul. delen = [[waarde, kleur]], positief omhoog en negatief omlaag; y geeft de hoogte in een vlak van
 * `hoogte` eenheden; links en breed in procenten. Een deel dat te dun is om te zien (rond 1 pixel) valt weg; het buitenste deel is afgerond. */
export function stapel(delen, { y, hoogte, links, breed, vaag = false }) {
  const uit = [];
  for (const kant of [1, -1]) {
    let van = 0;
    const kantdelen = [];
    for (const [v, kleur] of delen) {
      if (!(v * kant > 0)) continue;
      const naar = van + v, boven = y(Math.max(van, naar)), h = Math.abs(y(naar) - y(van));
      van = naar;
      if (h / hoogte >= 0.005) kantdelen.push([boven, h, kleur]);
    }
    kantdelen.forEach(([boven, h, kleur], i) => uit.push(html`<i class="balk ${i === kantdelen.length - 1 ? (kant > 0 ? "op" : "neer") : ""} ${vaag ? "weg" : ""}"
      style="left:${links}%;width:${breed}%;top:${boven / hoogte * 100}%;height:${h / hoogte * 100}%;--c:${kleur}"></i>`));
  }
  return uit;
}

export const legendaStyles = css`
  /* legenda: elk merkteken is 12 breed en staat midden naast zijn tekst; .kol past op één regel of
     staat in twee kolommen van twee, van boven naar onder gelezen: verkoop onder inkoop. Een vijfde (of .regel3) komt op een eigen regel
     eronder. De breedte van .meet telt, niet die van het scherm: .kort is voor twee of drie teksten, .lang voor lange teksten. .kolom2 blijft in de tweede kolom. */
  .meet { container-type: inline-size; }
  .legend { display: flex; flex-wrap: wrap; gap: 6px 14px; font-size: 12.5px; line-height: 1.45; color: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
  .legend > span, .lab.merk { display: flex; align-items: center; } .legend > span { white-space: nowrap; }
  .legend > span > i, .legend > span > svg, .lab.merk > i { flex: none; width: 12px; height: 12px; border-radius: 2px; margin-right: 6px; }
  .legend > span > i.dun, .lab.merk > i.dun { height: 4px; }
  .legend > span > i.streep { height: 3px; border-radius: 1px; background: var(--c); }
  .legend > span > i.stip { background: linear-gradient(90deg, var(--c) 5px, transparent 5px 7px, var(--c) 7px); }
  .legend.kol { display: grid; grid-template: auto auto / repeat(2, minmax(0, 170px)); grid-auto-flow: column; flex: 1 1 100%; }
  .kol > :nth-child(5):not(.kolom2), .kol > .regel3 { grid-area: 3 / 1; } .kol > .regel4 { grid-area: 4 / 1; }
  @container (min-width: 400px) { .legend.kol.kort { display: flex; flex-wrap: nowrap; flex: none; } }
  @container (min-width: 650px) { .legend.kol:not(.lang) { display: flex; flex-wrap: nowrap; flex: none; } }
  @container (min-width: 740px) { .legend.kol { display: flex; flex-wrap: nowrap; flex: none; } }
`;

export const baseStyles = css`
  :host { display: block; container-type: inline-size;
    --msh-card: var(--ha-card-background, var(--card-background-color, #1c1c1c));
    --msh-line: var(--divider-color, rgba(127, 127, 127, .2));
    --msh-field: rgba(127, 127, 127, .12);
    color: var(--primary-text-color);
    font-family: var(--paper-font-body1_-_font-family, Roboto, system-ui, sans-serif); }
  * { box-sizing: border-box; min-width: 0; }
  .page { max-width: 1240px; margin: 0 auto; padding: 16px; display: flex; flex-direction: column; gap: 16px; }
  .box { background: var(--msh-card); border-radius: var(--ha-card-border-radius, 12px);
    border: var(--ha-card-border-width, 1px) solid var(--ha-card-border-color, var(--msh-line));
    padding: 18px 20px; box-shadow: var(--ha-card-box-shadow, none); }
  h2 { margin: 0; font-size: 16px; font-weight: 500; }
  .head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px 16px; }
  .row { display: flex; align-items: baseline; gap: 6px 8px; }
  .lab, .sub { font-size: 13px; color: var(--secondary-text-color); }
  .unit { font-size: 15px; color: var(--secondary-text-color); }
  .big { font-size: 40px; line-height: 1.05; font-weight: 500; font-variant-numeric: tabular-nums; }
  .mid { font-size: 24px; line-height: 1.1; font-weight: 500; font-variant-numeric: tabular-nums; }
  .pill { font-size: 12px; padding: 2px 8px; border-radius: 10px; color: #fff; white-space: nowrap; }
  .alert { border-radius: 10px; padding: 12px 14px; font-size: 14px; display: flex; gap: 10px; align-items: flex-start; line-height: 1.4; }
  .alert ha-icon { --mdc-icon-size: 20px; flex: none; }
  .alert.sell { background: rgba(154, 111, 208, .15); }
  .alert.warn { background: rgba(227, 179, 65, .16); }
  .alert b { font-weight: 500; }
  ${legendaStyles}
  /* staafgrafieken: balken als gewone vlakken over de svg, zodat rand en afronding niet meerekken (de svg rekt wel) */
  .staven { position: relative; }
  .staven > .balken { position: absolute; inset: 0; pointer-events: none; }
  .balken > * { position: absolute; }
  .balk { background: var(--msh-card); box-shadow: inset 0 0 0 1px var(--c); overflow: hidden; }
  .balk::before { content: ""; position: absolute; inset: 0; background: var(--c); opacity: .5; }
  .balk.op { border-radius: 4px 4px 0 0; } .balk.neer { border-radius: 0 0 4px 4px; }
  .balken .weg { opacity: .45; }
  .balken .nul { left: 0; right: 0; height: 1px; background: var(--secondary-text-color); opacity: .6; }
  .legend i.balk, .lab i.balk { position: relative; }
  @container (max-width: 700px) { .balk.op { border-radius: 2.5px 2.5px 0 0; } .balk.neer { border-radius: 0 0 2.5px 2.5px; } }
  .legend i.balk, .lab i.balk { border-radius: 2px; }
  .ruil { display: inline-grid; position: relative; white-space: nowrap; font-variant-numeric: tabular-nums; }
  .ruil > * { grid-area: 1 / 1; } .ruil > .ruimte, .ruil.nu > .rust { visibility: hidden; }
  .ruil > .wijst { position: absolute; left: 0; top: 0; color: var(--primary-text-color); }
  a, .link { color: var(--primary-color, #03a9f4); text-decoration: none; cursor: pointer; font-size: 14px; }
  .btn { font: inherit; font-size: 14px; font-weight: 500; color: #fff; background: var(--primary-color, #03a9f4);
    border: 0; border-radius: 8px; padding: 9px 14px 9px 12px; cursor: pointer; display: inline-flex; align-items: center;
    gap: 8px; min-height: 38px; text-decoration: none; }
  .btn ha-icon { --mdc-icon-size: 18px; }
  .btn:hover { filter: brightness(1.1); }
  .btn:focus-visible { outline: 2px solid var(--primary-text-color); outline-offset: 2px; }
  .btn.quiet { background: var(--msh-field); color: var(--primary-text-color); }
  .btn.danger { background: #c9503a; }
  .btn[disabled] { opacity: .5; cursor: default; }
  .btns { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 14px; }
`;

/** Welke statistieken het Energiedashboard gebruikt: zon (alle omvormers), inkoop, verkoop, batterij (laden en ontladen) en gas.
 * Kent de oude netvorm (flow_from/flow_to-lijsten) en die van HA 2026.12 (stat_energy_from/_to in de bron).
 * Zo tonen onze grafieken precies wat het Energiedashboard toont, ook voor uren van vóór een update van
 * de integratie. Lukt het ophalen niet (geen Energiedashboard), dan null. */
export async function energyStatIds(hass) {
  let prefs;
  try { prefs = await hass.callWS({ type: "energy/get_prefs" }); } catch (e) { return null; }
  const out = { solar: [], import: [], export: [], charge: [], discharge: [], gas: [] };
  for (const s of prefs?.energy_sources || []) {
    if (s.type === "solar" && s.stat_energy_from) out.solar.push(s.stat_energy_from);
    if (s.type === "gas" && s.stat_energy_from) out.gas.push(s.stat_energy_from);
    if (s.type === "battery") {           // van = uit de batterij, naar = erin
      if (s.stat_energy_from) out.discharge.push(s.stat_energy_from);
      if (s.stat_energy_to) out.charge.push(s.stat_energy_to);
    }
    if (s.type !== "grid") continue;
    for (const f of s.flow_from || []) if (f.stat_energy_from) out.import.push(f.stat_energy_from);
    for (const f of s.flow_to || []) if (f.stat_energy_to) out.export.push(f.stat_energy_to);
    if (s.stat_energy_from) out.import.push(s.stat_energy_from);
    if (s.stat_energy_to) out.export.push(s.stat_energy_to);
  }
  return out;
}

/** Na herladen van de integratie (bv. dynamische prijzen aan) kunnen er entiteiten bij of af zijn. Het dashboard
 * blijft dan open staan, dus de kaart haalt zelf zijn nieuwe configuratie op. Seintje: hass.panels wordt vernieuwd.
 * Aanroepen vanuit updated(). */
export async function followConfig(card, urlPath) {
  const panels = card.hass?.panels;
  if (!panels || panels === card._panelsSeen) return;
  const first = card._panelsSeen === undefined;
  card._panelsSeen = panels;
  if (first) return;
  try {
    const res = await card.hass.callWS({ type: "lovelace/config", url_path: urlPath, force: false });
    const cfg = res?.views?.[0]?.cards?.[0];
    if (panels !== card._panelsSeen || cfg?.type !== card._config?.type) return;   // er komt al een nieuwere
    if (JSON.stringify(cfg) !== JSON.stringify(card._config)) card.setConfig(cfg);
  } catch (e) { /* oude configuratie blijft staan */ }
}

/** Opwek/verbruik per uur (kWh, gas in m³ als de meter dat telt), opgeteld over meerdere statistieken, zoals het Energiedashboard het telt.
 * Het eerste uur van een statistiek telt niet (een nieuwe meter geeft daar vaak de hele meterstand) en
 * een uur boven maxKwh ook niet (meterwissel). Geeft een Map uurbegin (ms) -> kWh, alleen uren >= start. */
export async function hourlyKwh(hass, ids, start, end, maxKwh = 50) {
  const H = 3600000, m = new Map();
  if (!ids.length) return m;
  const res = await hass.callWS({
    type: "recorder/statistics_during_period", start_time: new Date(start - H).toISOString(),
    end_time: new Date(end).toISOString(), statistic_ids: ids, period: "hour", types: ["change"],
    units: { energy: "kWh", volume: "m³" },
  });
  for (const id of ids) {
    (res[id] || []).forEach((r, i) => {
      const t = typeof r.start === "number" ? r.start : Date.parse(r.start), v = r.change || 0;
      if (t < start) return;
      m.set(t, (m.get(t) ?? 0) + (i === 0 || !(v > 0) || v > maxKwh ? 0 : v));
    });
  }
  return m;
}

/* HA tekent zonne-energie standaard oranje (#ff9800); bij Mijn Slim Huis is zon geel en het huis oranje.
   Deze module laadt op elke pagina, dus ook HA's eigen energiedashboard krijgt ons geel. */
if (typeof document !== "undefined") document.documentElement.style.setProperty("--energy-solar-color", SUN);
