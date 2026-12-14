import { cleanup, configure, render } from "@testing-library/react";
import type { RenderOptions } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { afterAll, afterEach, beforeAll, expect, vi } from "vitest";
import { axe } from "vitest-axe";
import type { components } from "../../src/api/schema";
import { initializeI18n } from "../../src/locales/i18n";
import { App } from "../../src/shell/App";
import type { SetupToken } from "../../src/shell/setup-token";

declare const jsdom: { window: Pick<Window, "localStorage"> };

export const account = {
  id: "00000000-0000-4000-8000-000000000001",
  email: "writer@example.test",
  display_name: "Test Writer",
  role: "user",
  locale: "en",
  password_change_required: false,
  first_run: false,
  start_password_set: true,
} satisfies components["schemas"]["CurrentUserOutput"] & {
  email: string;
  role: string;
};

export const meta = {
  version: "0.1.0",
  network_password: false,
  public_url: "http://127.0.0.1:8765",
  supported_locales: ["en", "zh-CN"],
  default_locale: "en",
} satisfies components["schemas"]["MetaResponse"];

export const url = (path: string) => window.location.origin + path;

type Project = components["schemas"]["ProjectOutput"];
export const project = {
  id: "00000000-0000-4000-8000-000000000003",
  name: "Sample project",
  writing_language: "en",
  created_at: "2025-01-01T00:00:00Z",
  updated_at: "2025-01-01T00:00:00Z",
} satisfies Project;

export function mockProject(sample: Project = project) {
  mockSignedIn();
  const load = vi.fn(() => HttpResponse.json<Project>(sample));
  server.use(http.get(url(`/api/projects/${sample.id}`), load));
  return load;
}

export async function accessible(container: HTMLElement = document.body) {
  // jsdom has no layout or canvas implementation for colour contrast.
  expect(
    (await axe(container, { rules: { "color-contrast": { enabled: false } } }))
      .violations,
  ).toEqual([]);
}

type ErrorBody = {
  error: { code: string; message: string; params: Record<string, unknown> };
};

export function error(
  status: number,
  code: string,
  message = "Server message",
  params: Record<string, unknown> = {},
) {
  return HttpResponse.json<ErrorBody>(
    { error: { code, message, params } },
    { status },
  );
}

export const server = setupServer(
  http.get(url("/api/projects/:projectId/assist/runs"), () =>
    HttpResponse.json<components["schemas"]["RunListEntry"][]>([]),
  ),
  http.get(url("/api/meta"), () => HttpResponse.json(meta)),
  http.get(url("/api/current-user"), () =>
    error(401, "auth.authentication_required"),
  ),
  http.get(url("/api/local/settings"), () =>
    HttpResponse.json({
      password_set: false,
      password_change_required: false,
      network_enabled: false,
    }),
  ),
);

export function useTestServer() {
  configure({ asyncUtilTimeout: 5000 });
  vi.setConfig({ testTimeout: 15_000 });
  beforeAll(() => {
    // Node also exposes localStorage, so use the browser storage from jsdom.
    vi.stubGlobal("localStorage", jsdom.window.localStorage);
    server.listen({ onUnhandledRequest: "error" });
  });
  afterEach(() => {
    cleanup();
    server.resetHandlers();
    localStorage.clear();
  });
  afterAll(() => {
    server.close();
    vi.unstubAllGlobals();
  });
}

export function mockSignedIn(
  user: components["schemas"]["CurrentUserOutput"] = account,
) {
  server.use(http.get(url("/api/current-user"), () => HttpResponse.json(user)));
}

export async function renderWithProviders({
  path = "/projects",
  browserLanguage = "en",
  probe,
  onCaughtError,
  setupToken,
}: {
  path?: string;
  browserLanguage?: string;
  probe?: ReactNode;
  onCaughtError?: RenderOptions["onCaughtError"];
  setupToken?: SetupToken;
} = {}) {
  const language = await initializeI18n(browserLanguage);
  const rendered = render(
    <MemoryRouter initialEntries={[path]}>
      {probe}
      <App language={language} setupToken={setupToken} />
    </MemoryRouter>,
    { onCaughtError },
  );
  return { ...rendered, language };
}
