import { test as base } from "@playwright/test";

export const test = base.extend({
  baseURL: async ({}, use) => {
    const origin = process.env.INKSTAGE_SMOKE_ORIGIN;
    if (!origin) throw new Error("Smoke server did not report its URL.");
    await use(origin);
  },
  extraHTTPHeaders: async ({ baseURL }, use) => {
    if (!baseURL) throw new Error("Smoke server did not report its URL.");
    await use({ Origin: baseURL });
  },
});
