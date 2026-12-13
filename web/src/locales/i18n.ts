import { createInstance } from "i18next";
import { initReactI18next } from "react-i18next";

const files = import.meta.glob<Record<string, unknown>>("./{en,zh-CN}/*.json", {
  eager: true,
  import: "default",
});

function namespaces(locale: string) {
  return Object.fromEntries(
    Object.entries(files)
      .filter(([path]) => path.startsWith(`./${locale}/`))
      .map(([path, messages]) => [
        path.slice(path.lastIndexOf("/") + 1, -5),
        messages,
      ]),
  );
}

export const resources = { en: namespaces("en"), "zh-CN": namespaces("zh-CN") };

export async function initializeI18n(browserLanguage: string) {
  const i18n = createInstance();
  await i18n.use(initReactI18next).init({
    lng: browserLanguage.toLowerCase().startsWith("zh") ? "zh-CN" : "en",
    fallbackLng: "en",
    supportedLngs: Object.keys(resources),
    resources,
    defaultNS: "common",
    interpolation: { escapeValue: false },
    showSupportNotice: false,
  });
  return i18n;
}
