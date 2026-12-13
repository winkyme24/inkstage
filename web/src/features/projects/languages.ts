import type { TFunction } from "i18next";

export function writingLanguages(t: TFunction, locale: string) {
  const english = { code: "en", label: t("projects:languages.en") };
  const chinese = { code: "zh-CN", label: t("projects:languages.zh-CN") };
  const common = [
    { code: "ja", label: t("projects:languages.ja") },
    { code: "ko", label: t("projects:languages.ko") },
    { code: "es", label: t("projects:languages.es") },
    { code: "fr", label: t("projects:languages.fr") },
  ];
  return locale.startsWith("zh")
    ? [chinese, english, ...common]
    : [english, chinese, ...common];
}

export function writingLanguageName(
  t: TFunction,
  locale: string,
  code: string,
) {
  const name = writingLanguages(t, locale).find(
    (language) => language.code === code,
  );
  if (name) return name.label;
  try {
    return new Intl.DisplayNames(locale, { type: "language" }).of(code) ?? code;
  } catch (error) {
    if (!(error instanceof RangeError)) throw error;
    return code;
  }
}
