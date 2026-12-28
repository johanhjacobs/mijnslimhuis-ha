// Mijn Slim Huis: korte geluiden voor de kiosk, hier zelf berekend als wav, dus zonder geluidsbestanden van anderen.
export const GELUIDEN = { drie: "Bel, drie tonen", bel: "Bel, twee tonen", gong: "Gong",
  druppels: "Druppels", vogeltje: "Vogeltje", gitaar: "Gitaar", staafjes: "Houten staafjes", gloed: "Zachte gloed" };

// per toon: begin (s), hoogte (Hz), hoe snel hij wegsterft, boventonen [veelvoud, sterkte]
const TONEN = {
  bel: [[0, 880, 3.5], [0.4, 659.3, 2.2]],
  drie: [[0, 659.3, 4], [0.18, 784, 4], [0.36, 1046.5, 2.8]],
  gong: [[0, 196, 1.8]],
};
const BOVEN = { bel: [[2, 0.3], [3, 0.1]], drie: [[2, 0.25]], gong: [[2, 0.5], [2.76, 0.35], [5.4, 0.12]] };
const STIL = Math.log(2000);      // zo ver laten uitsterven (66 dB zachter): dan hoor je geen einde meer
const NA = 0.4;                   // en nog even stilte erachter, want een tablet kapt het laatste stukje soms af
const duur = (s) => Math.max(...TONEN[s].map(([from, , fade]) => from + STIL / fade)) + NA;

// ---------- geluiden die niet op een bel lijken (Johan 28-12) ----------
const RATE = 22050, TAU = 2 * Math.PI;

/** Een klank optellen bij het geheel: `klank(t)` vanaf `van`, hooguit `lang` seconden, aan het eind netjes naar stil. */
function bij(wave, van, lang, klank) {
  const a = Math.floor(van * RATE), n = Math.min(wave.length - a, Math.floor(lang * RATE));
  for (let i = 0; i < n; i++) wave[a + i] += klank(i / RATE) * Math.min(1, (n - i) / (RATE * 0.05));
}

/** Waterdruppel: een toon die snel omhoog schiet en meteen dempt. */
function druppel(wave, van, laag, hoog, sterk) {
  let fase = 0;
  bij(wave, van, 0.45, (t) => {
    fase += TAU * (laag + (hoog - laag) * (1 - Math.exp(-t * 28))) / RATE;
    return sterk * Math.min(1, t * 300) * Math.exp(-t * 13) * (Math.sin(fase) + 0.15 * Math.sin(2 * fase));
  });
}

/** Tjilp: een korte hoge toon die van hoogte buigt. */
function tjilp(wave, van, lang, begin, eind, buiging, sterk) {
  let fase = 0;
  bij(wave, van, lang, (t) => {
    const x = t / lang, bol = Math.sin(Math.PI * x);
    fase += TAU * (begin + (eind - begin) * x + buiging * bol) / RATE;
    return sterk * bol ** 1.3 * (Math.sin(fase) + 0.08 * Math.sin(2 * fase));
  });
}

/** Snaar (Karplus-Strong): een tikje ruis dat rondgaat en steeds zachter en ronder wordt. */
function snaar(wave, van, hz, sterk, lang, ruis) {
  const lengte = RATE / hz - 0.5, n = Math.floor(lengte), rest = lengte - n, lus = new Float32Array(n + 1);
  let glad = 0, i = 0, vorig = 0;
  for (let k = 0; k <= n; k++) { glad += 0.35 * (ruis() - glad); lus[k] = glad; }
  const midden = lus.reduce((a, x) => a + x, 0) / lus.length;
  for (let k = 0; k <= n; k++) lus[k] -= midden;
  bij(wave, van, lang, () => {
    const x = lus[i], m = (1 - rest) * lus[(i + 1) % (n + 1)] + rest * x;
    lus[i] = 0.49825 * (m + vorig);
    vorig = m; i = (i + 1) % (n + 1);
    return sterk * x;
  });
}

/** Houten staafje: kort en droog. */
const staafje = (wave, van, hz, sterk) => bij(wave, van, 0.7, (t) => sterk * Math.min(1, t * 600) * (Math.exp(-t * 11) * Math.sin(TAU * hz * t)
  + 0.3 * Math.exp(-t * 38) * Math.sin(TAU * hz * 3.93 * t) + 0.1 * Math.exp(-t * 70) * Math.sin(TAU * hz * 9.2 * t)));

/** Toon die in 0,9 s opkomt en langzaam wegzakt. */
const gloei = (wave, van, hz, sterk, lang) => bij(wave, van, lang, (t) => sterk * (t < 0.9 ? 0.5 - 0.5 * Math.cos(Math.PI * t / 0.9) : Math.exp(-(t - 0.9) * 1.6))
  * (Math.sin(TAU * hz * t) + Math.sin(TAU * hz * 1.004 * t) + 0.35 * Math.sin(TAU * 2 * hz * t) + 0.12 * Math.sin(TAU * 3 * hz * t)));

// soort: [seconden, hard (1 = zoals de bel), maken]
const KLANKEN = {
  druppels: [1.9, 1, (w) => [[0, 420, 900, 1], [0.24, 560, 1250, 0.8], [0.62, 360, 760, 0.95], [0.8, 640, 1450, 0.6], [1.25, 480, 1050, 0.55]].forEach((x) => druppel(w, ...x))],
  vogeltje: [2.1, 0.64, (w) => {                       // hoog klinkt al snel hard
    for (const [van, sterk] of [[0, 1], [1.15, 0.7]]) {
      tjilp(w, van, 0.13, 2500, 3300, 350, sterk);
      tjilp(w, van + 0.19, 0.1, 3500, 2700, 300, sterk * 0.9);
      for (let i = 0; i < 5; i++) tjilp(w, van + 0.36 + i * 0.075, 0.06, 3000, 3500, -200, sterk * 0.75 * (1 - i * 0.1));
    }
  }],
  gitaar: [3.6, 1, (w) => {
    let zaad = 7;                                       // vaste ruis: elke keer hetzelfde geluid
    const ruis = () => { zaad = (zaad * 16807) % 2147483647; return zaad / 1073741823.5 - 1; };
    [196, 246.9, 293.7, 392, 493.9, 587.3].forEach((hz, i) => snaar(w, i * 0.075, hz, 1 - 0.06 * i, 3.5 - i * 0.075, ruis));
  }],
  staafjes: [1.9, 1, (w) => [[0, 523.3, 0.9], [0.14, 659.3, 0.8], [0.28, 784, 0.85], [0.56, 659.3, 0.75], [0.7, 880, 0.9], [0.98, 784, 0.7], [1.12, 1046.5, 0.8]]
    .forEach((x) => staafje(w, ...x))],
  gloed: [4.2, 1, (w) => [[0, 261.6, 1], [0.25, 329.6, 0.8], [0.5, 392, 0.75], [0.85, 587.3, 0.5]].forEach(([van, hz, sterk]) => gloei(w, van, hz, sterk, 4.2 - van))],
};

function klank(soort) {
  const [lang, hard, maak] = KLANKEN[soort], wave = new Float32Array(Math.floor(RATE * (lang + NA)));
  maak(wave);
  return wav(wave, RATE, wave.reduce((a, x) => Math.max(a, Math.abs(x)), 0) / hard);
}

/** Heel kort niets, om te proberen of de tablet geluid toelaat. */
export const stilteUrl = () => wav(new Float32Array(2205), 22050, 1);

/** Adres van het geluid, voor new Audio(). */
export function geluidUrl(soort) {
  if (KLANKEN[soort]) return klank(soort);
  const s = TONEN[soort] ? soort : "drie", rate = 22050, n = Math.floor(rate * duur(s)), end = n - rate * NA, wave = new Float32Array(n);
  let top = 0;
  for (let i = 0; i < n; i++) {
    for (const [from, hz, fade] of TONEN[s]) {
      const t = i / rate - from;
      if (t <= 0) continue;
      let x = Math.sin(2 * Math.PI * hz * t);
      for (const [times, part] of BOVEN[s]) x += part * Math.sin(2 * Math.PI * hz * times * t);
      wave[i] += Math.min(1, t * 200) * Math.exp(-fade * t) * x;
    }
    wave[i] *= Math.max(0, Math.min(1, (end - i) / (rate * 0.5)));    // netjes naar stil, anders tikt het aan het eind
    top = Math.max(top, Math.abs(wave[i]));
  }
  return wav(wave, rate, top);
}

function wav(wave, rate, top) {
  const n = wave.length;
  const v = new DataView(new ArrayBuffer(44 + n * 2)), str = (at, x) => [...x].forEach((c, i) => v.setUint8(at + i, c.charCodeAt(0)));
  str(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); str(8, "WAVEfmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true);
  v.setUint16(22, 1, true); v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  str(36, "data"); v.setUint32(40, n * 2, true);
  for (let i = 0; i < n; i++) v.setInt16(44 + i * 2, wave[i] / top * 0.7 * 32767, true);
  return URL.createObjectURL(new Blob([v.buffer], { type: "audio/wav" }));
}
