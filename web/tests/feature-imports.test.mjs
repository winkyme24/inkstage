import { Linter } from "eslint";
import { parser } from "typescript-eslint";
import { expect, it } from "vitest";
import featureImports from "../scripts/feature-imports.mjs";

const linter = new Linter();
const config = {
  files: ["**/*.ts"],
  languageOptions: { parser },
  plugins: { inkstage: { rules: { "feature-imports": featureImports } } },
  rules: { "inkstage/feature-imports": "error" },
};

it.each([
  'import "./local";',
  'import type { components } from "../../../api/schema";',
  'import "../../../shell/session";',
  'import "../../../shared/dialog";',
  'export * from "../../assist/results";',
  'import.meta.glob(["./*.ts", "../../assist/**/*.tsx"]);',
])("allows %s within the outline boundary", (code) => {
  expect(
    linter.verify(code, config, "src/features/outline/nested/panel.ts"),
  ).toEqual([]);
});

it.each([
  'import "../ideas/model";',
  'import "../ideas";',
  'import type { Idea } from "../ideas/model";',
  'export { Idea } from "../ideas/model";',
  'export * from "../ideas/model";',
  'type Idea = import("../ideas/model").Idea;',
  'import("../ideas/model");',
  'import "/src/features/ideas/model";',
  'require("../ideas/model");',
  'import.meta.glob("../ideas/*.ts");',
  'import.meta.glob("../**/*.ts");',
  'import.meta.glob("/src/features/{ideas,outline}/*.ts");',
])("rejects %s across feature boundaries", (code) => {
  const messages = linter.verify(code, config, "src/features/cards/editor.ts");
  expect(messages.map((message) => message.messageId)).toEqual(["boundary"]);
});

it("allows assist to import outline", () => {
  expect(
    linter.verify(
      'import "../outline/tree";',
      config,
      "src/features/assist/panel.ts",
    ),
  ).toEqual([]);
});

it.each(["api", "shared"])("keeps %s independent of features", (folder) => {
  const filename = `src/${folder}/module.ts`;
  const messages = linter.verify(
    'import "../features/outline/tree"; import.meta.glob("../features/**/*.ts");',
    config,
    filename,
  );
  expect(messages.map((message) => message.messageId)).toEqual([
    "inward",
    "inward",
  ]);
});
