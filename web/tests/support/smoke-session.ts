import { expect } from "@playwright/test";
import type { APIRequestContext, Page } from "@playwright/test";

const storageKey = "inkstage:session-key";
const sessionHeader = "X-Inkstage-Session-Key";
const instrumented = new WeakMap<
  APIRequestContext,
  { key: string; origin: string }
>();

export async function smokeLaunchUrl(
  request: APIRequestContext,
  origin = process.env.INKSTAGE_SMOKE_ORIGIN!,
) {
  const handoff = await request.post(origin + "/api/local/smoke-handoff", {
    headers: {
      Origin: origin,
      "X-Inkstage-Smoke": process.env.INKSTAGE_SMOKE_HANDOFF_SECRET!,
    },
  });
  await expect(handoff).toBeOK();
  return origin + "/#token=" + (await handoff.json()).token;
}

export async function openSmokeSession(
  page: Page,
  origin = process.env.INKSTAGE_SMOKE_ORIGIN!,
) {
  const url = await smokeLaunchUrl(page.request, origin);
  const ready = page.waitForResponse(
    (result) => result.url() === origin + "/api/current-user" && result.ok(),
  );
  await page.goto(url);
  await ready;
  return trackSmokeSession(page, origin);
}

export async function trackSmokeSession(
  page: Page,
  origin = process.env.INKSTAGE_SMOKE_ORIGIN!,
) {
  const key = await page.evaluate(
    (name) => localStorage.getItem(name),
    storageKey,
  );
  if (!key) throw new Error("No session key was stored.");
  const active = instrumented.get(page.request);
  if (active) {
    active.key = key;
    active.origin = origin;
  } else {
    const session = { key, origin };
    instrumented.set(page.request, session);
    const request = page.request.fetch.bind(
      page.request,
    ) as APIRequestContext["fetch"];
    page.request.fetch = <T>(
      target: Parameters<APIRequestContext["fetch"]>[0],
      options?: Parameters<APIRequestContext["fetch"]>[1],
    ) => {
      if (
        typeof target !== "string" ||
        new URL(target, session.origin).origin !== session.origin
      )
        return request<T>(target, options);
      return request<T>(target, {
        ...options,
        headers: {
          [sessionHeader]: session.key,
          Origin: session.origin,
          ...options?.headers,
        },
      });
    };
  }
  return page.request.get(origin + "/api/current-user");
}
