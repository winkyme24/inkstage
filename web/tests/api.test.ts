import { afterAll, afterEach, beforeAll, expect, it, vi } from "vitest";
import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import { createApi } from "../src/api/client";
import { initializeI18n } from "../src/locales/i18n";

const origin = "http://inkstage.example.test";
const me = origin + "/api/auth/me";
const server = setupServer();

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

async function client() {
  const handled = vi.fn();
  return {
    api: createApi(await initializeI18n("en"), handled, origin),
    handled,
  };
}

it("preserves the error envelope and calls the handler once", async () => {
  server.use(
    http.get(me, () =>
      HttpResponse.json(
        {
          error: {
            code: "not_found",
            message: "Missing.",
            params: { count: 1 },
          },
        },
        { status: 404 },
      ),
    ),
  );
  const { api, handled } = await client();
  await expect(api.GET("/api/auth/me")).rejects.toMatchObject({
    status: 404,
    code: "not_found",
    message: "Missing.",
    params: { count: 1 },
  });
  expect(handled).toHaveBeenCalledOnce();
});

it.each([
  [503, () => HttpResponse.html("<p>Proxy error</p>", { status: 503 })],
  [200, () => HttpResponse.html("<p>Proxy page</p>")],
  [
    422,
    () =>
      HttpResponse.json({ error: { code: "wrong_shape" } }, { status: 422 }),
  ],
] as const)(
  "normalizes a non-envelope response with status %s",
  async (status, response) => {
    server.use(http.get(me, response));
    const { api, handled } = await client();
    await expect(api.GET("/api/auth/me")).rejects.toMatchObject({
      status,
      code: "unexpected",
    });
    expect(handled).toHaveBeenCalledOnce();
  },
);

it("normalizes network failures and ignores aborted requests", async () => {
  server.use(http.get(me, () => HttpResponse.error()));
  const { api, handled } = await client();
  await expect(api.GET("/api/auth/me")).rejects.toMatchObject({
    status: 0,
    code: "network",
  });
  await expect(
    api.GET("/api/auth/me", { signal: AbortSignal.abort() }),
  ).rejects.toMatchObject({ name: "AbortError" });
  expect(handled).toHaveBeenCalledOnce();
});
