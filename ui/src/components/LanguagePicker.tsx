import { useId } from "react";
import { LOCALES, isLocale, useI18n } from "../lib/i18n";

/** The UI language: a select labelled in the current language; each option names itself in its own language. */
export function LanguagePicker({ className = "", showLabel = false }: { className?: string; showLabel?: boolean }) {
  const { t, locale, setLocale } = useI18n();
  const id = useId();
  return (
    <div className={`lang-picker ${className}`.trim()}>
      <label htmlFor={id} className={showLabel ? "field-label" : "visually-hidden"}>
        {t("lang.label")}
      </label>
      <select
        id={id}
        value={locale}
        onChange={(event) => {
          if (isLocale(event.target.value)) setLocale(event.target.value);
        }}
      >
        {LOCALES.map((item) => (
          <option key={item.code} value={item.code} lang={item.code}>
            {item.label}
          </option>
        ))}
      </select>
    </div>
  );
}
