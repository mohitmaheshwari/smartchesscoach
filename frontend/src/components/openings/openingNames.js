/* A provider stores "Racing Kings - None", "Undefined" or nothing at all for a
   game with no real opening name. None of those is an opening to show. */
const UNNAMED = /\b(none|undefined|unknown|null)\b/i;

export const isNamedOpening = (name) => Boolean(String(name || "").trim()) && !UNNAMED.test(name);
export const readsCleanly = (text) => !/-\s*None\b|\bUndefined\b/i.test(String(text || ""));
