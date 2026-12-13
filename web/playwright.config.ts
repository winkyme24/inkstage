import { randomBytes, randomUUID } from "node:crypto";
import { fileURLToPath } from "node:url";
import { defineConfig } from "@playwright/test";

const origin = "http://127.0.0.1:8766";
process.env.INKSTAGE_SMOKE_EMAIL ??= `${randomUUID()}@example.test`;
process.env.INKSTAGE_SMOKE_PASSWORD ??= randomBytes(24).toString("hex");

export default defineConfig({
  testDir: "./tests",
  testMatch: "**/*.smoke.ts",
  outputDir: "../data/web-smoke-results",
  workers: 1,
  use: { baseURL: origin, browserName: "chromium", locale: "en-US" },
  webServer: {
    command: "uv run --locked python -m tests.web_smoke_server",
    cwd: fileURLToPath(new URL("../server/", import.meta.url)),
    env: { INKSTAGE_SMOKE_ORIGIN: origin },
    url: `${origin}/api/health`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
