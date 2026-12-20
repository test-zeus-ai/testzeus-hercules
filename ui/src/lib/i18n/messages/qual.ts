// Quality strings: English base (qualEn, keys prefixed "qual.") and Simplified Chinese (qualZh).
// A Chinese key that is not in qualEn is a type error; a key left out falls back to English.

export const qualEn = {} as const;

export const qualZh: Partial<Record<keyof typeof qualEn, string>> = {};
