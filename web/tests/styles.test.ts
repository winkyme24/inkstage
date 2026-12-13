import { readdirSync, readFileSync } from "node:fs";
import { relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, it } from "vitest";

const sourceDir = new URL("../src/", import.meta.url);
const components = import.meta.glob<string>("../src/**/*.tsx", {
  eager: true,
  query: "?raw",
  import: "default",
});

function literalStyles(css: string) {
  return [
    ...css
      .replace(/\/\*[\s\S]*?\*\//gu, "")
      .matchAll(/([\w-]+)\s*:\s*([^;{}]+)[;}]/gu),
  ]
    .filter(([, property, value]) => {
      if (!property || !value) return false;
      const unbound = value.replace(/var\(--[\w-]+\)/gu, "").trim();
      if (
        /\d(?:\.\d+)?px\b|#[\da-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color|color-mix)\(/iu.test(
          unbound,
        )
      ) {
        return true;
      }
      if (/^(?:font|.*color|fill|stroke)(?:-|$)/u.test(property)) {
        return !/^(?:inherit|initial|unset|revert)?$/u.test(unbound);
      }
      if (
        /^(?:background|border|outline|box-shadow|text-shadow)/u.test(property)
      ) {
        return !/^(?:(?:none|solid|dashed|dotted|double|auto|inset|inherit|initial|unset|revert)\s*)*$/u.test(
          unbound,
        );
      }
      return property.startsWith("--");
    })
    .map(([declaration]) => declaration);
}

it("keeps component CSS in modules and requires tokens for colours, fonts and pixel lengths", () => {
  for (const entry of readdirSync(sourceDir, {
    recursive: true,
    withFileTypes: true,
  })) {
    if (!entry.isFile() || !entry.name.endsWith(".css")) continue;
    const file = resolve(entry.parentPath, entry.name);
    if (relative(fileURLToPath(sourceDir), file).split(sep)[0] === "styles")
      continue;
    expect(file).toMatch(/\.module\.css$/u);
    expect(literalStyles(readFileSync(file, "utf8")), file).toEqual([]);
  }
  for (const [file, source] of Object.entries(components)) {
    expect(source, file).not.toMatch(/\bstyle\s*=|<(?:style|font)\b/u);
  }
});

it("rejects colour, font and pixel literals and accepts token values", () => {
  expect(
    literalStyles(
      ".a { color: red; font: small Arial; gap: 8px; border: solid #fff; }",
    ),
  ).toHaveLength(4);
  expect(
    literalStyles(
      ".a { color: var(--color-text); padding: var(--space-1); border: var(--width) solid var(--color); }",
    ),
  ).toEqual([]);
});
