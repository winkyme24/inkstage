// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { screen, waitFor, within } from "@testing-library/react";
import { File as NodeFile } from "node:buffer";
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
  meta,
  mockSignedIn,
  project,
  renderWithProviders,
  server,
  url,
  useTestServer,
} from "./support";

const launchToken = "invented-launch-token-for-tests";
const password = "invented-password";
const setupUrl = "/api/setup";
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

function freshMeta() {
  server.use(
    http.get(url("/api/meta"), () =>
      HttpResponse.json({ ...meta, setup_required: true }),
    ),
  );
}

async function fillAccount() {
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText("Email"), "sample@example.test");
  await user.type(screen.getByLabelText("Display name"), "Sample author");
  await user.type(screen.getByLabelText("Password", { exact: true }), password);
  await user.type(screen.getByLabelText("Confirm password"), password);
  return user;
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
      new URL(
        "https://example.test/projects#token=ignored",
      ) as unknown as Location,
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

it("offers launcher and command-line recovery when the address has no token", async () => {
  freshMeta();
  await renderWithProviders({ path: "/setup" });
  expect(await screen.findByText(/create-admin/u)).toBeVisible();
  expect(screen.queryByLabelText("Email")).not.toBeInTheDocument();
  await accessible();
});

it("shows an account field error without repeating the general validation error", async () => {
  freshMeta();
  server.use(
    http.post(url(setupUrl), () =>
      error(422, "validation_failed", "Invalid request.", {
        errors: [{ field: "body.email", type: "too_long" }],
      }),
    ),
  );
  await renderWithProviders({
    path: "/setup",
    setupToken: { current: launchToken },
  });
  const author = await fillAccount();
  await author.click(screen.getByRole("button", { name: "Next" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Enter fewer characters.",
  );
  expect(screen.queryByText("Invalid request.")).not.toBeInTheDocument();
});

it("keeps the email and name on an expired link and clears the password", async () => {
  freshMeta();
  const token = { current: launchToken as string | undefined };
  server.use(
    http.post(url(setupUrl), () =>
      error(
        403,
        "setup.token_expired",
        "Open the setup page again from Inkstage.",
      ),
    ),
  );
  await renderWithProviders({ path: "/setup", setupToken: token });
  const author = await fillAccount();
  await author.click(screen.getByRole("button", { name: "Next" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Open the setup page again from Inkstage.",
  );
  expect(screen.getByLabelText("Email")).toHaveValue("sample@example.test");
  expect(screen.getByLabelText("Display name")).toHaveValue("Sample author");
  expect(screen.getByLabelText("Password", { exact: true })).toHaveValue("");
  expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  expect(token.current).toBeUndefined();
});

it.each([
  {
    locale: "en",
    next: "Next",
    heading: "Sign in",
    message:
      "Your account is already set up. Sign in with the email address and password you just entered.",
  },
  {
    locale: "zh-CN",
    next: "下一步",
    heading: "登录",
    message: "账号已经创建，请用刚才填写的邮箱和密码登录。",
  },
] as const)(
  "explains in $locale when another browser created the account",
  async ({ locale, next, heading, message }) => {
    const load = vi
      .fn(() => HttpResponse.json({ ...meta, setup_required: false }))
      .mockReturnValueOnce(
        HttpResponse.json({ ...meta, setup_required: true }),
      );
    server.use(
      http.get(url("/api/meta"), load),
      http.post(url(setupUrl), () => error(404, "not_found")),
    );
    await renderWithProviders({
      path: "/setup",
      setupToken: { current: launchToken },
    });
    const author = await fillAccount();
    if (locale === "zh-CN")
      await author.selectOptions(
        screen.getByLabelText("Interface language"),
        locale,
      );
    await author.click(screen.getByRole("button", { name: next }));
    expect(await screen.findByRole("heading", { name: heading })).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent(message);
    expect(load).toHaveBeenCalledTimes(2);
  },
);

it("continues setup when a lost response already established this browser's session", async () => {
  freshMeta();
  reads();
  const submit = vi
    .fn()
    .mockImplementationOnce(() => {
      mockSignedIn();
      server.use(
        http.get(url("/api/meta"), () =>
          HttpResponse.json({ ...meta, setup_required: false }),
        ),
      );
      return HttpResponse.error();
    })
    .mockImplementationOnce(() => error(404, "not_found"));
  server.use(http.post(url(setupUrl), submit));
  await renderWithProviders({
    path: "/setup",
    setupToken: { current: launchToken },
  });
  const author = await fillAccount();
  const next = screen.getByRole("button", { name: "Next" });
  await author.click(next);
  expect(await screen.findByRole("alert")).toBeVisible();
  await author.click(next);
  expect(
    await screen.findByRole("heading", { name: "Add a model key" }),
  ).toBeVisible();
  expect(submit).toHaveBeenCalledTimes(2);
});

it("creates the account once, skips the model key, and opens the created project's outline", async () => {
  freshMeta();
  reads();
  const submit = vi.fn(async ({ request }: { request: Request }) => {
    const body = (await request.json()) as components["schemas"]["SetupInput"];
    expect(body).toMatchObject({
      token: launchToken,
      email: "sample@example.test",
      locale: "en",
      password,
    });
    return HttpResponse.json(account, { status: 201 });
  });
  const create = vi.fn(async ({ request }: { request: Request }) => {
    expect(await request.json()).toEqual({
      name: "River Observatory",
      writing_language: "ja",
    });
    return HttpResponse.json(project, { status: 201 });
  });
  server.use(
    http.post(url(setupUrl), submit),
    http.post(url("/api/projects"), create),
  );
  const token = { current: launchToken as string | undefined };
  await renderWithProviders({ path: "/", setupToken: token });
  const author = await fillAccount();
  await author.click(screen.getByRole("button", { name: "Next" }));
  expect(
    await screen.findByRole("heading", { name: "Add a model key" }),
  ).toBeVisible();
  expect(token.current).toBeUndefined();
  await author.click(screen.getByRole("button", { name: "Skip for now" }));
  expect(
    await screen.findByRole("heading", { name: "First project" }),
  ).toBeVisible();
  expect(screen.getByText("Skipped", { exact: true })).toBeVisible();
  await author.type(screen.getByLabelText("Project name"), "River Observatory");
  await author.selectOptions(screen.getByLabelText("Writing language"), "ja");
  await author.click(screen.getByRole("button", { name: "Create project" }));
  expect(await screen.findByText(project.name)).toBeVisible();
  expect(submit).toHaveBeenCalledTimes(1);
  expect(create).toHaveBeenCalledTimes(1);
});

it("lets an existing account dismiss the offer and resume project setup without creating another account", async () => {
  mockSignedIn();
  reads(true);
  const submit = vi.fn(() => error(409, "invalid_request"));
  server.use(http.post(url(setupUrl), submit));
  const author = userEvent.setup();
  const opened = await renderWithProviders({ path: "/projects" });
  expect(
    await screen.findByRole("link", { name: "Continue first-run setup" }),
  ).toBeVisible();
  await author.click(screen.getByRole("button", { name: "Dismiss" }));
  expect(
    screen.queryByRole("link", { name: "Continue first-run setup" }),
  ).not.toBeInTheDocument();
  opened.unmount();
  await renderWithProviders({ path: "/setup" });
  expect(
    await screen.findByRole("heading", { name: "First project" }),
  ).toBeVisible();
  await author.click(
    await screen.findByRole("button", { name: "Import project file" }),
  );
  const dialog = within(screen.getByRole("dialog"));
  const bundle = {
    outline_nodes: [{ id: "sample-node", title: "Sample node" }],
  };
  const importRequest = vi
    .fn(async ({ request }: { request: Request }) => {
      expect(await request.json()).toEqual(bundle);
      return HttpResponse.json(
        {
          project_id: project.id,
          counts: {},
          dropped_references: [
            {
              record: "sample-node",
              field: "entity_ids.0",
              target: "missing-card",
            },
          ],
        } satisfies components["schemas"]["ImportResult"],
        { status: 201 },
      );
    })
    .mockResolvedValueOnce(error(422, "validation_failed", "Invalid request."));
  server.use(http.post(url("/api/projects/import"), importRequest));
  await author.upload(
    dialog.getByLabelText("Project file"),
    new NodeFile([JSON.stringify(bundle)], "sample.json", {
      type: "application/json",
    }) as unknown as File,
  );
  await author.click(
    dialog.getByRole("button", { name: "Import project file" }),
  );
  expect(
    await dialog.findByText(/not a valid Inkstage project file/u),
  ).toBeVisible();
  expect(dialog.queryByText("Invalid request.")).not.toBeInTheDocument();
  await author.click(
    dialog.getByRole("button", { name: "Import project file" }),
  );
  expect(await screen.findByText(project.name)).toBeVisible();
  expect(
    await screen.findByText("Card 1 linked to “Sample node” is missing."),
  ).toBeVisible();
  expect(importRequest).toHaveBeenCalledTimes(2);
  expect(submit).not.toHaveBeenCalled();
});
