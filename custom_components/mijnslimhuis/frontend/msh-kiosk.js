// Mijn Slim Huis: kioskmodus voor een vast scherm (bv. een iPad aan de muur) dat inlogt als gebruiker kiosk.
// Laadt bij iedereen, maar doet alleen iets als in de gebruikersdata van de ingelogde gebruiker de kiosk aan
// staat (gezet op Systeem, zie kiosk.py). Moet werken in Safari van iPadOS 16.
import { navigate } from "./msh-common.js";

const KEY = "mijnslimhuis_kiosk";                    // gebruikersdata, ook in kiosk.py
const MODE_KEY = "mijnslimhuis_cockpit";             // weergave van Start, zie msh-start-card.js
const VIEWS = ["getallen", "wijzers", "energiestroom"];
const START = "/slimhuis-start", PRICES = "/slimhuis-stroomprijzen";
const MIN = 60000;
const BACK_AFTER = 2 * MIN;       // zo lang niet aangeraakt: terug naar het gekozen scherm
const SWAP_EVERY = MIN / 2;       // afwisselen
const DARK_AFTER = 5 * MIN;
const NIGHT = [23, 7];            // van 23:00 tot 07:00
const HOLD = 5000, CORNER = 80;   // linksboven zo lang vasthouden: kioskmodus even uit
const PAUSE_IDLE = 5 * MIN;       // daarna weer aan zodra het scherm zo lang niet is aangeraakt
const RELOAD_HOUR = 4;            // elke nacht herladen, zodat een update van de kaarten aankomt

let opts = null, timer = null, paused = false, touched = 0, home = true, swapped = 0, swap = 0, hold = null, fresh = false;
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

function wanted() {
  const prices = !!hass()?.panels?.[PRICES.slice(1)];   // alleen met dynamische prijzen
  if (!prices || opts.dashboard === "start") return START;
  return opts.dashboard === "prijzen" ? PRICES : [START, PRICES][swap];
}

function goHome() {
  window.dispatchEvent(new CustomEvent("msh-kiosk-home", { detail: { mode: VIEWS.indexOf(opts.view) } }));   // Start: venster dicht, gekozen weergave
  if (!location.pathname.startsWith(wanted())) navigate(wanted());
}

function setView() {
  try { localStorage.setItem(MODE_KEY, String(Math.max(0, VIEWS.indexOf(opts.view)))); } catch (e) { /* privévenster */ }
}

// ---------- donker scherm ----------

const night = (d) => d.getHours() >= NIGHT[0] || d.getHours() < NIGHT[1];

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
  const now = Date.now(), idle = now - touched, d = new Date(now);
  if (paused && idle > PAUSE_IDLE) { paused = false; home = false; }
  if (!isOn() || !hass()) return;
  setBars(true);
  if (fresh && hass().panels) { fresh = false; goHome(); }   // net geladen of net iets gewijzigd op Systeem
  if (!home && idle > BACK_AFTER) { home = true; swap = 0; swapped = now; setView(); goHome(); }
  const dark = idle > DARK_AFTER && (opts.dark === "altijd" || (opts.dark === "nacht" && night(d)));
  setDark(dark);
  if (home && !dark && opts.dashboard === "afwisselen" && now - swapped > SWAP_EVERY) {
    swapped = now; swap = 1 - swap; goHome();
  }
  // alleen met verbinding: anders blijft het scherm op een foutpagina staan
  if (d.getHours() === RELOAD_HOUR && now - loaded > 2 * 60 * MIN && idle > DARK_AFTER && hass().connected) location.reload();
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
}

if (!window.mshKiosk) {   // één keer per pagina
  window.mshKiosk = true;
  init().catch((e) => console.warn("Mijn Slim Huis: kioskmodus niet geladen", e));
}
