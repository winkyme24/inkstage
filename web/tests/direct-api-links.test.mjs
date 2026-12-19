import { globSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import ts from "typescript";
import { expect, test } from "vitest";

const src = new URL("../src/", import.meta.url);
const urlProperties = new Set([
  "href",
  "action",
  "formAction",
  "src",
  "srcSet",
]);
const dynamicTargets = new Map([
  ["shell/App.tsx", new Set(["address.href"])],
  ["features/book/book-data.ts", new Set(["url"])],
  ["features/manuscript-import/ImportReport.tsx", new Set(["url"])],
]);

test("native browser requests to the API use the ticketed download helper", () => {
  const unexpected = [];
  const files = globSync("**/*.{tsx,ts,html}", { cwd: fileURLToPath(src) });
  for (const name of files) {
    const path = name.replaceAll("\\", "/");
    const source = readFileSync(new URL(path, src), "utf8");
    if (path.endsWith(".html")) {
      if (
        /\b(?:href|src|action|formaction)\s*=\s*["'][^"']*\/api(?:[/?#]|["'])/iu.test(
          source,
        )
      )
        unexpected.push(path);
      continue;
    }
    const file = ts.createSourceFile(
      path,
      source,
      ts.ScriptTarget.Latest,
      true,
    );

    function check(expression) {
      if (!expression) return;
      if (ts.isJsxExpression(expression)) expression = expression.expression;
      if (!expression) return;
      const value = expression.getText(file);
      if (
        (ts.isStringLiteralLike(expression) &&
          !/\/api(?:[/?#]|$)/u.test(expression.text)) ||
        (ts.isTemplateExpression(expression) &&
          expression.head.text.startsWith("#")) ||
        dynamicTargets.get(path)?.has(value)
      )
        return;
      if (
        path === "features/transfer/api.ts" &&
        value === 'path + "?" + query' &&
        source.includes('query.set("ticket", ticket)') &&
        source.includes(
          'api.POST("/api/projects/{project_id}/export/ticket"',
        ) &&
        source.includes(
          '"/api/projects/{project_id}/reviews/{run_id}/export/ticket"',
        )
      )
        return;
      unexpected.push(`${path}: ${value}`);
    }

    function visit(node) {
      if (
        ts.isJsxAttribute(node) &&
        urlProperties.has(node.name.getText(file))
      ) {
        const tag = node.parent.parent.tagName.getText(file);
        if (tag === tag.toLowerCase()) check(node.initializer);
      }
      if (
        ts.isBinaryExpression(node) &&
        node.operatorToken.kind === ts.SyntaxKind.EqualsToken &&
        ts.isPropertyAccessExpression(node.left) &&
        urlProperties.has(node.left.name.text)
      )
        check(node.right);
      if (
        ts.isCallExpression(node) &&
        ts.isPropertyAccessExpression(node.expression)
      ) {
        const { expression, name } = node.expression;
        if (expression.getText(file) === "window" && name.text === "open")
          check(node.arguments[0]);
        if (
          name.text === "setAttribute" &&
          node.arguments[0] &&
          ts.isStringLiteral(node.arguments[0]) &&
          urlProperties.has(node.arguments[0].text)
        )
          check(node.arguments[1]);
      }
      ts.forEachChild(node, visit);
    }
    visit(file);
  }
  expect(unexpected).toEqual([]);
});
