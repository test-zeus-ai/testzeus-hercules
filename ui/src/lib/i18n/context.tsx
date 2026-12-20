import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { EN, initialLocale, storeLocale, translator, type Locale, type Translator } from "./translate";

export interface I18n extends Translator {
  setLocale: (locale: Locale) => void;
}

// Outside a provider (a component rendered on its own, as in most tests) the UI is English and the picker does nothing.
const I18nContext = createContext<I18n>({ ...EN, setLocale: () => undefined });

/** Holds the chosen language: remembered per browser, first taken from the browser's language; sets <html lang>. */
export function I18nProvider({ children, initial }: { children: ReactNode; initial?: Locale }) {
  const [locale, setLocaleState] = useState<Locale>(() => initial ?? initialLocale());
  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);
  const setLocale = useCallback((next: Locale) => {
    storeLocale(next);
    setLocaleState(next);
  }, []);
  const value = useMemo<I18n>(() => ({ ...translator(locale), setLocale }), [locale, setLocale]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

/** The current language's t() and tn(), its code (for Intl), and setLocale. */
export function useI18n(): I18n {
  return useContext(I18nContext);
}
