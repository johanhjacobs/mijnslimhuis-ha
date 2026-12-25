// Mijn Slim Huis: kioskmodus voor een vast scherm (bv. een iPad aan de muur) dat inlogt als gebruiker kiosk.
// Laadt bij iedereen, maar doet alleen iets als in de gebruikersdata van de ingelogde gebruiker de kiosk aan
// staat (gezet op de beheerpagina Kiosk, zie kiosk.py). Moet werken in Safari van iPadOS 16.
import { navigate } from "./msh-common.js";

const KEY = "mijnslimhuis_kiosk";                    // gebruikersdata, ook in kiosk.py
const MODE_KEY = "mijnslimhuis_cockpit";             // weergave van Start, zie msh-start-card.js
const VIEWS = ["getallen", "wijzers", "energiestroom"];
const SCREENS = { kiosk: "/slimhuis-kiosk", start: "/slimhuis-start", prijzen: "/slimhuis-stroomprijzen" };
const MIN = 60000;
const BACK_AFTER = 2 * MIN;       // zo lang niet aangeraakt: terug naar het eerste scherm
const HOLD = 5000, CORNER = 80;   // linksboven zo lang vasthouden: kioskmodus even uit
const PAUSE_IDLE = 5 * MIN;       // daarna weer aan zodra het scherm zo lang niet is aangeraakt
const RELOAD_HOUR = 4;            // elke nacht herladen, zodat een update van de kaarten aankomt

let opts = null, timer = null, paused = false, home = true, swapped = 0, swap = 0, hold = null, fresh = false;
let touched = 0;                  // laatst aangeraakt
let seen = 0;                     // laatst beweging gezien, of een bericht op het scherm
const loaded = Date.now();

const ha = () => document.querySelector("home-assistant");
const hass = () => ha()?.hass;
const isOn = () => !!opts?.enabled && !paused;

function setBars(hide) {
  if (hass() && !!hass().kioskMode !== hide) {
    window.dispatchEvent(new CustomEvent("hass-kiosk-mode", { detail: { enable: hide } }));   // zijbalk en menuknop, regelt HA
  }
  // De titelbalk zelf laat HA staan; die verbergen we. Verandert HA zijn opbouw, dan blijft hij gewoon zichtbaar.
  const root = ha()?.shadowRoot?.querySelector("home-assistant-main")?.shadowRoot
    ?.querySelector("ha-panel-lovelace")?.shadowRoot?.querySelector("hui-root")?.shadowRoot;
  const own = root?.getElementById("msh-kiosk");
  if (hide && root && !own) {
    const st = document.createElement("style");
    st.id = "msh-kiosk";
    st.textContent = ":host{--header-height:0px!important}.header{display:none!important}";
    root.appendChild(st);
  } else if (!hide) own?.remove();
}

/** De gekozen schermen die er nu zijn: Stroomprijzen bestaat alleen met dynamische prijzen. */
function screens() {
  const list = opts.screens.map((s) => SCREENS[s]).filter((p) => p && hass()?.panels?.[p.slice(1)]);
  return list.length ? list : [SCREENS.start];
}

function goTo(i) {
  const list = screens(), path = list[i % list.length];
  window.dispatchEvent(new CustomEvent("msh-kiosk-home", { detail: { mode: VIEWS.indexOf(opts.view) } }));   // Start: venster dicht, gekozen weergave
  if (location.pathname !== path && !location.pathname.startsWith(`${path}/`)) navigate(path);
}

function setView() {
  try { localStorage.setItem(MODE_KEY, String(Math.max(0, VIEWS.indexOf(opts.view)))); } catch (e) { /* privévenster */ }
}

// ---------- donker scherm ----------

const minutes = (hm) => { const [h, m] = hm.split(":"); return h * 60 + +m; };
function night(d) {
  const t = d.getHours() * 60 + d.getMinutes(), a = minutes(opts.night_from), b = minutes(opts.night_to);
  return a <= b ? t >= a && t < b : t >= a || t < b;
}

function setDark(dark) {
  let el = document.getElementById("msh-kiosk-dark");
  if (!dark) { el?.remove(); return; }
  if (!el) {
    el = document.createElement("div");
    el.id = "msh-kiosk-dark";
    el.style.cssText = "position:fixed;top:0;right:0;bottom:0;left:0;z-index:2147483647;background:#000;color:#4a4a4a;"
      + "display:flex;align-items:center;justify-content:center;font:300 120px Roboto,system-ui,sans-serif;"
      + "font-variant-numeric:tabular-nums;touch-action:none;user-select:none;-webkit-user-select:none";
    // de eerste tik maakt alleen het scherm wakker
    el.addEventListener("click", (e) => { e.stopPropagation(); touched = Date.now(); setDark(false); });
    document.body.appendChild(el);
  }
  const text = new Date().toLocaleTimeString("nl-NL", { hour: "2-digit", minute: "2-digit" });
  if (el.textContent !== text) el.textContent = text;
}

// ---------- lus ----------

function tick() {
  const now = Date.now(), d = new Date(now);
  if (paused && now - touched > PAUSE_IDLE) { paused = false; home = false; }
  if (!isOn() || !hass()) return;
  setBars(true);
  if (opts.motion && hass().states[opts.motion]?.state === "on") seen = now;
  if (fresh && hass().panels) { fresh = false; goTo(0); }   // net geladen of net iets gewijzigd
  if (!home && now - touched > BACK_AFTER) { home = true; swap = 0; swapped = now; setView(); goTo(0); }
  const quiet = now - Math.max(touched, seen);
  const dark = quiet > opts.dark_after * MIN && (opts.dark === "altijd" || (opts.dark === "nacht" && night(d)));
  setDark(dark);
  if (home && !dark && opts.screens.length > 1 && now - swapped > opts.swap * 1000) { swapped = now; goTo(++swap); }
  // alleen met verbinding: anders blijft het scherm op een foutpagina staan
  if (d.getHours() === RELOAD_HOUR && now - loaded > 2 * 60 * MIN && quiet > 5 * MIN && hass().connected) location.reload();
}

function onTouch(e) {
  if (!opts?.enabled) return;
  touched = Date.now(); home = false;
  clearTimeout(hold);
  if (!paused && e.clientX < CORNER && e.clientY < CORNER) {
    hold = setTimeout(() => { paused = true; touched = Date.now(); setDark(false); setBars(false); }, HOLD);
  }
}
const release = () => clearTimeout(hold);

function apply(value) {
  const was = !!opts?.enabled, before = JSON.stringify(opts);
  opts = value || null;
  window.mshKioskOptions = opts;                                       // voor msh-kiosk-card.js
  window.dispatchEvent(new CustomEvent("msh-kiosk-options"));
  if (!opts?.enabled) {
    if (was) { clearInterval(timer); timer = null; paused = false; setDark(false); setBars(false); }
    return;
  }
  if (JSON.stringify(opts) === before) return;   // opnieuw verbonden, niets veranderd
  paused = false; home = true; swap = 0; swapped = Date.now(); touched = Date.now(); fresh = true;
  setView(); setDark(false);
  if (!timer) timer = setInterval(tick, 500);
  tick();
}

async function init() {
  for (let i = 0; !window.hassConnection && i < 100; i++) await new Promise((r) => setTimeout(r, 100));
  if (!window.hassConnection) return;
  const { conn } = await window.hassConnection;
  await conn.subscribeMessage((m) => apply(m.value), { type: "frontend/subscribe_user_data", key: KEY });
  window.addEventListener("pointerdown", onTouch, true);
  for (const ev of ["pointerup", "pointercancel"]) window.addEventListener(ev, release, true);
  window.addEventListener("msh-kiosk-wake", () => { seen = Date.now(); if (isOn()) setDark(false); });
}

if (!window.mshKiosk) {   // één keer per pagina
  window.mshKiosk = true;
  init().catch((e) => console.warn("Mijn Slim Huis: kioskmodus niet geladen", e));
}
