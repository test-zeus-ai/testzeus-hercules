// Setup strings: English base (setupEn, keys prefixed "setup.") and Simplified Chinese (setupZh).
// A Chinese key that is not in setupEn is a type error; a key left out falls back to English.

export const setupEn = {} as const;

export const setupZh: Partial<Record<keyof typeof setupEn, string>> = {};
