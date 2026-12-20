// Cases strings: English base (casesEn, keys prefixed "cases.") and Simplified Chinese (casesZh).
// A Chinese key that is not in casesEn is a type error; a key left out falls back to English.

export const casesEn = {} as const;

export const casesZh: Partial<Record<keyof typeof casesEn, string>> = {};
