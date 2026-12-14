import { describe, expect, it } from "vitest";
import { providerCauseKeys, validationKeys } from "../src/api/errors";
import openapi from "../src/api/openapi.json";
import { initializeI18n, loadResources } from "../src/locales/i18n";
import { registerExtensionRoutes } from "../src/register-features";
import { navigationEntries } from "../src/shell/navigation";
import { shellRoutes } from "../src/shell/routes";
import { registeredSignIn } from "../src/shell/sign-in";
import {
  apiCodeKeys,
  localeKeys,
  sortedKeys,
  sourceKeys,
} from "./locale-coverage";

const apiKeys = apiCodeKeys(openapi);
const sources = import.meta.glob<string>("../src/**/*.{ts,tsx}", {
  eager: true,
  query: "?raw",
  import: "default",
});
const coreEntries = navigationEntries();
const coreRoutes = shellRoutes();
const includeExtensions = import.meta.env.MODE === "extensions";
if (includeExtensions) await registerExtensionRoutes();
const resources = await loadResources();
const signOut = registeredSignIn()?.signOut;
const source = Object.fromEntries(
  Object.entries(sources).filter(
    ([file]) => includeExtensions || !file.startsWith("../src/extensions/"),
  ),
);
const expected = sortedKeys([
  ...sourceKeys(source, apiKeys),
  ...apiKeys,
  ...validationKeys,
  ...providerCauseKeys,
  ...navigationEntries().map((entry) => entry.labelKey),
  ...(signOut ? [signOut.labelKey] : []),
  "upgrade:notice",
  "upgrade:reload",
  "upgrade:reloadBlocked",
]);

describe("locale coverage", () => {
  it("leaves registered core navigation ungated", () => {
    expect(coreEntries.length).toBeGreaterThan(0);
    expect(coreEntries.every((entry) => !("feature" in entry))).toBe(true);
    expect(coreRoutes.every((route) => !("feature" in route))).toBe(true);
  });

  it("includes every namespace in both locales", () => {
    expect(Object.keys(resources["zh-CN"]).sort()).toEqual(
      Object.keys(resources.en).sort(),
    );
    expect(Object.keys(resources.en)).toContain("common");
  });

  it.each(Object.entries(resources))(
    "%s has exactly the keys used in the source and API",
    (locale, namespaces) => {
      expect(localeKeys(namespaces, locale, expected)).toEqual(expected);
    },
  );

  it.each([
    ["zh", "zh-CN"],
    ["zh-Hant-TW", "zh-CN"],
    ["ZH-sg", "zh-CN"],
    ["en-US", "en"],
    ["fr-FR", "en"],
  ])(
    "uses %s browser preferences to select %s",
    async (browser, expectedLanguage) => {
      const i18n = await initializeI18n(browser);
      expect(i18n.language).toBe(expectedLanguage);
      expect(i18n.t("common:title")).not.toBe("title");
    },
  );

  it("uses separate Chinese labels for similarly named API states", async () => {
    const i18n = await initializeI18n("zh-CN");
    expect(i18n.t("common:codes.State.fixed")).toBe("已定");
    expect(i18n.t("common:codes.State.open")).toBe("空缺");
    expect(i18n.t("common:codes.ItemState.fixed")).toBe("已处理");
    expect(i18n.t("common:codes.ItemState.open")).toBe("待决定");
    expect(i18n.t("common:codes.ItemState.picked")).toBe("已选");
  });

  it.each([
    ["en", "Fast text tier", "Strong text tier"],
    ["zh-CN", "文本快档", "文本强档"],
  ])(
    "resolves dotted text-tier codes in %s",
    async (language, fast, strong) => {
      const i18n = await initializeI18n(language);
      expect(i18n.t("common:codes.TextTier.text.fast")).toBe(fast);
      expect(i18n.t("common:codes.TextTier.text.strong")).toBe(strong);
    },
  );
});

describe("locale coverage rules", () => {
  const appFile = "app.ts";
  const itemKey = "common:items";

  it("rejects an inline query enum instead of deriving its labels from the operation", () => {
    expect(() =>
      apiCodeKeys({
        paths: {
          "/sample": {
            get: {
              operationId: "list_sample",
              parameters: [{ name: "status", schema: { enum: ["open"] } }],
            },
          },
        },
      }),
    ).toThrow(/Expected a named OpenAPI enum/);
  });

  it.each([
    't("nope")',
    't(":nope")',
    't("common:")',
    "i18n.t(key)",
    't("common:prefix." + code)',
    "t(`common:nope.${code}`)",
    "t(`common:codes.Unknown.${code}`)",
  ])("rejects an unsupported key expression in %s", (code) => {
    expect(() => sourceKeys({ [appFile]: code }, apiKeys)).toThrow(
      /app\.ts:1: t\(\) needs/,
    );
  });

  it("allows a computed key only in a covered API code group", () => {
    const code = "t(`common:codes.State.${state}`)";
    expect(sourceKeys({ [appFile]: code }, apiKeys)).toEqual([
      "common:codes.State.fixed",
      "common:codes.State.open",
      "common:codes.State.rough",
    ]);
  });

  it("reports literal missing and unused keys through the locale comparison", () => {
    const used = sourceKeys({
      [appFile]: 't("common:items"); t("common:missing");',
    });
    const labels = { common: { items: "Items", unused: "Unused" } };
    const actual = localeKeys(labels, "en", used);
    expect(used.filter((key) => !actual.includes(key))).toEqual([
      "common:missing",
    ]);
    expect(actual.filter((key) => !used.includes(key))).toEqual([
      "common:unused",
    ]);
  });

  it("compares plurals by their base key using each language's forms", () => {
    const used = sourceKeys({ [appFile]: 't("common:items", { count });' });
    expect(
      localeKeys(
        { common: { items_one: "One item", items_other: "Items" } },
        "en",
        used,
      ),
    ).toEqual([itemKey]);
    expect(
      localeKeys({ common: { items_other: "物品" } }, "zh-CN", used),
    ).toEqual([itemKey]);
  });

  it("rejects an incomplete English plural", () => {
    expect(() =>
      localeKeys({ common: { items_other: "Items" } }, "en", [itemKey]),
    ).toThrow("en: wrong plural forms for common:items");
  });
});
