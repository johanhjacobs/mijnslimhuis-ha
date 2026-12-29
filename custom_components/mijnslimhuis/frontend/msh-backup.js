// De laatste backup downloaden, net als de knop in Home Assistant zelf. Alleen voor beheerders: Home Assistant weigert het
// bij anderen, en in een backup staan tokens en de wachtwoorden van koppelingen. Home Assistant haalt de versleuteling eraf tijdens het downloaden.

const LOKAAL = ["hassio.local", "backup.local"];

export const IN_APPLE_APP = !!window.webkit?.messageHandlers?.getExternalAuth;

/** Een fout met een tekst voor de klant. */
class Melding extends Error {}

/** De nieuwste backup waar Home Assistant zelf in zit (dus niet die van één app vlak voor een update). */
export const nieuwste = (backups) => backups.filter((b) => b.homeassistant_included && Object.keys(b.agents).length)
  .reduce((a, b) => (!a || Date.parse(b.date) > Date.parse(a.date) ? b : a), null);

/** Zoekt de backup en kijkt of hij te openen is: {id, plek, sleutel, tijd, bytes}. */
export async function zoekBackup(hass) {
  const { backups } = await hass.callWS({ type: "backup/info" });
  const b = nieuwste(backups);
  if (!b) throw new Melding("Er is nog geen backup. Maak er eerst een met Backup maken.");
  const plekken = Object.keys(b.agents), plek = LOKAAL.find((p) => plekken.includes(p)) || plekken[0];
  const uit = { id: b.backup_id, plek, sleutel: null, tijd: Date.parse(b.date), bytes: b.agents[plek].size };
  if (!b.agents[plek].protected) return uit;
  const dicht = new Melding("Deze backup kan niet worden geopend. Maak eerst een nieuwe met Backup maken.");
  uit.sleutel = (await hass.callWS({ type: "backup/config/info" })).config.create_backup.password;
  if (!uit.sleutel) throw dicht;
  try {
    await hass.callWS({ type: "backup/can_decrypt_on_download", backup_id: uit.id, agent_id: plek, password: uit.sleutel });
  } catch (e) {
    throw ["password_incorrect", "decrypt_not_supported"].includes(e?.code) ? dicht : e;
  }
  return uit;
}

/** Start de download. De link is ondertekend en kort geldig; daarna laadt hij gewoon door. */
export async function haalBackup(hass, b) {
  const q = new URLSearchParams({ agent_id: b.plek });
  if (b.sleutel) q.set("password", b.sleutel);
  const { path } = await hass.callWS({ type: "auth/sign_path", path: `/api/backup/download/${b.id}?${q}`, expires: 300 });
  const a = document.createElement("a");   // zo doet Home Assistant het ook; de apps voor telefoon en tablet kennen deze vorm
  a.target = "_blank"; a.href = hass.hassUrl ? hass.hassUrl(path) : path; a.download = ""; a.style.display = "none";
  document.body.append(a); a.click(); a.remove();
}
