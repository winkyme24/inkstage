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
  [
    "src/extensions/sample/route.ts",
    'import "../../features/keys/public";',
    "extensionFeature",
  ],
  [
    "src/extensions/sample/route.ts",
    'import.meta.glob("../../features/**/*.tsx");',
    "extensionFeature",
  ],
  ["src/shell/panel.ts", 'import "../extensions/sample/panel";', "extension"],
  [
    "src/features/keys/panel.ts",
    'import("/src/extensions/sample/panel");',
    "extension",
  ],
  [
    "src/register-features.ts",
    'import.meta.glob("./extensions/**/*");',
    "extension",
  ],
])("enforces extension imports from %s with %s", (file, code, expected) => {
  expect(
    linter.verify(code, config, file).map((message) => message.messageId),
  ).toEqual([expected]);
});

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

it.each([
  'import { CredentialForm } from "../keys/public";',
  'import type { FormProps } from "../keys/public.ts";',
  'import { keys } from "../keys/keys"; client.invalidateQueries({ queryKey: keys.list(id) });',
  'import * as keys from "/src/features/keys/keys.ts"; client.invalidateQueries({ queryKey: keys.root });',
])("allows an intentional feature import: %s", (code) => {
  expect(linter.verify(code, config, "src/features/setup/step.ts")).toEqual([]);
});

it.each([
  [
    'import { keys } from "../keys/keys"; useQuery({ queryKey: keys.root });',
    "invalidate",
  ],
  ['import { keys } from "../keys/keys"; export { keys };', "invalidate"],
  ['import "../keys/keys";', "boundary"],
  ['import "../keys/nested/public";', "boundary"],
  ['import "../keys/public?raw";', "boundary"],
  ['import.meta.glob("../keys/public.ts");', "boundary"],
])("refuses an unintended feature import: %s", (code, reason) => {
  expect(
    linter
      .verify(code, config, "src/features/setup/step.ts")
      .map((result) => result.messageId),
  ).toEqual([reason]);
});

it("requires explicit exports from public.ts", () => {
  const filename = "src/features/keys/public.ts";
  expect(
    linter.verify(
      'export { CredentialForm } from "./CredentialForm";',
      config,
      filename,
    ),
  ).toEqual([]);
  expect(
    linter
      .verify('export * from "./CredentialForm";', config, filename)
      .map((result) => result.messageId),
  ).toEqual(["publicStar"]);
});

it.each(["api", "shared"])("keeps %s independent of features", (folder) => {
  const filename = `src/${folder}/module.ts`;
  const messages = linter.verify(
    'import "../features/outline/tree"; import "../features/outline/public"; import.meta.glob("../features/**/*.ts");',
    config,
    filename,
  );
  expect(messages.map((message) => message.messageId)).toEqual([
    "inward",
    "inward",
    "inward",
  ]);
});
