// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import {
  MutationObserver,
  onlineManager,
  useQueryClient,
} from "@tanstack/react-query";
import type { QueryClient } from "@tanstack/react-query";
import {
  cleanup,
  configure,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import { MemoryRouter, useLocation } from "react-router";
import {
  afterAll,
  afterEach,
  beforeAll,
  describe,
  expect,
  it,
  vi,
} from "vitest";
import { axe } from "vitest-axe";
import type { Api } from "../src/api/client";
import type { components } from "../src/api/schema";
import { initializeI18n } from "../src/locales/i18n";
import { App } from "../src/shell/App";
import { useApi } from "../src/shell/api-context";
import * as navigation from "../src/shell/navigation";
import { registerShellRoute } from "../src/shell/routes";
import type { User } from "../src/shell/session-types";
import { useFeatures } from "../src/shell/useFeatures";

const account = {
  id: "00000000-0000-4000-8000-000000000001",
  email: "writer@example.test",
  display_name: "Test Writer",
  role: "user",
  locale: "en",
  must_change_password: false,
} satisfies User;

const otherAccount = {
  ...account,
  id: "00000000-0000-4000-8000-000000000002",
  email: "other@example.test",
};

const initiallyOnline = onlineManager.isOnline();
configure({ asyncUtilTimeout: 5000 });
vi.setConfig({ testTimeout: 15_000 });

const meta = {
  version: "0.1.0",
  setup_required: false,
  public_url: "http://127.0.0.1:8765",
  supported_locales: ["en", "zh-CN"],
  default_locale: "en",
} satisfies components["schemas"]["MetaResponse"];

const url = (path: string) => window.location.origin + path;
type ErrorBody = {
  error: { code: string; message: string; params: Record<string, unknown> };
};
const error = (
  status: number,
  code: string,
  message = "Server message",
  params = {},
) =>
  HttpResponse.json<ErrorBody>(
    { error: { code, message, params } },
    { status },
  );

const server = setupServer(
  http.get(url("/api/meta"), () => HttpResponse.json(meta)),
  http.get(url("/api/auth/me"), () =>
    error(401, "auth.authentication_required"),
  ),
);

type Observed = {
  api?: Api;
  cache?: QueryClient;
  path?: string;
  historyState?: unknown;
};
const observed: Observed = {};

function LocationProbe() {
  const { pathname, search, hash, state } = useLocation();
  observed.path = pathname + search + hash;
  observed.historyState = state;
  return null;
}

vi.mock("../src/shared/RegionStates", async (load) => {
  const actual = await load<typeof import("../src/shared/RegionStates")>();
  return {
    ...actual,
    EmptyState(props: Parameters<typeof actual.EmptyState>[0]) {
      observed.api = useApi();
      observed.cache = useQueryClient();
      return <actual.EmptyState {...props} />;
    },
  };
});

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => {
  cleanup();
  onlineManager.setOnline(initiallyOnline);
  server.resetHandlers();
  delete observed.api;
  delete observed.cache;
  delete observed.path;
  delete observed.historyState;
});
afterAll(() => server.close());

async function show(path = "/projects", browserLanguage = "en") {
  const language = await initializeI18n(browserLanguage);
  const rendered = render(
    <MemoryRouter initialEntries={[path]}>
      <LocationProbe />
      <App language={language} />
    </MemoryRouter>,
  );
  return { ...rendered, language };
}

async function login(email = account.email) {
  fireEvent.change(await screen.findByLabelText("Email"), {
    target: { value: email },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: "invented-initial-value" },
  });
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

async function accessible(container: HTMLElement) {
  // jsdom has no layout or canvas implementation for colour contrast.
  expect(
    (await axe(container, { rules: { "color-contrast": { enabled: false } } }))
      .violations,
  ).toEqual([]);
}

describe("shell session and route guards", () => {
  it(
    "loads metadata first, then redirects a startup 401 and restores the full path after sign-in",
    { timeout: 15_000 },
    async () => {
      const requests: string[] = [];
      server.use(
        http.get(url("/api/meta"), ({ request }) => {
          requests.push("meta");
          expect(request.credentials).toBe("include");
          return HttpResponse.json(meta);
        }),
        http.get(url("/api/auth/me"), () => {
          requests.push("identity");
          return error(401, "auth.authentication_required");
        }),
        http.post<never, components["schemas"]["LoginInput"]>(
          url("/api/auth/login"),
          async ({ request }) => {
            expect(request.headers.get("Accept-Language")).toBe("en");
            expect(await request.json()).toEqual({
              email: account.email,
              password: "invented-initial-value",
            });
            return HttpResponse.json(account);
          },
        ),
      );
      const { container } = await show("/projects?view=all#list");
      expect(
        await screen.findByRole("heading", { name: "Sign in" }),
      ).toBeVisible();
      expect(container.querySelector("main img[alt='']")).toHaveAttribute(
        "src",
        "/assets/lighthouse.svg",
      );
      expect(requests).toEqual(["meta", "identity"]);
      await accessible(container);
      await login();
      expect(
        await screen.findByRole("navigation", { name: "Account navigation" }),
      ).toBeVisible();
      expect(observed.path).toBe("/projects?view=all#list");
      await accessible(container);
    },
  );

  it("clears cached data on a later authentication-required response and returns to the same path", async () => {
    server.use(http.get(url("/api/auth/me"), () => HttpResponse.json(account)));
    await show("/projects?view=recent");
    await screen.findByRole("heading", { name: "Projects" });
    const { api, cache } = observed;
    expect(api && cache).toBeDefined();
    cache?.setQueryData(["private"], { id: 1 });

    server.use(
      http.get(url("/api/auth/me"), () =>
        error(401, "auth.authentication_required"),
      ),
      http.post(url("/api/auth/login"), () => HttpResponse.json(account)),
    );
    await expect(api?.GET("/api/auth/me")).rejects.toMatchObject({
      code: "auth.authentication_required",
    });
    expect(cache?.getQueryData(["private"])).toBeUndefined();
    await screen.findByRole("heading", { name: "Sign in" });
    await login();
    await screen.findByRole("heading", { name: "Projects" });
    expect(observed.path).toBe("/projects?view=recent");
  });

  it.each(["sign-out", "session expiry"])(
    "drops the first account's return address after %s and signs the second account in at Projects",
    async (reason) => {
      server.use(
        http.get(url("/api/auth/me"), () => HttpResponse.json(account)),
        http.post(
          url("/api/auth/logout"),
          () => new HttpResponse(null, { status: 204 }),
        ),
        http.post(url("/api/auth/login"), () =>
          HttpResponse.json(otherAccount),
        ),
      );
      await show("/p/example?node=9#note");
      await screen.findByRole("heading", { name: "Page not found" });
      if (reason === "sign-out") {
        await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
      } else {
        server.use(
          http.get(url("/api/auth/me"), () =>
            error(401, "auth.authentication_required"),
          ),
        );
        await expect(observed.api?.GET("/api/auth/me")).rejects.toMatchObject({
          status: 401,
        });
      }
      await screen.findByRole("heading", { name: "Sign in" });
      expect(observed.historyState).toBeNull();
      await login(otherAccount.email);
      await screen.findByRole("heading", { name: "Projects" });
      expect(observed.path).toBe("/projects");
    },
  );

  it("discards a return address after an explicit sign-out even for the same account", async () => {
    server.use(
      http.get(url("/api/auth/me"), () => HttpResponse.json(account)),
      http.post(
        url("/api/auth/logout"),
        () => new HttpResponse(null, { status: 204 }),
      ),
      http.post(url("/api/auth/login"), () => HttpResponse.json(account)),
    );
    await show("/projects?view=previous");
    await userEvent.click(
      await screen.findByRole("button", { name: "Sign out" }),
    );
    await login();
    await screen.findByRole("heading", { name: "Projects" });
    expect(observed.path).toBe("/projects");
  });

  it("runs localhost queries and writes offline and never replays a failed write on reconnect", async () => {
    server.use(http.get(url("/api/auth/me"), () => HttpResponse.json(account)));
    await show();
    await screen.findByRole("heading", { name: "Projects" });
    const cache = observed.cache!;
    const write = vi.fn(async () => {
      throw new Error("write failed");
    });
    const mutation = new MutationObserver(cache, { mutationFn: write });
    onlineManager.setOnline(false);
    await expect(
      cache.fetchQuery({
        queryKey: ["local"],
        queryFn: async () => (await observed.api!.GET("/api/auth/me")).data,
      }),
    ).resolves.toMatchObject({ id: account.id });
    await expect(mutation.mutate(undefined)).rejects.toThrow("write failed");
    expect(mutation.getCurrentResult().isPaused).toBe(false);
    onlineManager.setOnline(true);
    await cache.resumePausedMutations();
    expect(write).toHaveBeenCalledOnce();
  });

  it("renders an independently registered route under the shell guard", async () => {
    registerShellRoute({
      path: "/example-route/:id",
      Component: () => <h1>Registered screen</h1>,
    });
    server.use(http.get(url("/api/auth/me"), () => HttpResponse.json(account)));
    await show("/example-route/sample/");
    expect(
      await screen.findByRole("heading", { name: "Registered screen" }),
    ).toBeVisible();
  });

  it("keeps sign-out focused when the request fails", async () => {
    server.use(
      http.get(url("/api/auth/me"), () => HttpResponse.json(account)),
      http.post(url("/api/auth/logout"), () =>
        error(503, "unavailable", "Sign-out failed"),
      ),
    );
    await show();
    const button = await screen.findByRole("button", { name: "Sign out" });
    await userEvent.click(button);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Sign-out failed",
    );
    expect(button).toHaveFocus();
  });

  it("cancels an old account's outstanding request before a different account signs in", async () => {
    server.use(
      http.get(url("/api/auth/me"), () => HttpResponse.json(account)),
      http.post(
        url("/api/auth/logout"),
        () => new HttpResponse(null, { status: 204 }),
      ),
      http.post(url("/api/auth/login"), () => HttpResponse.json(otherAccount)),
    );
    await show();
    await screen.findByRole("heading", { name: "Projects" });

    let began!: () => void;
    let finish!: () => void;
    const started = new Promise<void>((resolve) => {
      began = resolve;
    });
    const outstanding = new Promise<void>((resolve) => {
      finish = resolve;
    });
    server.use(
      http.get(url("/api/auth/me"), async () => {
        began();
        await outstanding;
        return error(401, "auth.authentication_required");
      }),
    );
    const result = observed
      .api!.GET("/api/auth/me")
      .catch((failure: unknown) => failure);
    try {
      await started;
      await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
      await login(otherAccount.email);
      await screen.findByRole("heading", { name: "Projects" });
    } finally {
      finish();
    }
    expect(await result).toMatchObject({ name: "AbortError" });
    expect(screen.getByRole("heading", { name: "Projects" })).toBeVisible();
  });

  it.each([
    "/",
    "/login",
    "/setup",
    "/projects",
    "/p/one?node=two",
    "/me/account",
    "/unregistered",
  ])(
    "locks %s during forced password change while metadata remains available",
    async (path) => {
      let metaLoads = 0;
      server.use(
        http.get(url("/api/meta"), () => {
          metaLoads += 1;
          return HttpResponse.json(meta);
        }),
        http.get(url("/api/auth/me"), () =>
          HttpResponse.json({ ...account, must_change_password: true }),
        ),
        http.post(
          url("/api/auth/password"),
          () => new HttpResponse(null, { status: 204 }),
        ),
      );
      const { container } = await show(path);
      await screen.findByRole("heading", { name: "Change password" });
      expect(container.querySelector("main img[alt='']")).toHaveAttribute(
        "src",
        "/assets/lighthouse.svg",
      );
      expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
      expect(metaLoads).toBe(1);
      if (path !== "/projects") return;

      await accessible(container);
      fireEvent.change(screen.getByLabelText("Current password"), {
        target: { value: "invented-initial-value" },
      });
      fireEvent.change(screen.getByLabelText("New password"), {
        target: { value: "invented-changed-value" },
      });
      await userEvent.click(
        screen.getByRole("button", { name: "Change password" }),
      );
      await screen.findByRole("heading", { name: "Projects" });
      expect(observed.path).toBe("/projects");
    },
  );

  it("forces password change after a password-change-required response during a session", async () => {
    server.use(http.get(url("/api/auth/me"), () => HttpResponse.json(account)));
    await show();
    await screen.findByRole("heading", { name: "Projects" });
    server.use(
      http.get(url("/api/auth/me"), () =>
        error(403, "auth.password_change_required"),
      ),
    );
    await expect(observed.api?.GET("/api/auth/me")).rejects.toMatchObject({
      status: 403,
    });
    expect(
      await screen.findByRole("heading", { name: "Change password" }),
    ).toBeVisible();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  it("shows a full-page origin error with a link to the configured address", async () => {
    server.use(
      http.post(url("/api/auth/login"), () =>
        error(403, "auth.origin_not_allowed"),
      ),
    );
    const { container } = await show();
    await login();
    expect(
      await screen.findByRole("link", { name: meta.public_url }),
    ).toHaveAttribute("href", meta.public_url + "/");
    expect(
      screen.queryByRole("button", { name: "Sign in" }),
    ).not.toBeInTheDocument();
    await accessible(container);
  });

  it("uses the account locale and returns to the browser locale after sign-out", async () => {
    server.use(
      http.get(url("/api/auth/me"), () =>
        HttpResponse.json({ ...account, locale: "zh-CN" }),
      ),
      http.post(url("/api/auth/logout"), ({ request }) => {
        expect(request.headers.get("Accept-Language")).toBe("zh-CN");
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { language } = await show();
    await userEvent.click(
      await screen.findByRole("button", { name: "退出登录" }),
    );
    expect(
      await screen.findByRole("heading", { name: "Sign in" }),
    ).toBeVisible();
    expect(language.language).toBe("en");
  });

  it("routes an empty installation to the setup boundary", async () => {
    server.use(
      http.get(url("/api/meta"), () =>
        HttpResponse.json({ ...meta, setup_required: true }),
      ),
    );
    const { container } = await show("/login");
    expect(
      await screen.findByRole("heading", { name: "First-time setup" }),
    ).toBeVisible();
    expect(observed.path).toBe("/setup");
    await accessible(container);
  });

  it("keeps the loading region and lets the user retry a failed startup", async () => {
    server.use(
      http.get(url("/api/meta"), () =>
        error(503, "unavailable", "Please try again."),
      ),
    );
    const { container } = await show();
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
    await accessible(container);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Please try again.",
    );
    await accessible(container);
    server.resetHandlers();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByRole("heading", { name: "Sign in" }),
    ).toBeVisible();
    expect(screen.getByRole("main")).toHaveFocus();
  });

  it("shows a malformed startup response and returns focus to main when its toast is dismissed", async () => {
    server.use(
      http.get(
        url("/api/meta"),
        () =>
          new HttpResponse('{"version":', {
            headers: { "content-type": "application/json" },
          }),
      ),
    );
    await show();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "unexpected response",
    );
    const dismiss = await screen.findByRole("button", { name: "Dismiss" });
    await userEvent.click(dismiss);
    expect(dismiss).not.toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveFocus();
  });
});

describe("authentication form errors", () => {
  it("keeps pending form input in place when an asset reload is requested", async () => {
    await show();
    const email = await screen.findByLabelText("Email");
    fireEvent.change(email, { target: { value: account.email } });
    const requestReload = () =>
      window.dispatchEvent(
        new Event("inkstage:before-asset-reload", { cancelable: true }),
      );
    expect(requestReload()).toBe(false);
    expect(email).toHaveValue(account.email);
    fireEvent.change(email, { target: { value: "" } });
    expect(requestReload()).toBe(true);
  });

  it("associates server validation with the field and focuses it", async () => {
    server.use(
      http.post(url("/api/auth/login"), () =>
        error(422, "validation_failed", "Invalid", {
          errors: [{ field: "body.email", type: "too_long" }],
        }),
      ),
    );
    const { container } = await show();
    await login();
    const input = screen.getByLabelText("Email");
    await waitFor(() =>
      expect(input).toHaveAccessibleDescription("Enter fewer characters."),
    );
    expect(input).toHaveFocus();
    expect(input).toHaveAttribute("aria-invalid", "true");
    await accessible(container);
  });

  it("shows the server's sign-in failure message and adds the lock hint after repeated failures", async () => {
    server.use(
      http.post(url("/api/auth/login"), () =>
        error(
          401,
          "auth.invalid_credentials",
          "The email or password is incorrect.",
        ),
      ),
    );
    const { container } = await show();
    await login();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The email or password is incorrect.",
    );
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText(/account may be locked/)).toBeVisible();
    await accessible(container);
  });

  it("blocks submission during IME composition", async () => {
    const submit = vi.fn(() => HttpResponse.json(account));
    server.use(http.post(url("/api/auth/login"), submit));
    await show();
    const email = await screen.findByLabelText("Email");
    const password = screen.getByLabelText("Password");
    fireEvent.change(email, { target: { value: account.email } });
    fireEvent.change(password, { target: { value: "invented-initial-value" } });
    fireEvent.compositionStart(password);
    expect(
      fireEvent.keyDown(password, { key: "Enter", isComposing: true }),
    ).toBe(false);
    fireEvent.submit(password.closest("form")!);
    expect(submit).not.toHaveBeenCalled();
    fireEvent.compositionEnd(password);
    expect(fireEvent.keyDown(password, { key: "Enter", keyCode: 229 })).toBe(
      false,
    );
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByRole("heading", { name: "Projects" });
    expect(submit).toHaveBeenCalledOnce();
  });
});

it("leaves core navigation ungated and reports no registered features", () => {
  const entries = navigation.navigationEntries();
  expect(entries.length).toBeGreaterThan(0);
  expect(entries.every((entry) => !("feature" in entry))).toBe(true);
  expect(renderHook(useFeatures).result.current).toEqual({});
});

it("renders registered project links in the header beside account navigation", async () => {
  const registry = vi.spyOn(navigation, "navigationEntries").mockReturnValue([
    ...navigation.navigationEntries(),
    {
      id: "outline",
      area: "project",
      route: "/p/:project",
      labelKey: "common:title",
      order: 10,
    },
  ]);
  try {
    server.use(http.get(url("/api/auth/me"), () => HttpResponse.json(account)));
    await show("/p/example");
    const header = within(await screen.findByRole("banner"));
    const project = header.getByRole("navigation", {
      name: "Project navigation",
    });
    expect(within(project).getByRole("link")).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(
      header.getByRole("navigation", { name: "Account navigation" }),
    ).toBeVisible();
  } finally {
    registry.mockRestore();
  }
});
