import { afterAll, afterEach, beforeAll, expect, it, vi } from "vitest";
import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import { createApi, createExtensionApi } from "../src/api/client";
import { initializeI18n } from "../src/locales/i18n";

const origin = "http://inkstage.example.test";
const me = origin + "/api/current-user";
const server = setupServer();

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => {
  vi.unstubAllGlobals();
  server.resetHandlers();
});
afterAll(() => server.close());

async function client() {
  const handled = vi.fn();
  return {
    api: createApi(await initializeI18n("en"), handled, origin),
    handled,
  };
}

it("shares session cancellation, locale and feature errors with typed extension clients", async () => {
  const path = "/api/x/sample/notes";
  const handled = vi.fn();
  const session = new AbortController();
  const api = createApi(
    await initializeI18n("zh-CN"),
    handled,
    origin,
    () => session.signal,
  );
  const extension = createExtensionApi<{
    [path]: {
      get: {
        responses: { 200: { content: { "application/json": string[] } } };
      };
    };
  }>(api);
  const params = { feature: "sample.read", reason: "unavailable" };
  server.use(
    http.get(origin + path, ({ request }) => {
      expect(request.headers.get("Accept-Language")).toBe("zh-CN");
      expect(request.credentials).toBe("include");
      return HttpResponse.json(
        { error: { code: "feature.locked", message: "Unavailable", params } },
        { status: 403 },
      );
    }),
  );
  await expect(extension.GET(path)).rejects.toMatchObject({
    status: 403,
    code: "feature.locked",
    message: "此功能当前不可用。",
    params,
  });
  session.abort();
  await expect(extension.GET(path)).rejects.toMatchObject({
    name: "AbortError",
  });
  expect(handled).toHaveBeenCalledOnce();
});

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
  await expect(api.GET("/api/current-user")).rejects.toMatchObject({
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
    await expect(api.GET("/api/current-user")).rejects.toMatchObject({
      status,
      code: "unexpected",
    });
    expect(handled).toHaveBeenCalledOnce();
  },
);

it("normalizes network failures and ignores aborted requests", async () => {
  server.use(http.get(me, () => HttpResponse.error()));
  const { api, handled } = await client();
  await expect(api.GET("/api/current-user")).rejects.toMatchObject({
    status: 0,
    code: "network",
  });
  await expect(
    api.GET("/api/current-user", { signal: AbortSignal.abort() }),
  ).rejects.toMatchObject({ name: "AbortError" });
  expect(handled).toHaveBeenCalledOnce();
});

it.each([
  [`{"id":`, "application/json"],
  ["{oops}", "application/json"],
  ["", "application/json"],
  [" ", "application/json"],
  ["{}", "text/plain"],
])(
  "routes unreadable HTTP 200 JSON through the handler once",
  async (body, contentType) => {
    server.use(
      http.get(
        me,
        () =>
          new HttpResponse(body, {
            headers: { "content-type": contentType },
          }),
      ),
    );
    const { api, handled } = await client();
    await expect(api.GET("/api/current-user")).rejects.toMatchObject({
      code: "unexpected",
      status: 200,
    });
    expect(handled).toHaveBeenCalledOnce();
  },
);

it("rejects an empty JSON response when its content length is zero", async () => {
  server.use(
    http.get(
      me,
      () =>
        new HttpResponse(null, {
          headers: {
            "content-type": "application/json",
            "content-length": "0",
          },
        }),
    ),
  );
  const { api, handled } = await client();
  await expect(api.GET("/api/current-user")).rejects.toMatchObject({
    code: "unexpected",
    status: 200,
  });
  expect(handled).toHaveBeenCalledOnce();
});

it("rejects a JSON-looking success body without a media type", async () => {
  server.use(
    http.get(me, () => new HttpResponse(new TextEncoder().encode("{}"))),
  );
  const { api, handled } = await client();
  await expect(api.GET("/api/current-user")).rejects.toMatchObject({
    code: "unexpected",
    status: 200,
  });
  expect(handled).toHaveBeenCalledOnce();
});

it("normalizes a disconnected write response without suggesting an automatic retry", async () => {
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode(`{"id":`));
      controller.error(new TypeError("connection lost"));
    },
  });
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async () =>
        new Response(stream, {
          status: 200,
          headers: { "content-type": "application/json" },
        }),
    ),
  );
  const { api, handled } = await client();
  await expect(
    api.POST("/api/local/session", {
      body: { token: "sample" },
    }),
  ).rejects.toMatchObject({
    code: "network",
    status: 200,
    message: expect.stringContaining("couldn't confirm the result"),
  });
  expect(handled).toHaveBeenCalledOnce();
});

it("preserves no-content and explicitly non-JSON responses", async () => {
  server.use(
    http.get(me, () => HttpResponse.text("plain")),
    http.delete(
      origin + "/api/local/session",
      () => new HttpResponse(null, { status: 204 }),
    ),
  );
  const { api, handled } = await client();
  await expect(
    api.GET("/api/current-user", { parseAs: "text" }),
  ).resolves.toMatchObject({ data: "plain" });
  await expect(api.DELETE("/api/local/session")).resolves.toMatchObject({
    data: undefined,
  });
  expect(handled).not.toHaveBeenCalled();
});
