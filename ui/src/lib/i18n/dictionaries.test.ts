import { describe, expect, it } from "vitest";
import { en } from "./en";
import { DICTIONARIES, LOCALES } from "./translate";

const placeholders = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((match) => match[1]).sort();

describe.each(LOCALES.filter((item) => item.code !== "en"))("the $label dictionary", ({ code }) => {
  const dictionary = DICTIONARIES[code] as Record<string, string>;

  it("has no key that English does not have (no orphan keys)", () => {
    expect(Object.keys(dictionary).filter((key) => !(key in en))).toEqual([]);
  });

  it("uses the same placeholders as English", () => {
    const enText = en as Record<string, string>;
    const mismatched = Object.entries(dictionary).filter(([key, text]) => {
      const base = key.replace(/\.(zero|one|two|few|many|other)$/, ".other");
      return JSON.stringify(placeholders(text)) !== JSON.stringify(placeholders(enText[base] ?? enText[key]));
    });
    expect(mismatched).toEqual([]);
  });

  it("translates every key except plural forms the language does not use", () => {
    const rules = new Intl.PluralRules(code);
    const used = new Set(rules.resolvedOptions().pluralCategories);
    const missing = Object.keys(en).filter((key) => {
      const form = key.match(/\.(zero|one|two|few|many|other)$/)?.[1];
      if (form && !used.has(form as Intl.LDMLPluralRule)) return false;
      return !(key in dictionary);
    });
    expect(missing).toEqual([]);
  });
});
