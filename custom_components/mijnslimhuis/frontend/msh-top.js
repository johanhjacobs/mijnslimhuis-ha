// Mijn Slim Huis: welke grootverbruikers op de kiosk staan als ze er niet allemaal naast elkaar passen (Johan 28-12):
// de grootste, zonder steeds te wisselen. Iedereen houdt zijn plek; wie eruit gaat, geeft zijn plek aan wie erin komt.
const TERUG = 5 * 60e3;           // een oven of kookplaat schakelt steeds aan en uit: het hoogste verbruik van 5 minuten telt
const WACHT = 60e3;               // hoogstens één keer per minuut wisselen
const GROTER = 1.25, WATT = 100;  // en alleen voor een apparaat dat duidelijk meer verbruikt

export class Top {
  constructor() { this.rij = []; this.piek = new Map(); this.gewisseld = -Infinity; }

  /** lijst = [{id, w, aan, klaar}], al gefilterd en op volgorde. Geeft de apparaten die te zien zijn, van links naar rechts. */
  kies(lijst, plek, nu = Date.now()) {
    const op = new Map(lijst.map((x) => [x.id, x]));
    for (const id of this.piek.keys()) if (!op.get(id)?.aan) this.piek.delete(id);
    for (const x of lijst) if (x.aan) this.piek.set(x.id, [...(this.piek.get(x.id) || []).filter(([t]) => nu - t < TERUG), [nu, x.w || 0]]);
    const soort = (id) => (op.get(id).aan ? 2 : op.get(id).klaar ? 1 : 0), hoogste = (id) => Math.max(0, ...(this.piek.get(id) || []).map(([, w]) => w));
    const groot = (a, b) => soort(b) - soort(a) || hoogste(b) - hoogste(a);       // de grootste vooraan
    const buiten = () => lijst.map((x) => x.id).filter((id) => !this.rij.includes(id)).sort(groot);
    // een vrijgekomen plek gaat naar de grootste die nog niet te zien was, een nieuwe komt achteraan
    this.rij.forEach((id, i) => { if (!op.has(id)) this.rij[i] = null; });
    const nieuw = buiten().slice(0, Math.max(0, plek - this.rij.filter((id) => id !== null).length));
    this.rij = this.rij.map((id) => id ?? nieuw.shift() ?? null).filter((id) => id !== null);
    this.rij.push(...lijst.map((x) => x.id).filter((id) => nieuw.includes(id)));
    if (this.rij.length > plek) { const blijft = [...this.rij].sort(groot).slice(0, plek); this.rij = this.rij.filter((id) => blijft.includes(id)); }
    const kleinste = [...this.rij].sort(groot).pop(), grootste = buiten()[0];
    if (kleinste && grootste) {
      const meer = soort(grootste) - soort(kleinste);
      if (meer > 0 || (!meer && soort(grootste) === 2 && nu - this.gewisseld >= WACHT && hoogste(grootste) > hoogste(kleinste) * GROTER + WATT)) {
        this.rij[this.rij.indexOf(kleinste)] = grootste; this.gewisseld = nu;
      }
    }
    return this.rij.map((id) => op.get(id));
  }
}
