import { readdirSync, readFileSync } from "node:fs";
import { relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";
import { expect, it } from "vitest";

const sourceDir = new URL("../src/", import.meta.url);
const components = import.meta.glob<string>("../src/**/*.tsx", {
  eager: true,
  query: "?raw",
  import: "default",
});

it("provides the specified project header action size and border", () => {
  const tokens = readFileSync(new URL("styles/tokens.css", sourceDir), "utf8");
  expect(tokens).toContain("--size-header-action: 34px;");
  expect(tokens).toContain("--color-header-action-border: #b29bae;");
});

it("provides the approved manuscript paragraph metrics", () => {
  const tokens = readFileSync(
    new URL("styles/pattern-tokens.css", sourceDir),
    "utf8",
  );
  expect(tokens).toContain("--pattern-manuscript-paragraph: 19px;");
  expect(tokens).toContain("--pattern-manuscript-paragraph-leading: 1.9;");
  expect(tokens).toContain("--pattern-manuscript-paragraph-stroke: 0.25px;");
});

function literalStyles(css: string) {
  const source = css.replace(/\/\*[\s\S]*?\*\//gu, "");
  const literals = [
    ...source.matchAll(/(?:\d*\.)?\d+px\b|url\(\s*["']?\s*data\s*:/giu),
  ].map(([value]) => value);
  const keywords =
    /^(?:(?:0|none|solid|dashed|dotted|double|auto|inset|inherit|initial|unset|revert|transparent|currentcolor|collapse|separate|normal|underline|overline|line-through|wavy|disc|circle|square|inside|outside)\s*)*$/iu;
  return [
    ...literals,
    ...[...source.matchAll(/([\w-]+)\s*:\s*([^;{}]+)[;}]/gu)]
      .filter(([, property, value]) => {
        if (!property || !value) return false;
        const unbound = value.replace(/var\(--[\w-]+\)/gu, "").trim();
        if (
          /#[\da-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color|color-mix)\(/iu.test(
            unbound,
          )
        ) {
          return true;
        }
        if (property === "filter") {
          return [...unbound.matchAll(/drop-shadow\(([^)]*)\)/giu)].some(
            ([, args]) =>
              !keywords.test(
                (args ?? "")
                  .replace(/-?(?:\d*\.)?\d+(?:rem|em|%)?\b/gu, "")
                  .trim(),
              ),
          );
        }
        if (property === "background-attachment") {
          return !/^(?:(?:fixed|local|scroll)(?:\s*,\s*(?:fixed|local|scroll))*)?$/iu.test(
            unbound,
          );
        }
        if (
          /^(?:font|.*color|fill|stroke|background|border|outline|box-shadow|text-shadow|text-decoration|column-rule)(?:-|$)/u.test(
            property,
          )
        ) {
          return !keywords.test(unbound);
        }
        return property.startsWith("--");
      })
      .map(([declaration]) => declaration),
  ];
}

function literalAttributes(source: string, file: string) {
  const tree = ts.createSourceFile(
    file,
    source,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  const literals: string[] = [];
  const paint = new Set([
    "fill",
    "stroke",
    "color",
    "stopColor",
    "floodColor",
    "lightingColor",
  ]);
  function visit(node: ts.Node) {
    if (ts.isJsxAttribute(node) && ts.isIdentifier(node.name)) {
      const name = node.name.text;
      const value = node.initializer;
      const expression =
        value && ts.isJsxExpression(value) ? value.expression : value;
      if (
        name === "style" ||
        (expression &&
          ts.isStringLiteralLike(expression) &&
          ((/^(?:src|href)$/u.test(name) &&
            /^data:/iu.test(expression.text.trim())) ||
            (paint.has(name) &&
              !/^(?:none|currentcolor|transparent|inherit|var\(--[\w-]+\))$/iu.test(
                expression.text.trim(),
              ))))
      ) {
        literals.push(node.getText(tree));
      }
    }
    if (
      (ts.isJsxElement(node) &&
        /^(style|font)$/u.test(node.openingElement.tagName.getText(tree))) ||
      (ts.isJsxSelfClosingElement(node) &&
        /^(style|font)$/u.test(node.tagName.getText(tree)))
    ) {
      literals.push(node.getText(tree));
    }
    ts.forEachChild(node, visit);
  }
  visit(tree);
  return literals;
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
    expect(literalAttributes(source, file), file).toEqual([]);
  }
});

it("checks decoration, filter, media and SVG literals while allowing CSS keywords", () => {
  expect(
    literalStyles(`
    @media (min-width: 600px) {
      .a {
        text-decoration: underline red;
        column-rule: solid red;
        filter: drop-shadow(0 0 red);
        mask: url("data:image/svg+xml;base64,example");
        list-style: url("data:image/gif;base64,example");
      }
    }
  `).length,
  ).toBeGreaterThanOrEqual(6);
  expect(
    literalStyles(
      ".a { border-radius: 0; background: transparent; background-attachment: local; font-style: normal; border-collapse: collapse; filter: drop-shadow(0 0 var(--color-text)); }",
    ),
  ).toEqual([]);
  expect(
    literalAttributes('<path fill="red" stroke={"black"} />', "icon.tsx"),
  ).toHaveLength(2);
  expect(
    literalAttributes('<path fill="none" stroke="currentColor" />', "icon.tsx"),
  ).toEqual([]);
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
