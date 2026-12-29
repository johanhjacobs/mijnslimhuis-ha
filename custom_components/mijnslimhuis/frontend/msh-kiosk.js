// Mijn Slim Huis: kioskmodus voor een vast scherm (bv. een iPad aan de muur) dat inlogt als gebruiker kiosk.
// Laadt bij iedereen, maar doet alleen iets als in de gebruikersdata van de ingelogde gebruiker de kiosk aan
// staat (gezet op de beheerpagina Kiosk, zie kiosk.py). Moet werken in Safari van iPadOS 16.
import { navigate } from "./msh-common.js";
import { geluidUrl, stilteUrl } from "./msh-geluid.js";
import { houdWakker, tikVoorWakker, wakkerDoor } from "./msh-wakker.js";

const VERSION = import.meta.url.match(/_static_([^/]+)\//)?.[1];   // zie dashboards.py
const RELOAD_KEY = "mijnslimhuis_kiosk_reload";      // voor welke versie en wanneer er herladen is
const RELOAD_AGAIN = 60 * 60000;                     // hielp herladen niet, dan pas na zo lang nog eens
const NOTE_KEY = "mijnslimhuis_kiosk_note";          // laatst getoonde bericht, ook na herladen niet nog eens
const KEY = "mijnslimhuis_kiosk";                    // gebruikersdata, ook in kiosk.py
const MODE_KEY = "mijnslimhuis_cockpit";             // weergave van Start, zie msh-start-card.js
const VIEWS = ["getallen", "wijzers", "energiestroom"];
const SCREENS = { kiosk: "/slimhuis-kiosk", start: "/slimhuis-start", prijzen: "/slimhuis-stroomprijzen" };
const MIN = 60000;
const BACK_AFTER = 2 * MIN;       // zo lang niet aangeraakt: terug naar het eerste scherm
const HOLD = 3000, CORNER = 120;  // linksboven zo lang vasthouden: kioskmodus even uit
const TAPS = 5, TAPS_IN = 3000;   // of zo vaak snel tikken
const PAUSE_IDLE = 5 * MIN;       // daarna weer aan zodra het scherm zo lang niet is aangeraakt
const KEEP_KEY = "mijnslimhuis_kiosk_aan", KEEP_FOR = 10 * MIN;
const BEAT = 10000;               // zo vaak laten weten dat het scherm aan is (kiosk_wekken.py)
const NOTE_ICONS = { vaatwasser: "mdi:dishwasher", seintje: "mdi:cellphone-message" };
const RELOAD_HOUR = 4;            // elke nacht herladen, zodat een update van de kaarten aankomt

let opts = null, timer = null, paused = false, home = true, swapped = 0, swap = 0, hold = null, fresh = false, taps = [];
let touched = 0;                  // laatst aangeraakt
let beat = 0, shown = null, note = null, listening = false, chime = null, primed = false, free = null, hint = null, silent = false;   // laatste teken aan Home Assistant, laatst getoonde bericht
// silent: het laatste bericht bleef stil. primed: na een tik mag het geluid, tot de pagina herlaadt. free: de tablet laat geluid altijd toe (null: nog niet geprobeerd)
let keep = false, keepAt = 0;     // Home Assistant wil dat het scherm aan blijft (kiosk_wekken), en wanneer we dat het laatst hoorden
let leaving = false;              // de pagina gaat weg (herladen), het scherm blijft aan
const reload = () => { leaving = true; location.reload(); };
const loaded = Date.now();
// Herladen of herstart Home Assistant, dan blijft de laatste afspraak nog even staan. Anders is het scherm in die tijd al uit.
try { const at = +sessionStorage.getItem(KEEP_KEY); if (loaded - at < KEEP_FOR) { keep = true; keepAt = at; } } catch (e) { /* privévenster */ }
function setKeep(v) {                                  // null: Home Assistant is net gestart en weet het nog niet
  if (v === null || v === undefined) return;
  keep = v; keepAt = v ? Date.now() : 0;
  try { if (v) sessionStorage.setItem(KEEP_KEY, String(keepAt)); else sessionStorage.removeItem(KEEP_KEY); } catch (e) { /* privévenster */ }
}
const holding = () => ({ hold: keep ? wakkerDoor() : undefined, age: Math.round((Date.now() - loaded) / 1000) });

const ha = () => document.querySelector("home-assistant");
const hass = () => ha()?.hass;
export const isOn = () => !!opts?.enabled && !paused;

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

// ---------- teken van leven en berichten ----------

/** Staat het scherm al aan, dan komt een bericht meteen en niet pas bij het volgende teken. */
async function listen() {
  if (listening) return;
  listening = true;
  try {
    const { conn } = await window.hassConnection;      // meldt zich na een onderbreking zelf weer aan
    await conn.subscribeMessage((n) => { if (opts?.enabled && !document.hidden && n.id !== shown) showNote(n); }, { type: "mijnslimhuis/kiosk/notes" });
  } catch (e) { listening = false; }
}

const inApp = () => !!(window.webkit?.messageHandlers?.externalBus || window.externalApp || window.externalAppV2);

/** Het scherm gaat uit: zeg dat meteen, want het kan zijn dat het aan moet blijven. Niet bij herladen. */
function sendAway() {
  if (!opts?.enabled || !inApp() || leaving || !hass()?.connected) return;
  hass().callWS({ type: "mijnslimhuis/kiosk/away", ...holding() }).catch(() => { /* al weg: dan merkt Home Assistant het na 25 s */ });
}

/** Laat Home Assistant weten dat het scherm aan is. Slaapt de tablet, dan loopt dit niet en kan hij gewekt worden. */
async function sendBeat() {
  if (!opts?.enabled || document.hidden || !hass()?.connected) return;
  beat = Date.now();
  listen();
  try {
    const r = await hass().callWS({ type: "mijnslimhuis/kiosk/alive", app: inApp(), sound: soundState(), ...holding() });
    setKeep(r.keep);
    if (renew(r.version)) return;                      // een bericht komt na het herladen
    if (r.note && r.note.id !== shown) showNote(r.note);
  } catch (e) { /* geen verbinding of nog niet gestart: volgende keer weer */ }
}

// ---------- geluid ----------

/** Steeds hetzelfde Audio-element, want daar geldt de toestemming van een tik voor. */
function player() {
  if (!chime) chime = new Audio();
  if (chime.dataset.kind !== opts.chime) { chime.dataset.kind = opts.chime; chime.src = geluidUrl(opts.chime); }
  return chime;
}

/** Een iPad laat een pagina pas geluid maken na een tik, tenzij dat in de app vrij is gezet. Na de eerste tik mag dit
 *  ene geluid daarna ook vanzelf, tot de pagina herlaadt. Tik je op de vraag om geluid, of op een bericht dat stil bleef,
 *  dan hoor je het meteen: zo weet je dat het werkt. */
async function prime(e) {
  if (opts?.enabled) tikVoorWakker(keep);              // eerst: een startende film zet ander geluid stil
  if (free || primed || !opts?.enabled) return;
  primed = true;
  const a = player(), aloud = silent || !!hint?.contains(e.target);
  silent = false;
  a.muted = !aloud;
  try {
    a.currentTime = 0;
    await a.play();
    if (!aloud) { a.pause(); a.currentTime = 0; }
  } catch (err) { primed = false; }
  a.muted = false;
  askTap();
}

/** Bij het laden met een stil geluidje proberen of het zonder tik mag. Zo weten we het voor er een bericht komt. */
async function probe() {
  if (free !== null || document.hidden) return;
  free = false;
  try { await new Audio(stilteUrl()).play(); free = true; } catch (e) { /* pas na een tik */ }
  askTap();
}

const soundState = () => (free ? "altijd" : primed ? "tik" : free === false ? "nee" : undefined);

/** Mag er pas geluid na een tik, zeg dat dan op het scherm. Anders merkt niemand dat berichten stil blijven. */
function askTap() {
  const need = isOn() && opts.sound && free === false && !primed;
  if (!need) { hint?.remove(); hint = null; return; }
  if (hint) return;
  hint = document.createElement("button");
  hint.id = "msh-kiosk-tik";
  hint.textContent = "Tik hier voor geluid bij berichten";
  hint.style.cssText = "position:fixed;left:50%;bottom:18px;transform:translateX(-50%);z-index:2147483646;border:0;border-radius:99px;padding:14px 26px;"
    + "background:#488fc2;color:#fff;font:600 18px/1.2 Roboto,system-ui,sans-serif;box-shadow:0 2px 12px rgba(0,0,0,.45);cursor:pointer";
  hint.addEventListener("click", (e) => e.stopPropagation());      // prime luistert op window en kreeg de tik al
  document.body.appendChild(hint);
}

const wait = (t) => new Promise((r) => setTimeout(r, t));

/** Speel het geluid en kijk of het echt loopt. Net wakker doet een iPad daar soms seconden over, dus niet te snel opgeven. */
async function play(a) {
  a.muted = false; a.currentTime = 0;
  await Promise.race([a.play(), wait(4000).then(() => { throw new Error("start niet"); })]);
  for (let i = 0; i < 20; i++) {
    if (a.currentTime > 0) return;
    await wait(200);
  }
  throw new Error("staat stil");
}

/** Geluid bij een bericht. Mag het niet van de tablet, dan stuurt Home Assistant een melding met geluid. */
async function ring() {
  let page = false, why = "";
  for (let i = 0; i < 2 && !page; i++) {
    try {
      await play(player());
      page = primed = true;                            // mag dus: een tik hoeft (en mag) het geluid niet meer onderbreken
    } catch (e) {
      why = e.name === "Error" ? e.message : e.name;
      if (why === "NotAllowedError") { primed = false; break; }      // toestemming weg: weer om een tik vragen
      await wait(500);
    }
  }
  if (!page) { chime?.pause(); silent = true; setTimeout(() => { silent = false; }, 30000); }
  askTap();
  try { await hass().callWS({ type: "mijnslimhuis/kiosk/sounded", page, why }); } catch (e) { /* geen verbinding */ }
}

/** Home Assistant heeft een nieuwere versie dan deze pagina: herladen. Niemand doet dat met de hand op een vast scherm.
 *  Zonder opslag niet, want dan kunnen we niet onthouden dat het al geprobeerd is en blijft hij misschien herladen. */
function renew(version) {
  if (!version || !VERSION || version === VERSION) return false;
  try {
    const last = JSON.parse(localStorage.getItem(RELOAD_KEY) || "{}");
    if (last.version === version && Date.now() - last.at < RELOAD_AGAIN) return false;
    localStorage.setItem(RELOAD_KEY, JSON.stringify({ version, at: Date.now() }));
  } catch (e) { return false; }
  reload();
  return true;
}

function showNote(n) {
  shown = n.id;
  try { localStorage.setItem(NOTE_KEY, n.id); } catch (e) { /* privévenster */ }
  strip(NOTE_ICONS[n.kind] || "mdi:bell-ring", n.title, n.text, n.sound);
}

/** Bericht in de strook onderaan: op de plek van het prijsverloop, de rest van het scherm blijft staan. Is dat verloop er
 *  niet (uitgezet, of een ander scherm), dan even groot onderaan. */
function strip(icon, title, text, sound) {
  note?.remove();
  const el = note = document.createElement("div"), sign = document.createElement("ha-icon"), words = document.createElement("div");
  const lines = [[title, 700, 0.36], [text, 400, 0.24]].filter(([x]) => x).map(([x, weight, size]) => {
    const d = document.createElement("div");
    d.textContent = x;
    d.style.cssText = `font-weight:${weight};line-height:1.2;overflow:hidden;text-overflow:ellipsis`;
    words.appendChild(d);
    return [d, size];
  });
  el.id = "msh-kiosk-note";
  el.setAttribute("role", "status");
  el.style.cssText = "position:fixed;box-sizing:border-box;z-index:2147483647;background:#15803d;color:#fff;display:flex;align-items:center;"
    + "border-radius:14px;overflow:hidden;font-family:Roboto,system-ui,sans-serif;user-select:none;-webkit-user-select:none";
  sign.icon = icon; sign.style.flex = "none";
  words.style.cssText = "flex:1;min-width:0";
  el.append(sign, words);
  document.body.appendChild(el);
  const place = () => {
    const r = window.mshKioskCourse?.(), there = r && r.width > 0 && r.height > 0;
    const h = Math.max(there ? r.height : 0, 96), w = there ? r.width : innerWidth - 28, bottom = there ? innerHeight - r.bottom : 14;
    Object.assign(el.style, { left: `${there ? r.left : 14}px`, width: `${w}px`, height: `${h}px`, bottom: `${bottom}px`, padding: `0 ${h * 0.25}px`, gap: `${h * 0.22}px` });
    sign.style.setProperty("--mdc-icon-size", `${h * 0.6}px`);
    sign.style.width = sign.style.height = `${h * 0.6}px`;       // het icoon laadt later, maar neemt nu al zijn plek in
    for (const [d, size] of lines) {                   // zo groot als het past: van een afstand te lezen
      const px = h * size * (lines.length > 1 ? 1 : 1.2);
      d.style.fontSize = `${px}px`;
      d.style.whiteSpace = "nowrap";
      const fits = d.clientWidth / d.scrollWidth;
      if (fits < 0.62) { d.style.whiteSpace = "normal"; d.style.maxHeight = "2.4em"; d.style.fontSize = `${Math.min(px, h * 0.22)}px`; }   // twee regels
      else if (fits < 1) d.style.fontSize = `${Math.floor(px * fits * 0.97)}px`;
    }
  };
  place();
  const follow = setInterval(place, 1000);             // gedraaid, of de pagina was nog aan het laden
  const close = () => { el.remove(); clearInterval(follow); };
  el.addEventListener("click", (e) => { e.stopPropagation(); close(); });
  setTimeout(close, (opts?.note_for || 20) * 1000);
  if (sound) setTimeout(ring, 500);                    // net gewekt: even wachten, anders breekt het geluid af
  // kort oplichten, zodat je ook ziet dat er een nieuw bericht is als er nog een stond
  el.animate?.([{ opacity: 0 }, { opacity: 1 }], 400);
  sign.animate?.([{ transform: "scale(.6)" }, { transform: "scale(1.15)" }, { transform: "none" }], 600);
}

// ---------- lus ----------

function tick() {
  const now = Date.now(), d = new Date(now);
  if (now - beat > BEAT) sendBeat();
  if (keep && now - keepAt > KEEP_FOR) keep = false;       // zo lang niets gehoord
  houdWakker(keep && !!opts?.enabled, !!chime && !chime.paused);
  if (paused && now - touched > PAUSE_IDLE) { paused = false; home = false; }
  askTap();
  if (!isOn() || !hass()) return;
  probe();
  setBars(true);
  if (fresh && hass().panels) { fresh = false; goTo(0); }   // net geladen of net iets gewijzigd
  if (!home && now - touched > BACK_AFTER) { home = true; swap = 0; swapped = now; setView(); goTo(0); }
  if (home && opts.screens.length > 1 && now - swapped > opts.swap * 1000) { swapped = now; goTo(++swap); }
  // alleen met verbinding: anders blijft het scherm op een foutpagina staan
  // en niet als het geluid aan een tik hangt: na het herladen is het dan stil tot er weer iemand tikt
  if (d.getHours() === RELOAD_HOUR && !(opts.sound && primed && !free) && now - loaded > 2 * 60 * MIN && now - touched > 5 * MIN && hass().connected) reload();
}

function onTouch(e) {
  if (!opts?.enabled) return;
  touched = Date.now(); home = false;
  clearTimeout(hold);
  if (paused || e.clientX >= CORNER || e.clientY >= CORNER) { taps = []; return; }
  const pause = () => { paused = true; taps = []; touched = Date.now(); setBars(false); };
  taps = [...taps.filter((t) => touched - t < TAPS_IN), touched];
  if (taps.length >= TAPS) pause(); else hold = setTimeout(pause, HOLD);
}
const release = () => clearTimeout(hold);

function apply(value) {
  const was = !!opts?.enabled, before = JSON.stringify(opts);
  opts = value || null;
  window.mshKioskOptions = opts;                                       // voor msh-kiosk-card.js
  window.dispatchEvent(new CustomEvent("msh-kiosk-options"));
  if (!opts?.enabled) {
    if (was) { note?.remove(); hint?.remove(); hint = null; clearInterval(timer); timer = null; paused = false; keep = false; houdWakker(false); setBars(false); }
    return;
  }
  if (JSON.stringify(opts) === before) return;   // opnieuw verbonden, niets veranderd
  paused = false; home = true; swap = 0; swapped = Date.now(); touched = Date.now(); fresh = true;
  setView();
  if (!timer) timer = setInterval(tick, 500);
  tick();
}

async function init() {
  for (let i = 0; !window.hassConnection && i < 100; i++) await new Promise((r) => setTimeout(r, 100));
  if (!window.hassConnection) return;
  const { conn } = await window.hassConnection;
  await conn.subscribeMessage((m) => apply(m.value), { type: "frontend/subscribe_user_data", key: KEY });
  window.addEventListener("pointerdown", onTouch, true);
  // Niet bij pointercancel: die komt op een iPad al bij de kleinste beweging, terwijl de vinger er nog op staat.
  // Pas touchend zegt dat hij echt los is.
  window.addEventListener("pointerup", release, true);
  window.addEventListener("click", prime, true);
  window.addEventListener("msh-kiosk-alert", ({ detail: d }) => { if (isOn()) strip(d.icon, d.title, "", opts.sound); });   // msh-kiosk-card.js
  for (const ev of ["touchend", "touchcancel"]) window.addEventListener(ev, release, { capture: true, passive: true });
  try { shown = localStorage.getItem(NOTE_KEY); } catch (e) { /* privévenster */ }
  document.addEventListener("visibilitychange", () => { if (document.hidden) sendAway(); else sendBeat(); });
  window.addEventListener("pagehide", () => { leaving = true; });
  window.addEventListener("pageshow", () => { leaving = false; });
  conn.addEventListener("ready", () => setTimeout(sendBeat, 300));      // net gewekt: meteen het bericht ophalen
}

if (!window.mshKiosk) {   // één keer per pagina
  window.mshKiosk = true;
  init().catch((e) => console.warn("Mijn Slim Huis: kioskmodus niet geladen", e));
}
