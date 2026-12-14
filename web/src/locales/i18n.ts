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

export async function loadResources() {
  const resources = { en: namespaces("en"), "zh-CN": namespaces("zh-CN") };
  if (import.meta.env.MODE !== "extensions") return resources;

  const overlays = import.meta.glob<Record<string, unknown>>(
    "../extensions/*/locales/{en,zh-CN}/*.json",
    { import: "default" },
  );
  for (const [path, load] of Object.entries(overlays)) {
    const [, name, locale, namespace] =
      /^\.\.\/extensions\/([a-z][a-z0-9_]*)\/locales\/(en|zh-CN)\/(x-[\w-]+)\.json$/u.exec(
        path,
      ) ?? [];
    if (
      !name ||
      (locale !== "en" && locale !== "zh-CN") ||
      (namespace !== `x-${name}` && !namespace?.startsWith(`x-${name}-`))
    ) {
      throw new Error(`Invalid extension locale path: ${path}`);
    }
    if (Object.hasOwn(resources[locale], namespace)) {
      throw new Error(`Duplicate extension locale namespace: ${path}`);
    }
    resources[locale][namespace] = await load();
  }
  return resources;
}

export async function initializeI18n(browserLanguage: string) {
  const i18n = createInstance();
  const resources = await loadResources();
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
