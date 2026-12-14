// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { screen, waitFor } from "@testing-library/react";

import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, it, vi } from "vitest";
import type { components } from "../src/api/schema";
import { ImportedProjectNotice } from "../src/features/projects/public";
import "../src/features/setup/setup.route";
import { captureSetupToken } from "../src/shell/setup-token";
import { registerShellRoute } from "../src/shell/routes";
import { useProject } from "../src/shell/project-context";
import {
  account,
  accessible,
  error,
  mockSignedIn,
  project,
  renderWithProviders,
  server,
  url,
  useTestServer,
} from "./support";

const launchToken = "invented-launch-token-for-tests";
const savedCredential = {
  id: "00000000-0000-4000-8000-000000000020",
  provider: "openai",
  label: "Sample service",
  base_url: null,
  masked_key: "…demo",
  tier_models: null,
  priority: 0,
  monthly_cap_usd: null,
  status: "active",
  created_at: "2026-01-01T00:00:00Z",
  unreadable: false,
  cap_unreliable: false,
  unsettled_calls: 0,
  priced: {},
} satisfies components["schemas"]["CredentialOutput"];

useTestServer();

registerShellRoute({
  path: "/p/:project",
  Component: function ImportedOutline() {
    const project = useProject();
    return <ImportedProjectNotice key={project.id} projectId={project.id} />;
  },
});

function reads(key = false, hasProject = false) {
  server.use(
    http.get(url("/api/me/credentials"), () =>
      HttpResponse.json(key ? [savedCredential] : []),
    ),
    http.get(url("/api/projects"), () =>
      HttpResponse.json(hasProject ? [project] : []),
    ),
    http.get(url("/api/model-presets"), () => HttpResponse.json([])),
    http.get(url(`/api/projects/${project.id}`), () =>
      HttpResponse.json(project),
    ),
  );
}

it("takes the token out of the address before the router starts", () => {
  const replaceState = vi.fn();
  const history = { state: { idx: 0 }, replaceState } as unknown as History;
  const location = new URL(
    `https://example.test/setup?source=start#token=${launchToken}`,
  ) as unknown as Location;
  expect(captureSetupToken(location, history).current).toBe(launchToken);
  expect(replaceState).toHaveBeenCalledWith(
    history.state,
    "",
    "/setup?source=start",
  );
  expect(
    captureSetupToken(
      new URL("https://example.test/projects#section") as unknown as Location,
      history,
    ).current,
  ).toBeUndefined();
  expect(replaceState).toHaveBeenCalledTimes(1);
});

it.each(["passed", "rejected", "failed"] as const)(
  "keeps a resumed key step open for a %s test outcome",
  async (outcome) => {
    mockSignedIn();
    reads();
    const row = {
      ...savedCredential,
      tier_models: {
        "text.fast": "sample-fast",
        "text.strong": "sample-strong",
      },
    };
    const testModel = vi.fn(() => {
      if (outcome === "rejected")
        return error(502, "ai.all_credentials_failed", "Service failure.", {
          errors: ["AuthFailed"],
        });
      if (outcome === "failed")
        return error(422, "ai.invalid_request", "Service failure.");
      return HttpResponse.json({
        action_id: row.id,
        call_id: row.id,
        cost_usd: null,
        stop_reason: "end",
        text: "OK",
        usage: null,
      } satisfies components["schemas"]["PlaygroundOutput"]);
    });
    server.use(
      http.post(url("/api/me/credentials"), () => {
        reads(true);
        return HttpResponse.json(row, { status: 201 });
      }),
      http.post(url("/api/playground/generate"), testModel),
    );
    await renderWithProviders({ path: "/setup" });
    const author = userEvent.setup();
    const provider = await screen.findByLabelText("Provider");
    expect(provider).toHaveFocus();
    await author.selectOptions(provider, "openai");
    await author.type(screen.getByLabelText("API key"), "invented-key-fixture");
    await author.type(screen.getByLabelText("Fast model"), "sample-fast");
    await author.type(screen.getByLabelText("Strong model"), "sample-strong");
    await author.click(screen.getByRole("button", { name: "Save and test" }));
    if (outcome === "passed") {
      await waitFor(() =>
        expect(screen.getAllByText(/Passed · Cost unknown/u)).toHaveLength(2),
      );
    } else {
      expect(
        await screen.findByText(
          outcome === "rejected"
            ? /Replace it before using models/u
            : /Neither tier passed/u,
        ),
      ).toBeVisible();
    }
    expect(testModel).toHaveBeenCalledTimes(outcome === "rejected" ? 1 : 2);
    expect(
      screen.queryByRole("button", { name: "Skip for now" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Add a model key" }),
    ).toBeVisible();
    expect(
      screen.queryByDisplayValue("invented-key-fixture"),
    ).not.toBeInTheDocument();
    await author.click(screen.getByRole("button", { name: "Next" }));
    expect(
      await screen.findByRole("heading", { name: "First project" }),
    ).toBeVisible();
    if (outcome !== "passed")
      expect(screen.getByText("Not ready")).toBeVisible();
  },
  20_000,
);

it("shows the shortcut page to a browser without a session", async () => {
  await renderWithProviders({ path: "/setup" });
  expect(
    await screen.findByRole("heading", {
      name: "Open Inkstage from its shortcut",
    }),
  ).toBeVisible();
  expect(screen.queryByLabelText("Email")).not.toBeInTheDocument();
  await accessible();
});

function firstRunExchange() {
  const key = "test-browser-session-key";
  const exchange = vi.fn(() => HttpResponse.json({ session_key: key }));
  server.use(
    http.post(url("/api/local/session"), exchange),
    http.get(url("/api/current-user"), ({ request }) =>
      request.headers.get("X-Inkstage-Session-Key") === key
        ? HttpResponse.json({ ...account, first_run: true })
        : error(401, "auth.authentication_required"),
    ),
  );
  return exchange;
}

it("exchanges the handoff once, chooses a language, skips the key and opens the first project", async () => {
  reads();
  const exchange = firstRunExchange();
  const locale = vi.fn(async ({ request }) => {
    expect(await request.json()).toEqual({ locale: "en" });
    return new HttpResponse(null, { status: 204 });
  });
  const complete = vi.fn(() => new HttpResponse(null, { status: 204 }));
  server.use(
    http.put(url("/api/local/settings/locale"), locale),
    http.post(url("/api/local/setup-complete"), complete),
    http.post(url("/api/projects"), () =>
      HttpResponse.json(project, { status: 201 }),
    ),
  );
  await renderWithProviders({
    path: "/",
    setupToken: { current: launchToken },
  });
  const author = userEvent.setup();
  await author.click(await screen.findByRole("radio", { name: "简体中文" }));
  await screen.findByRole("heading", { name: "欢迎来到墨台" });
  await author.click(screen.getByRole("radio", { name: "English" }));
  await screen.findByRole("heading", { name: "Welcome to Inkstage" });
  await author.click(screen.getByRole("button", { name: "Continue" }));
  await author.click(
    await screen.findByRole("button", { name: "Skip for now" }),
  );
  await author.type(await screen.findByLabelText("Project name"), project.name);
  await author.click(screen.getByRole("button", { name: "Create project" }));
  await waitFor(() => expect(complete).toHaveBeenCalledOnce());
  expect(exchange).toHaveBeenCalledOnce();
  expect(locale).toHaveBeenCalledOnce();
});

it("returns to the shortcut page when browser storage is unavailable", async () => {
  const exchange = firstRunExchange();
  const discard = vi.fn(({ request }: { request: Request }) => {
    expect(new URL(request.url).searchParams.get("lock")).toBe("false");
    expect(request.headers.get("X-Inkstage-Session-Key")).toBe(
      "test-browser-session-key",
    );
    return HttpResponse.json({ challenge: null });
  });
  server.use(http.delete(url("/api/local/session"), discard));
  localStorage.setItem("inkstage:session-key", "stale-key");
  const storage = vi
    .spyOn(Storage.prototype, "setItem")
    .mockImplementation(() => {
      throw new DOMException("Storage unavailable", "SecurityError");
    });
  try {
    await renderWithProviders({
      path: "/",
      setupToken: { current: launchToken },
    });
    await screen.findByRole("heading", {
      name: "Open Inkstage from its shortcut",
    });
    expect(exchange).toHaveBeenCalledOnce();
    expect(discard).toHaveBeenCalledOnce();
    expect(
      screen.queryByRole("radio", { name: "English" }),
    ).not.toBeInTheDocument();
  } finally {
    storage.mockRestore();
  }
});
