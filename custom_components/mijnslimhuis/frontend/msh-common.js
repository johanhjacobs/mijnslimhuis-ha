// Gedeelde stukken voor de kaarten Start en Systeem van Mijn Slim Huis.
import { css } from "./lit.js";

export const BUY = "#488fc2", SELL = "#9a6fd0", SELL_TEXT = "#b48ee6", SUN = "#e3b341";
export const BATT_CHARGE = "#f06292", BATT_DISCHARGE = "#4db6ac";

export const num = (v) => { const x = parseFloat(v); return Number.isFinite(x) ? x : null; };
export const ms = (v) => { const t = Date.parse(v); return Number.isNaN(t) ? null : t; };
/** Getal met een komma en een echt minteken. */
export const fx = (v, d = 1) => {
  const r = Math.round(v * 10 ** d) / 10 ** d;
  return (r === 0 ? (0).toFixed(d) : r.toFixed(d)).replace(".", ",").replace("-", "−");
};
/** Watt met een punt voor duizendtallen: 1.240. */
export const watt = (v) => Math.round(Math.abs(v)).toLocaleString("nl-NL");
/** Grote getallen (wijzers, tegels, kerngetallen) zonder duizendtalpunt: scheelt ruimte (Johan 19-12). */
export const wattBig = (v) => String(Math.round(Math.abs(v)));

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
  .legend { display: flex; gap: 6px 14px; font-size: 12.5px; color: var(--secondary-text-color); flex-wrap: wrap; }
  .legend i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 6px; vertical-align: -1px; }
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

/** Welke statistieken het Energiedashboard gebruikt: zon (alle omvormers), inkoop en verkoop.
 * Kent de oude netvorm (flow_from/flow_to-lijsten) en die van HA 2026.12 (stat_energy_from/_to in de bron).
 * Zo tonen onze grafieken precies wat het Energiedashboard toont, ook voor uren van vóór een update van
 * de integratie. Lukt het ophalen niet (geen Energiedashboard), dan null. */
export async function energyStatIds(hass) {
  let prefs;
  try { prefs = await hass.callWS({ type: "energy/get_prefs" }); } catch (e) { return null; }
  const out = { solar: [], import: [], export: [] };
  for (const s of prefs?.energy_sources || []) {
    if (s.type === "solar" && s.stat_energy_from) out.solar.push(s.stat_energy_from);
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

/** Opwek/verbruik per uur (kWh), opgeteld over meerdere statistieken, zoals het Energiedashboard het telt.
 * Het eerste uur van een statistiek telt niet (een nieuwe meter geeft daar vaak de hele meterstand) en
 * een uur boven maxKwh ook niet (meterwissel). Geeft een Map uurbegin (ms) -> kWh, alleen uren >= start. */
export async function hourlyKwh(hass, ids, start, end, maxKwh = 50) {
  const H = 3600000, m = new Map();
  if (!ids.length) return m;
  const res = await hass.callWS({
    type: "recorder/statistics_during_period", start_time: new Date(start - H).toISOString(),
    end_time: new Date(end).toISOString(), statistic_ids: ids, period: "hour", types: ["change"],
    units: { energy: "kWh" },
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
