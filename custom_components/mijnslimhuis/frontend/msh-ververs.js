// Mijn Slim Huis: staat er na een update nog een oude pagina open, ververs die dan. De kaarten worden alleen bij het laden
// van de pagina opgehaald, dus zonder verversen blijven de oude schermen staan. Is de bewoner bezig, dan komt er een balkje.
// De kiosk doet dit zelf (msh-kiosk.js).
import { isOn } from "./msh-kiosk.js";

const VERSION = import.meta.url.match(/_static_([^/]+)\//)?.[1];   // zie dashboards.py
const KEY = "mijnslimhuis_ververst";                // per tabblad: voor welke versie en wanneer er ververst is
const AGAIN = 60 * 60000;                           // hielp dat niet, dan pas na zo lang nog eens: nooit blijven herladen
const RUST = 60000;                                 // zo lang niets aangeraakt: niemand is bezig
const TIK = 5000, POGINGEN = 60;                    // na een herstart duurt het even tot de integratie er is

let nieuw = null, vraag = POGINGEN, verbinding = null, bezig = false, aangeraakt = 0, getypt = false, pad = location.pathname, balk = null;

const hass = () => document.querySelector("home-assistant")?.hass;
const vanOns = () => location.pathname.startsWith("/slimhuis-");

/** Al geprobeerd? Zonder opslag kunnen we dat niet onthouden, en dan verversen we niet. */
function geprobeerd() {
  try {
    const v = JSON.parse(sessionStorage.getItem(KEY) || "{}");
    return v.versie === nieuw && Date.now() - v.op < AGAIN;
  } catch (e) { return true; }
}

function ververs() {
  try { sessionStorage.setItem(KEY, JSON.stringify({ versie: nieuw, op: Date.now() })); } catch (e) { return; }
  location.reload();
}

function toonBalk(aan) {
  if (!aan) { balk?.remove(); balk = null; return; }
  if (balk) return;
  balk = document.createElement("button");
  balk.type = "button";
  balk.textContent = "Nieuwe versie, tik om te verversen";
  balk.style.cssText = "position:fixed;left:50%;transform:translateX(-50%);bottom:calc(16px + env(safe-area-inset-bottom,0px));z-index:99;border:0;"
    + "border-radius:10px;padding:13px 20px;font:500 14px Roboto,system-ui,sans-serif;white-space:nowrap;color:#fff;background:#1f6f4a;"
    + "box-shadow:0 4px 16px rgba(0,0,0,.3);cursor:pointer";
  balk.addEventListener("click", ververs);
  document.body.append(balk);
}

async function kijk(h) {
  if (bezig || !vraag || !h.connected) return;
  bezig = true; vraag--;
  try {
    const { versie } = await h.callWS({ type: "mijnslimhuis/versie" });
    nieuw = versie && versie !== VERSION ? versie : null;
    vraag = 0;
  } catch (e) { /* de integratie start nog: straks nog eens */ }
  bezig = false;
}

async function tik() {
  const h = hass();
  if (!h?.connection) return;
  if (h.connection !== verbinding) {
    verbinding = h.connection;
    verbinding.addEventListener("ready", () => { vraag = POGINGEN; });     // opnieuw verbonden, bv. na een herstart
  }
  if (location.pathname !== pad) { pad = location.pathname; getypt = false; }   // ander dashboard: het formulier is weg
  await kijk(h);
  if (!nieuw || !vanOns() || isOn() || geprobeerd()) { toonBalk(false); return; }
  if (getypt || (!document.hidden && Date.now() - aangeraakt < RUST)) toonBalk(true);
  else if (h.connected) ververs();
}

if (VERSION) {
  for (const soort of ["pointerdown", "keydown", "wheel", "touchmove"]) window.addEventListener(soort, () => { aangeraakt = Date.now(); }, { capture: true, passive: true });
  window.addEventListener("input", () => { getypt = true; aangeraakt = Date.now(); }, true);
  setInterval(tik, TIK);
}
