// Run detail strings: English base (runEn, keys prefixed "run.") and Simplified Chinese (runZh).
// A Chinese key that is not in runEn is a type error; a key left out falls back to English.

export const runEn = {} as const;

export const runZh: Partial<Record<keyof typeof runEn, string>> = {};
