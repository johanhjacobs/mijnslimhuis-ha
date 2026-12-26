// Mijn Slim Huis: het scherm van de kiosk aan houden zolang Home Assistant daarom vraagt (kiosk_wekken.py).
//
// De Wake Lock API werkt alleen via https, en de kiosk draait thuis op http. Wel houdt Safari het scherm van een iPad aan
// zolang er een video speelt, en WebKit zet daarvoor in de app dezelfde instelling als "Keep screen on". Nagekeken in
// HTMLMediaElement::shouldDisableSleep van WebKit (Safari 16.4 tot 16.6). Dat geldt alleen voor:
// - film: een video met geluidsspoor, niet gedempt en zonder `loop`. Ons filmpje is zwart en stil. Mag pas na een tik.
// - stroom: een videostroom die via WebRTC binnenkomt, ook gedempt. Die mag zonder tik; de pagina stuurt hem naar zichzelf.
const FILM = new URL("./wakker.mp4", import.meta.url).href;
const START_IN = 10000, WEER_NA = 5 * 60000;          // zo lang mag de stroom erover doen; lukt het niet, dan later nog eens

let film = null, mag = false;                          // mag: na een tik mag het filmpje ook vanzelf starten
let stroom = null, mislukt = 0;

function video() {
  const v = document.createElement("video");
  v.setAttribute("playsinline", "");
  v.setAttribute("aria-hidden", "true");
  v.tabIndex = -1;
  v.disableRemotePlayback = true;
  v.style.cssText = "position:fixed;left:0;bottom:0;width:2px;height:2px;opacity:.01;pointer-events:none;z-index:0";
  document.body.appendChild(v);
  return v;
}

function maakFilm() {
  if (film) return film;
  film = video();
  film.preload = "auto";
  film.src = FILM;
  // niet met `loop`, want dan telt hij niet mee: ruim voor het einde terug naar het begin
  film.addEventListener("timeupdate", () => { if (film.currentTime > film.duration - 5) film.currentTime = 0; });
  return film;
}

const speelt = (v) => !!v && !v.paused && !v.ended && v.readyState > 1;

function stopStroom() {
  if (!stroom) return;
  const s = stroom;
  stroom = null;
  clearInterval(s.teken); clearTimeout(s.wacht);
  s.van.close(); s.naar.close();
  s.beeld.getTracks().forEach((t) => t.stop());
  s.v.srcObject = null; s.v.remove();
}

/** Een heel klein plaatje dat elke seconde verandert, via WebRTC van deze pagina naar deze pagina. */
async function startStroom() {
  if (stroom || Date.now() - mislukt < WEER_NA) return;
  const doek = document.createElement("canvas"), pen = doek.getContext("2d");
  if (!window.RTCPeerConnection || !doek.captureStream) { mislukt = Date.now(); return; }
  doek.width = 160; doek.height = 120;
  let n = 0;
  const verf = () => { pen.fillStyle = (n += 1) % 2 ? "#000" : "#010101"; pen.fillRect(0, 0, 160, 120); };
  verf();
  const van = new RTCPeerConnection(), naar = new RTCPeerConnection(), beeld = doek.captureStream(2), v = video();
  const s = stroom = { van, naar, beeld, v, teken: setInterval(verf, 1000) };
  const mis = () => { if (stroom === s) { mislukt = Date.now(); stopStroom(); } };
  s.wacht = setTimeout(() => { if (!speelt(v)) mis(); }, START_IN);
  v.muted = true;
  const door = (ander) => (e) => { if (e.candidate) ander.addIceCandidate(e.candidate).catch(() => { /* een ander adres kan nog lukken */ }); };
  van.onicecandidate = door(naar); naar.onicecandidate = door(van);
  naar.ontrack = (e) => { v.srcObject = e.streams[0] || new MediaStream([e.track]); v.play().catch(() => { /* zie s.wacht */ }); };
  van.onconnectionstatechange = () => { if (["failed", "closed"].includes(van.connectionState)) mis(); };
  try {
    beeld.getTracks().forEach((t) => van.addTrack(t, beeld));
    await van.setLocalDescription(await van.createOffer());
    await naar.setRemoteDescription(van.localDescription);
    await naar.setLocalDescription(await naar.createAnswer());
    await van.setRemoteDescription(naar.localDescription);
  } catch (e) { mis(); }
}

/** Binnen een tik aanroepen: daarna mag het filmpje ook vanzelf spelen, tot de pagina herlaadt. */
export function tikVoorWakker(aan) {
  if (mag) return;
  const v = maakFilm();
  mag = true;
  v.play().then(() => { if (!aan) v.pause(); }, () => { mag = false; });
}

/** Elke paar tellen aanroepen. `rustig`: er klinkt net een geluid, en een startende film zou dat stilzetten. */
export function houdWakker(aan, rustig = false) {
  if (!aan || document.hidden) {
    if (film && !film.paused) film.pause();
    stopStroom();
    return;
  }
  if (mag) {
    const v = maakFilm();
    if (speelt(v)) stopStroom();
    else if (v.paused && !rustig) v.play().catch((e) => { if (e.name === "NotAllowedError") mag = false; });
    return;
  }
  startStroom();
}

/** Waarmee houden we het scherm nu aan? */
export const wakkerDoor = () => (speelt(film) ? "film" : speelt(stroom?.v) ? "stroom" : "nee");
