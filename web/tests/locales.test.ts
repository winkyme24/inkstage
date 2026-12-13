import ts from "typescript";
import { describe, expect, it } from "vitest";
import openapi from "../src/api/openapi.json";
import { initializeI18n, resources } from "../src/locales/i18n";

function messageKeys(messages: unknown, prefix: string): string[] {
  if (typeof messages === "string" && messages.trim()) return [prefix];
  if (!messages || typeof messages !== "object" || Array.isArray(messages)) {
    throw new Error(`Expected a translation or nested messages at ${prefix}`);
  }
  return Object.entries(messages).flatMap(([key, value]) =>
    messageKeys(value, `${prefix}${prefix.endsWith(":") ? "" : "."}${key}`),
  );
}

function apiCodeKeys(value: unknown): string[] {
  if (Array.isArray(value)) return value.flatMap(apiCodeKeys);
  if (!value || typeof value !== "object") return [];

  const schema = value as Record<string, unknown>;
  const literals = Array.isArray(schema.enum) ? schema.enum : [schema.const];
  const keys = literals
    .filter((literal): literal is string => typeof literal === "string")
    .map((code) => `common:codes.${code}`);
  return keys.concat(Object.values(schema).flatMap(apiCodeKeys));
}

function sourceKeys(): string[] {
  const source = import.meta.glob<string>("../src/**/*.{ts,tsx}", {
    eager: true,
    query: "?raw",
    import: "default",
  });
  const keys: string[] = [];

  for (const [filename, contents] of Object.entries(source)) {
    const file = ts.createSourceFile(
      filename,
      contents,
      ts.ScriptTarget.Latest,
    );
    function visit(node: ts.Node) {
      if (ts.isCallExpression(node)) {
        const callee = node.expression;
        const name = ts.isPropertyAccessExpression(callee)
          ? callee.name
          : callee;
        if (ts.isIdentifier(name) && name.text === "t") {
          const key = node.arguments[0];
          if (key && ts.isStringLiteralLike(key) && key.text.includes(":")) {
            keys.push(key.text);
          }
        }
      }
      ts.forEachChild(node, visit);
    }
    visit(file);
  }
  return keys;
}

function sortedKeys(keys: string[]) {
  return [...new Set(keys)].sort();
}

describe("locale coverage", () => {
  it("includes every namespace in both locales", () => {
    expect(Object.keys(resources["zh-CN"]).sort()).toEqual(
      Object.keys(resources.en).sort(),
    );
    expect(Object.keys(resources.en)).toContain("common");
  });

  const expected = sortedKeys([...sourceKeys(), ...apiCodeKeys(openapi)]);

  it.each(Object.entries(resources))(
    "%s has exactly the keys used in the source and API",
    (_locale, namespaces) => {
      const actual = Object.entries(namespaces).flatMap(
        ([namespace, messages]) => messageKeys(messages, `${namespace}:`),
      );
      expect(sortedKeys(actual)).toEqual(expected);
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
});
