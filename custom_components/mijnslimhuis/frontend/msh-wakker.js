// Mijn Slim Huis: het scherm van de kiosk aan houden zolang Home Assistant daarom vraagt (kiosk_wekken.py).
//
// De Wake Lock API werkt alleen via https, en de kiosk draait thuis op http. Wel houdt Safari het scherm van een iPad aan
// zolang er een video speelt, en WebKit zet daarvoor in de app dezelfde instelling als "Keep screen on". Nagekeken in
// HTMLMediaElement::shouldDisableSleep van WebKit (Safari 16.4 tot 16.6). Dat geldt alleen voor:
// - film: een video met geluidsspoor, niet gedempt en zonder `loop`. Ons filmpje is zwart en stil. Mag pas na een tik.
// - stroom: een videostroom met een spoor van een ander apparaat (WebRTC), ook gedempt. Die mag zonder tik. Zo'n spoor is
//   er al zodra je een verbinding voorbereidt: er hoeft niets verbonden te worden, dus het netwerk doet er niet toe.
// Ze lopen naast elkaar. Valt er een even weg (een geluid, het einde van de film), dan houdt de ander het scherm aan; want
// zodra niets het meer aan houdt, dimt een iPad die al lang niet is aangeraakt vaak meteen.
const FILM = new URL("./wakker.mp4", import.meta.url).href;
const START_IN = 2500, VAAK = 10, WEER_NA = 60000;     // lukt de stroom niet binnen START_IN, dan een nieuwe; na VAAK keer rustiger aan

let film = null, mag = false;                          // mag: na een tik mag het filmpje ook vanzelf starten
let stroom = null, pogingen = 0;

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
  clearInterval(s.teken);
  s.pc.close();
  s.beeld.getTracks().forEach((t) => t.stop());
  s.v.srcObject = null; s.v.remove();
}

/** Een heel klein plaatje dat elke seconde verandert, met het spoor van de voorbereide verbinding ernaast. Safari toont een van
 *  de twee sporen en kiest dat willekeurig. Kiest hij het lege, dan speelt er niets en maken we een nieuwe. */
function startStroom() {
  const doek = document.createElement("canvas"), pen = doek.getContext("2d");
  if (!window.RTCPeerConnection || !doek.captureStream) return;
  pogingen += 1;
  doek.width = 160; doek.height = 120;
  let n = 0;
  const verf = () => { pen.fillStyle = (n += 1) % 2 ? "#000" : "#010101"; pen.fillRect(0, 0, 160, 120); };
  verf();
  const beeld = doek.captureStream(2), pc = new RTCPeerConnection(), v = video();
  stroom = { pc, beeld, v, sinds: Date.now(), teken: setInterval(verf, 1000) };
  beeld.addTrack(pc.addTransceiver("video", { direction: "recvonly" }).receiver.track);
  v.muted = true;
  v.srcObject = beeld;
  v.play().catch(() => { /* houdWakker kijkt of hij speelt */ });
}

function houdStroom() {
  if (speelt(stroom?.v)) { stroom.sinds = Date.now(); pogingen = 0; return; }
  if (stroom) {
    const al = Date.now() - stroom.sinds;
    if (al < START_IN) { if (stroom.v.paused) stroom.v.play().catch(() => { /* straks een nieuwe */ }); return; }
    if (pogingen >= VAAK && al < WEER_NA) return;
    stopStroom();
  }
  try { startStroom(); } catch (e) { stopStroom(); }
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
  houdStroom();
  if (!mag) return;
  const v = maakFilm();
  if (v.paused && !rustig) v.play().catch((e) => { if (e.name === "NotAllowedError") mag = false; });
}

/** Waarmee houden we het scherm nu aan? */
export function wakkerDoor() {
  const f = speelt(film), s = speelt(stroom?.v);
  return f && s ? "beide" : f ? "film" : s ? "stroom" : "nee";
}
