// A small translation layer: typed keys, `{name}` placeholders, plural forms through Intl.PluralRules,
// and a fallback to English for a key a locale does not have.

import { en, type MessageKey, type Messages } from "./en";
import { zhCN } from "./zh-CN";

export const LOCALES = [
  { code: "en", label: "English", short: "EN" },
  { code: "zh-CN", label: "简体中文", short: "中" },
] as const;

export type Locale = (typeof LOCALES)[number]["code"];
export const DEFAULT_LOCALE: Locale = "en";

export const DICTIONARIES: Record<Locale, Partial<Messages>> = { en, "zh-CN": zhCN };

/** Keys with plural forms, named without their ".one" / ".other" suffix. */
export type PluralBase = { [K in MessageKey]: K extends `${infer Base}.other` ? Base : never }[MessageKey];

export type Vars = Readonly<Record<string, string | number>>;

export interface Translator {
  readonly locale: Locale;
  /** The locale to hand Intl for dates and numbers: undefined (the browser's own regional format) for English, so an
   * English UI in an en-GB or de-DE browser keeps that browser's date and time format; the locale itself otherwise. */
  readonly intl: string | undefined;
  /** The text of a key, with `{name}` placeholders filled from vars. */
  t(key: MessageKey, vars?: Vars): string;
  /** The plural form of a key for count (available as `{count}`). */
  tn(base: PluralBase, count: number, vars?: Vars): string;
}

export function isLocale(value: unknown): value is Locale {
  return LOCALES.some((item) => item.code === value);
}

function lookup(locale: Locale, key: string): string | undefined {
  return (DICTIONARIES[locale] as Record<string, string | undefined>)[key];
}

/** Fills `{name}` placeholders; numbers are written the locale's way. An unknown placeholder stays as it is. */
export function interpolate(text: string, vars: Vars | undefined, locale: Locale = DEFAULT_LOCALE): string {
  if (!vars) return text;
  return text.replace(/\{(\w+)\}/g, (whole, name: string) => {
    const value = vars[name];
    if (value === undefined) return whole;
    return typeof value === "number" ? new Intl.NumberFormat(locale, { useGrouping: false, maximumFractionDigits: 20 }).format(value) : value;
  });
}

const rulesCache = new Map<Locale, Intl.PluralRules>();

function pluralRules(locale: Locale): Intl.PluralRules {
  let rules = rulesCache.get(locale);
  if (!rules) {
    rules = new Intl.PluralRules(locale);
    rulesCache.set(locale, rules);
  }
  return rules;
}

/** The locale Intl should format with for a UI locale (see Translator.intl). */
export function intlLocale(locale: Locale): string | undefined {
  return locale === DEFAULT_LOCALE ? undefined : locale;
}

export function createTranslator(locale: Locale): Translator {
  const t = (key: MessageKey, vars?: Vars) => interpolate(lookup(locale, key) ?? en[key] ?? key, vars, locale);
  const tn = (base: PluralBase, count: number, vars?: Vars) => {
    const all = { count, ...vars };
    const form = pluralRules(locale).select(count);
    const own = lookup(locale, `${base}.${form}`) ?? lookup(locale, `${base}.other`);
    if (own !== undefined) return interpolate(own, all, locale);
    // Not translated: English's own form for the count.
    const enForm = pluralRules(DEFAULT_LOCALE).select(count);
    const fallback = lookup(DEFAULT_LOCALE, `${base}.${enForm}`) ?? lookup(DEFAULT_LOCALE, `${base}.other`) ?? base;
    return interpolate(fallback, all, locale);
  };
  return { locale, intl: intlLocale(locale), t, tn };
}

const translators = new Map<Locale, Translator>();

/** One translator per locale, shared. */
export function translator(locale: Locale): Translator {
  let found = translators.get(locale);
  if (!found) {
    found = createTranslator(locale);
    translators.set(locale, found);
  }
  return found;
}

/** The English translator: the default for helpers called outside a component. */
export const EN: Translator = translator(DEFAULT_LOCALE);

export const LOCALE_KEY = "hercules.locale";

/** The browser's language as a supported locale: any Chinese is Simplified Chinese for now, anything else English. */
export function detectLocale(language: string | null | undefined): Locale {
  return language?.toLowerCase().startsWith("zh") ? "zh-CN" : DEFAULT_LOCALE;
}

/** The remembered choice, else the browser's language. */
export function initialLocale(): Locale {
  try {
    const stored = window.localStorage.getItem(LOCALE_KEY);
    if (isLocale(stored)) return stored;
  } catch {
    /* storage unavailable: fall through to the browser's language */
  }
  return detectLocale(typeof navigator === "undefined" ? undefined : navigator.language);
}

export function storeLocale(locale: Locale): void {
  try {
    window.localStorage.setItem(LOCALE_KEY, locale);
  } catch {
    /* storage unavailable: the choice lasts for this page only */
  }
}
