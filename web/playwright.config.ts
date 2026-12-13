import { randomBytes, randomUUID } from "node:crypto";
import { fileURLToPath } from "node:url";
import { defineConfig } from "@playwright/test";

process.env.INKSTAGE_SMOKE_EMAIL ??= `${randomUUID()}@example.test`;
process.env.INKSTAGE_SMOKE_PASSWORD ??= randomBytes(24).toString("hex");
process.env.INKSTAGE_SETUP_SMOKE_TOKEN ??= randomBytes(32).toString("hex");

const smokeServer = {
  command: "uv run --locked python -m tests.web_smoke_server",
  cwd: fileURLToPath(new URL("../server/", import.meta.url)),
  reuseExistingServer: false,
  timeout: 120_000,
};

export default defineConfig({
  testDir: "./tests",
  testMatch: "**/*.smoke.ts",
  outputDir: "../data/web-smoke-results",
  workers: 1,
  use: { browserName: "chromium", locale: "en-US" },
  webServer: [
    {
      ...smokeServer,
      wait: {
        stdout:
          /Inkstage smoke ready at (?<INKSTAGE_SMOKE_ORIGIN>http:\/\/127\.0\.0\.1:\d+)/u,
      },
    },
    {
      ...smokeServer,
      command: smokeServer.command + " --setup",
      wait: {
        stdout:
          /Inkstage setup smoke ready at (?<INKSTAGE_SETUP_SMOKE_ORIGIN>http:\/\/127\.0\.0\.1:\d+)/u,
      },
    },
  ],
});
