// Mijn Slim Huis: korte geluiden voor de kiosk, hier zelf berekend als wav, dus zonder geluidsbestanden van anderen.
export const GELUIDEN = { drie: "Bel, drie tonen", bel: "Bel, twee tonen", gong: "Gong" };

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

/** Heel kort niets, om te proberen of de tablet geluid toelaat. */
export const stilteUrl = () => wav(new Float32Array(2205), 22050, 1);

/** Adres van het geluid, voor new Audio(). */
export function geluidUrl(soort) {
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
