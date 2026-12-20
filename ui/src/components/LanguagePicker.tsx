import { useId } from "react";
import { LOCALES, isLocale, useI18n } from "../lib/i18n";
import { Icon } from "./Icon";

/**
 * The UI language: one select labelled in the current language; each option names itself in its own language.
 * In a narrow sidebar (collapsed, or a narrow window) the same select shrinks to a globe with the language's short
 * name, drawn under the select so a click still opens the native list.
 */
export function LanguagePicker({ className = "", showLabel = false }: { className?: string; showLabel?: boolean }) {
  const { t, locale, setLocale } = useI18n();
  const id = useId();
  const current = LOCALES.find((item) => item.code === locale) ?? LOCALES[0];
  return (
    <div className={`lang-picker ${className}`.trim()}>
      <label htmlFor={id} className={showLabel ? "field-label" : "visually-hidden"}>
        {t("lang.label")}
      </label>
      <span className="lang-compact" aria-hidden="true">
        <Icon name="globe" size={16} />
        <span className="lang-short">{current.short}</span>
      </span>
      <select
        id={id}
        value={locale}
        title={t("lang.label")}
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
