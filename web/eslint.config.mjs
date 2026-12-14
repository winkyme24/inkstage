import tseslint from "typescript-eslint";
import featureImports from "./scripts/feature-imports.mjs";

export default [
  { ignores: ["dist/**", "src/api/schema.d.ts"] },
  ...tseslint.configs.recommended,
  {
    files: ["src/**/*.{js,jsx,mjs,ts,tsx,mts}"],
    plugins: { inkstage: { rules: { "feature-imports": featureImports } } },
    rules: { "inkstage/feature-imports": "error" },
  },
];
