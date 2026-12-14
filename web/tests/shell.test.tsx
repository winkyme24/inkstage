// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import {
  MutationObserver,
  onlineManager,
  useQueryClient,
} from "@tanstack/react-query";
import type { QueryClient } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  renderHook,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { useLayoutEffect } from "react";
import { useLocation } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as apiClient from "../src/api/client";
import type { Api } from "../src/api/client";
import { ApiError } from "../src/api/errors";
import type { components } from "../src/api/schema";
import { EmptyState } from "../src/shared/RegionStates";
import { useApi } from "../src/shell/api-context";
import { registerNavigation } from "../src/shell/navigation";
import { registerShellRoute } from "../src/shell/routes";
import { useFeatures } from "../src/shell/useFeatures";

import {
  account,
  accessible,
  error,
  meta,
  mockProject,
  mockSignedIn,
  project,
  renderWithProviders,
  server,
  url,
  useTestServer,
} from "./support";

const otherAccount = {
  ...account,
  id: "00000000-0000-4000-8000-000000000002",
  email: "other@example.test",
};

const initiallyOnline = onlineManager.isOnline();

const registry = vi.hoisted(() => ({
  routes: new Map<string, Parameters<typeof registerShellRoute>[0]>(),
  navigation: new Map<string, Parameters<typeof registerNavigation>[0]>(),
}));

vi.mock("../src/shell/routes", async () => {
  const { matchRoutes } = await import("react-router");
  const shellRoutes = () => [...registry.routes.values()];
  return {
    shellRoutes,
    shellHeaderStatuses: () => [],
    setupRoute: () => undefined,
    registerShellRoute: (route: Parameters<typeof registerShellRoute>[0]) =>
      registry.routes.set(route.path, route),
    screenPattern: (path: string) =>
      matchRoutes(shellRoutes(), path)?.[0]?.route.path ?? "*",
  };
});

vi.mock("../src/shell/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../src/shell/navigation")>()),
  navigationEntries: () => [...registry.navigation.values()],
  registerNavigation: (entry: Parameters<typeof registerNavigation>[0]) =>
    registry.navigation.set(entry.id, entry),
}));

beforeEach(() => {
  registry.routes.clear();
  registry.navigation.clear();
  registerShellRoute({
    path: "/projects",
    Component: () => (
      <EmptyState title="Projects" description="Test project list" />
    ),
  });
  registerNavigation({
    id: "projects",
    area: "account",
    route: "/projects",
    labelKey: "shell:projects",
    order: 10,
  });
});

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

useTestServer();
afterEach(() => {
  onlineManager.setOnline(initiallyOnline);
  delete observed.api;
  delete observed.cache;
  delete observed.path;
  delete observed.historyState;
});
function show(path = "/projects", browserLanguage = "en") {
  return renderWithProviders({
    path,
    browserLanguage,
    probe: <LocationProbe />,
  });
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
        http.get(url("/api/current-user"), () => {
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
    server.use(
      http.get(url("/api/current-user"), () => HttpResponse.json(account)),
    );
    await show("/projects?view=recent");
    await screen.findByRole("heading", { name: "Projects" });
    const { api, cache } = observed;
    expect(api && cache).toBeDefined();
    cache?.setQueryData(["private"], { id: 1 });

    server.use(
      http.get(url("/api/current-user"), () =>
        error(401, "auth.authentication_required"),
      ),
      http.post(url("/api/auth/login"), () => HttpResponse.json(account)),
    );
    await expect(api?.GET("/api/current-user")).rejects.toMatchObject({
      code: "auth.authentication_required",
    });
    expect(cache?.getQueryData(["private"])).toBeUndefined();
    await screen.findByRole("heading", { name: "Sign in" });
    await login();
    await screen.findByRole("heading", { name: "Projects" });
    expect(observed.path).toBe("/projects?view=recent");
  });

  it("keeps the full return address when expiry beats the signed-in effect", async () => {
    mockSignedIn();
    server.use(
      http.post(url("/api/auth/login"), () => HttpResponse.json(account)),
    );
    let expire: (() => void) | undefined;
    const { createApi } = apiClient;
    const factory = vi
      .spyOn(apiClient, "createApi")
      .mockImplementationOnce((language, onError, ...options) => {
        expire = () =>
          onError(new ApiError(401, "auth.authentication_required", "Sign in"));
        return createApi(language, onError, ...options);
      });
    registerShellRoute({
      path: "/projects",
      Component: function Projects() {
        useLayoutEffect(() => {
          // Deliver the API error before the shell's passive effect from the
          // same signed-in render.
          expire?.();
          expire = undefined;
        }, []);
        return <EmptyState title="Projects" description="Test project list" />;
      },
    });

    try {
      await show("/projects?view=recent#list");
    } finally {
      factory.mockRestore();
    }
    await screen.findByRole("heading", { name: "Sign in" });
    await login();
    await screen.findByRole("heading", { name: "Projects" });
    expect(observed.path).toBe("/projects?view=recent#list");
  });

  it.each(["sign-out", "session expiry"])(
    "drops the first account's return address after %s and signs the second account in at Projects",
    async (reason) => {
      mockProject();
      server.use(
        http.post(
          url("/api/auth/logout"),
          () => new HttpResponse(null, { status: 204 }),
        ),
        http.post(url("/api/auth/login"), () =>
          HttpResponse.json(otherAccount),
        ),
      );
      await show(`/p/${project.id}/unknown-test-screen?node=9#note`);
      await screen.findByRole("heading", { name: "Page not found" });
      if (reason === "sign-out") {
        await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
      } else {
        server.use(
          http.get(url("/api/current-user"), () =>
            error(401, "auth.authentication_required"),
          ),
        );
        await expect(
          observed.api?.GET("/api/current-user"),
        ).rejects.toMatchObject({
          status: 401,
        });
      }
      await screen.findByRole("heading", { name: "Sign in" });
      expect(observed.historyState).toBeNull();
      const message = screen.queryByText(
        "Your sign-in has ended. Sign in again to continue.",
      );
      if (reason === "session expiry") expect(message).toBeVisible();
      else expect(message).toBeNull();
      await login(otherAccount.email);
      await screen.findByRole("heading", { name: "Projects" });
      expect(observed.path).toBe("/projects");
    },
  );

  it("discards a return address after an explicit sign-out even for the same account", async () => {
    server.use(
      http.get(url("/api/current-user"), () => HttpResponse.json(account)),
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
    server.use(
      http.get(url("/api/current-user"), () => HttpResponse.json(account)),
    );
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
        queryFn: async () =>
          (await observed.api!.GET("/api/current-user")).data,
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
    server.use(
      http.get(url("/api/current-user"), () => HttpResponse.json(account)),
    );
    await show("/example-route/sample/");
    expect(
      await screen.findByRole("heading", { name: "Registered screen" }),
    ).toBeVisible();
  });

  it("keeps sign-out focused when the request fails", async () => {
    server.use(
      http.get(url("/api/current-user"), () => HttpResponse.json(account)),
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
      http.get(url("/api/current-user"), () => HttpResponse.json(account)),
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
      http.get(url("/api/current-user"), async () => {
        began();
        await outstanding;
        return error(401, "auth.authentication_required");
      }),
    );
    const result = observed
      .api!.GET("/api/current-user")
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
        http.get(url("/api/current-user"), () =>
          error(403, "auth.password_change_required"),
        ),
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
    server.use(
      http.get(url("/api/current-user"), () => HttpResponse.json(account)),
    );
    await show();
    await screen.findByRole("heading", { name: "Projects" });
    server.use(
      http.get(url("/api/current-user"), () =>
        error(403, "auth.password_change_required"),
      ),
    );
    await expect(observed.api?.GET("/api/current-user")).rejects.toMatchObject({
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
      http.get(url("/api/current-user"), () =>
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

  it("shows a malformed startup response only in its failed region", async () => {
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
    expect(screen.getAllByText(/unexpected response/u)).toHaveLength(1);
    expect(
      screen.queryByRole("button", { name: "Dismiss" }),
    ).not.toBeInTheDocument();
  });
});

describe("authentication form errors", () => {
  it("keeps pending form input in place when an asset reload is requested", async () => {
    await show();
    const email = await screen.findByLabelText("Email");
    const user = userEvent.setup();
    await user.type(email, account.email);
    const requestReload = () =>
      window.dispatchEvent(
        new Event("inkstage:before-asset-reload", { cancelable: true }),
      );
    // The form can be visible before its reload listener is installed.
    await waitFor(() => expect(requestReload()).toBe(false));
    expect(email).toHaveValue(account.email);
    await user.clear(email);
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

it("exposes an empty feature map outside an authenticated shell", () => {
  expect(renderHook(useFeatures).result.current).toEqual({});
});

it.each([false, true])(
  "queries feature states only when a route names a feature (%s)",
  async (hasFeature) => {
    mockSignedIn();
    if (hasFeature) {
      registerShellRoute({
        path: "/me/x/sample",
        feature: "sample.read",
        Component: () => null,
      });
    }
    const lookup = vi.fn(() => HttpResponse.json({}));
    server.use(http.get(url("/api/features"), lookup));
    await show();
    await screen.findByRole("heading", { name: "Projects" });
    if (hasFeature) await waitFor(() => expect(lookup).toHaveBeenCalledOnce());
    else expect(lookup).not.toHaveBeenCalled();
  },
);

function registerSampleFeature() {
  registerNavigation({
    id: "sample",
    area: "account",
    route: "/me/x/sample",
    labelKey: "usage:title",
    order: 50,
    feature: "sample.read",
  });
}

const featureAnswer = (): Response =>
  HttpResponse.json({ "sample.read": { state: "allowed" } });

it("shows feature navigation after a retry and keeps the successful answer for the session", async () => {
  mockSignedIn();
  registerSampleFeature();
  const lookup = vi
    .fn(featureAnswer)
    .mockImplementationOnce(() => HttpResponse.error());
  server.use(http.get(url("/api/features"), lookup));
  await show();
  expect(await screen.findByRole("link", { name: "Usage" })).toBeVisible();
  expect(lookup).toHaveBeenCalledTimes(2);

  await act(async () => {
    window.dispatchEvent(new Event("focus"));
    window.dispatchEvent(new Event("visibilitychange"));
    onlineManager.setOnline(false);
    onlineManager.setOnline(true);
    await observed.cache?.invalidateQueries();
  });
  expect(lookup).toHaveBeenCalledTimes(2);
});

it.each(["focus", "reconnect"])(
  "starts a fresh lookup on %s after the two retries fail",
  async (event) => {
    mockSignedIn();
    registerSampleFeature();
    const failed = () => error(503, "sample.unavailable");
    const lookup = vi
      .fn(featureAnswer)
      .mockImplementationOnce(failed)
      .mockImplementationOnce(failed)
      .mockImplementationOnce(failed);
    server.use(http.get(url("/api/features"), lookup));
    await show();
    await waitFor(() =>
      expect(
        observed.cache?.getQueryState(["extension-features", account.id])
          ?.status,
      ).toBe("error"),
    );
    expect(lookup).toHaveBeenCalledTimes(3);
    expect(screen.queryByRole("link", { name: "Usage" })).toBeNull();

    if (event === "focus") window.dispatchEvent(new Event("focus"));
    else {
      onlineManager.setOnline(false);
      onlineManager.setOnline(true);
    }
    expect(await screen.findByRole("link", { name: "Usage" })).toBeVisible();
    expect(lookup).toHaveBeenCalledTimes(4);
  },
);

it("drops an in-flight feature retry when the account signs out", async () => {
  mockSignedIn();
  registerSampleFeature();
  let resume = () => {};
  const pending = new Promise<void>((resolve) => {
    resume = resolve;
  });
  let requestSignal: AbortSignal | undefined;
  const lookup = vi
    .fn<(info: { request: Request }) => Response | Promise<Response>>(() =>
      HttpResponse.json({}),
    )
    .mockImplementationOnce(() => HttpResponse.error())
    .mockImplementationOnce(({ request }) => {
      requestSignal = request.signal;
      return pending.then(featureAnswer);
    });
  server.use(
    http.get(url("/api/features"), lookup),
    http.post(
      url("/api/auth/logout"),
      () => new HttpResponse(null, { status: 204 }),
    ),
    http.post(url("/api/auth/login"), () => HttpResponse.json(otherAccount)),
  );
  try {
    await show();
    await waitFor(() => expect(requestSignal).toBeDefined());
    expect(requestSignal?.aborted).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await screen.findByRole("heading", { name: "Sign in" });
    expect(requestSignal?.aborted).toBe(true);
    await login(otherAccount.email);
    await screen.findByRole("heading", { name: "Projects" });
    await waitFor(() =>
      expect(
        observed.cache?.getQueryData(["extension-features", otherAccount.id]),
      ).toEqual({}),
    );
    await act(async () => {
      resume();
      await pending;
    });
    expect(
      observed.cache?.getQueryData(["extension-features", account.id]),
    ).toBeUndefined();
    expect(screen.queryByRole("link", { name: "Usage" })).toBeNull();
    expect(lookup).toHaveBeenCalledTimes(3);
  } finally {
    resume();
  }
});

it("renders registered project links in the header beside account navigation", async () => {
  registerNavigation({
    id: "outline",
    area: "project",
    route: "/p/:project",
    labelKey: "common:title",
    order: 10,
  });
  mockProject();
  await show(`/p/${project.id}`);
  const header = within(await screen.findByRole("banner"));
  const projectNav = header.getByRole("navigation", {
    name: "Project navigation",
  });
  expect(
    within(projectNav).getByRole("link", { name: "Inkstage" }),
  ).toHaveAttribute("aria-current", "page");
  expect(
    header.getByRole("navigation", { name: "Account navigation" }),
  ).toBeVisible();
});
