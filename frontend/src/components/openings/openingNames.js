/* A provider stores "Racing Kings - None", "Undefined" or nothing at all for a
   game with no real opening name. None of those is an opening to show. */
const UNNAMED = /\b(none|undefined|unknown|null)\b/i;

export const isNamedOpening = (name) => Boolean(String(name || "").trim()) && !UNNAMED.test(name);
/* The same opening can be stored under two keys. One row per name and colour,
   and the key spelled like the name is the fuller lesson. */
const plain = (text) => String(text || "").toLowerCase().replace(/[^a-z0-9]/g, "");
export function oncePerName(openings) {
  const byName = new Map();
  for (const o of openings || []) {
    const id = `${o.color}:${plain(o.name)}`;
    const kept = byName.get(id);
    if (!kept || (plain(kept.key) !== plain(kept.name) && plain(o.key) === plain(o.name))) {
      byName.set(id, o);
    }
  }
  return [...byName.values()];
}

/* A guide is worth listing when it has something to teach. Names that only
   came from players' games carry "Opening played in 22 games." or nothing. */
const COUNT_ONLY = /^opening played in \d+ games?\.?$/i;
export const hasGuide = (o) => {
  const summary = String(o?.summary || "").trim();
  return Boolean(summary) && !COUNT_ONLY.test(summary);
};

export const readsCleanly = (text) => !/-\s*None\b|\bUndefined\b/i.test(String(text || ""));
