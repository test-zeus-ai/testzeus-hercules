// Explore strings: English base (exploreEn, keys prefixed "explore.") and Simplified Chinese (exploreZh).
// A Chinese key that is not in exploreEn is a type error; a key left out falls back to English.

export const exploreEn = {} as const;

export const exploreZh: Partial<Record<keyof typeof exploreEn, string>> = {};
