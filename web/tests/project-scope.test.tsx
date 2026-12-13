// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { QueryClient, useQueryClient } from "@tanstack/react-query";
import { configure, fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { expect, it, vi } from "vitest";
import { axe } from "vitest-axe";
import { ApiError } from "../src/api/errors";
import { keys } from "../src/api/keys";
import { useApi } from "../src/shell/api-context";
import { lastOpenedProject, projectPath } from "../src/shell/last-project";
import { useNotify } from "../src/shell/notifications";
import { useProject } from "../src/shell/project-context";
import type { Project } from "../src/shell/project-context";
import { registerShellRoute } from "../src/shell/routes";
import { useSignedInUser } from "../src/shell/user-context";
import {
  account,
  error,
  mockSignedIn,
  renderWithProviders,
  server,
  url,
  useTestServer,
} from "./support";

const project = {
  id: "00000000-0000-4000-8000-000000000003",
  name: "Sample project",
  writing_language: "en",
  created_at: "2025-01-01T00:00:00Z",
  updated_at: "2025-01-01T00:00:00Z",
} satisfies Project;
const root = projectPath(project.id);
const projectUrl = url(`/api/projects/${project.id}`);
const renamed = { ...project, name: "Renamed project" };
const undo = vi.fn<() => Promise<void>>();

function Cards() {
  const { id } = useProject();
  const navigate = useNavigate();
  const { card } = useParams();
  const [note, setNote] = useState("");
  return (
    <>
      <h1>{card ? "Selected card" : "Cards"}</h1>
      <label>
        Card note{" "}
        <input value={note} onChange={(event) => setNote(event.target.value)} />
      </label>
      <button
        type="button"
        onClick={() => void navigate(`${projectPath(id)}/cards/sample`)}
      >
        Open card
      </button>
      <Link to={`${projectPath(id)}/settings`}>Settings</Link>
    </>
  );
}

function Settings() {
  const project = useProject();
  const user = useSignedInUser();
  const api = useApi();
  const cache = useQueryClient();
  const notify = useNotify();
  const [failure, setFailure] = useState<ApiError>();

  async function rename() {
    try {
      await api.PATCH("/api/projects/{identifier}", {
        params: { path: { identifier: project.id } },
        body: { name: renamed.name },
      });
      await cache.invalidateQueries({ queryKey: keys.project(project.id) });
      notify.saved();
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      setFailure(error);
    }
  }

  return (
    <>
      <h1>Settings</h1>
      <p>{user.display_name}</p>
      <button type="button" onClick={() => void rename()}>
        Rename
      </button>
      {failure && <p role="alert">{failure.message}</p>}
      <button type="button" onClick={() => notify.adopted(undo)}>
        Adopt
      </button>
      <button type="button" onClick={() => notify.couldNotSave()}>
        Fail save
      </button>
    </>
  );
}

function BrokenCard(): never {
  throw new Error("Test render failure");
}

registerShellRoute({ path: "/p/:project", Component: Cards });
registerShellRoute({ path: "/p/:project/cards/:card?", Component: Cards });
registerShellRoute({ path: "/p/:project/settings", Component: Settings });
registerShellRoute({ path: "/p/:project/broken/:card", Component: BrokenCard });

function mockProject() {
  mockSignedIn();
  const load = vi.fn(() => HttpResponse.json<Project>(project));
  server.use(http.get(projectUrl, load));
  return load;
}

async function accessible() {
  expect(
    (
      await axe(document.body, {
        rules: { "color-contrast": { enabled: false } },
      })
    ).violations,
  ).toEqual([]);
}

useTestServer();
configure({ asyncUtilTimeout: 5000 });
vi.setConfig({ testTimeout: 15_000 });

it("keeps text and keyboard focus when opening a card from the list, then moves focus for a different screen", async () => {
  const load = mockProject();
  await renderWithProviders({ path: `${root}/cards` });
  const note = await screen.findByRole("textbox", { name: "Card note" });
  fireEvent.change(note, { target: { value: "Sample draft" } });
  const open = screen.getByRole("button", { name: "Open card" });
  await userEvent.click(open);

  expect(
    await screen.findByRole("heading", { name: "Selected card" }),
  ).toBeVisible();
  expect(screen.getByRole("textbox", { name: "Card note" })).toBe(note);
  expect(note).toHaveValue("Sample draft");
  expect(open).toHaveFocus();
  expect(screen.getByRole("banner")).toHaveTextContent(project.name);

  await userEvent.click(screen.getByRole("link", { name: "Settings" }));
  expect(
    await screen.findByRole("heading", { name: "Settings" }),
  ).toBeVisible();
  expect(screen.getByRole("main")).toHaveFocus();
  expect(screen.getByText(account.display_name)).toBeVisible();
  expect(load).toHaveBeenCalledOnce();
  expect(lastOpenedProject(account.id)).toBe(project.id);
  await accessible();
});

it("clears a failed screen boundary when the registered pattern changes", async () => {
  mockProject();
  function MoveToSettings() {
    return <Link to={`${root}/settings`}>Leave broken screen</Link>;
  }
  const onCaughtError = vi.fn();
  await renderWithProviders({
    path: `${root}/broken/sample`,
    probe: <MoveToSettings />,
    onCaughtError,
  });
  expect(await screen.findByRole("alert")).toBeVisible();
  expect(onCaughtError).toHaveBeenCalled();
  await userEvent.click(
    screen.getByRole("link", { name: "Leave broken screen" }),
  );
  expect(
    await screen.findByRole("heading", { name: "Settings" }),
  ).toBeVisible();
  expect(screen.getByRole("main")).toHaveFocus();
});

it("starts with an in-place loading state and retries a project load", async () => {
  mockSignedIn();
  let release = () => {};
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  server.use(
    http.get(projectUrl, async () => {
      await gate;
      return error(500, "internal_error", "Project load failed");
    }),
  );
  await renderWithProviders({ path: `${root}/settings` });
  await screen.findByRole("banner");
  const main = screen.getByRole("main");
  expect(within(main).getByRole("status")).toHaveTextContent("Loading");
  release();
  expect(await within(main).findByRole("alert")).toHaveTextContent(
    "Project load failed",
  );
  expect(screen.getAllByText("Project load failed")).toHaveLength(1);

  mockProject();
  await userEvent.click(
    within(main).getByRole("button", { name: "Try again" }),
  );
  expect(
    await within(main).findByRole("heading", { name: "Settings" }),
  ).toBeVisible();
});

it("resumes the last project for the same account and forgets it if it is missing", async () => {
  mockProject();
  const first = await renderWithProviders({ path: root });
  await screen.findByRole("heading", { name: "Cards" });
  first.unmount();

  server.use(
    http.get(projectUrl, () => error(404, "not_found", "Project not found")),
  );
  await renderWithProviders({ path: "/" });
  await screen.findByRole("banner");
  const main = screen.getByRole("main");
  expect(await within(main).findByRole("alert")).toHaveTextContent(
    "Project not found",
  );
  expect(within(main).getByRole("link", { name: "Projects" })).toHaveAttribute(
    "href",
    "/projects",
  );
  expect(within(main).queryByRole("button", { name: "Try again" })).toBeNull();
  expect(lastOpenedProject(account.id)).toBeNull();
  await accessible();
});

it("keeps the remembered project separate when a different account signs in", async () => {
  mockProject();
  const first = await renderWithProviders({ path: root });
  await screen.findByRole("heading", { name: "Cards" });
  first.unmount();
  mockSignedIn({ ...account, id: "00000000-0000-4000-8000-000000000004" });
  await renderWithProviders({ path: "/" });
  expect(
    await screen.findByRole("heading", { name: "Projects" }),
  ).toBeVisible();
});

it("refreshes the heading label from the project query and announces the save", async () => {
  mockProject();
  server.use(
    http.patch(projectUrl, () => {
      server.use(
        http.get(projectUrl, () => HttpResponse.json<Project>(renamed)),
      );
      return HttpResponse.json<Project>(renamed);
    }),
  );
  await renderWithProviders({ path: `${root}/settings` });
  await userEvent.click(await screen.findByRole("button", { name: "Rename" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Saved");
  expect(screen.getByRole("banner")).toHaveTextContent(renamed.name);
  await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
  expect(screen.queryByRole("status")).toBeNull();
  expect(screen.getByRole("main")).toHaveFocus();
});

it("allows undo once and reports failed undo without a second notification", async () => {
  mockProject();
  undo.mockRejectedValueOnce(new ApiError(500, "unexpected", "Undo failed"));
  await renderWithProviders({ path: `${root}/settings` });
  await userEvent.click(await screen.findByRole("button", { name: "Adopt" }));
  expect(screen.getByRole("status")).toHaveTextContent("Adopted");
  await userEvent.click(screen.getByRole("button", { name: "Undo" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Undo failed");
  expect(undo).toHaveBeenCalledOnce();
  expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  expect(screen.getAllByText("Undo failed")).toHaveLength(1);
  await userEvent.click(screen.getByRole("button", { name: "Fail save" }));
  expect(screen.getByRole("alert")).toHaveTextContent("Could not save");
});

it("leaves a malformed write response beside the save control", async () => {
  mockProject();
  server.use(
    http.patch(projectUrl, () =>
      HttpResponse.json(null, { headers: { "content-length": "0" } }),
    ),
  );
  await renderWithProviders({ path: `${root}/settings` });
  await userEvent.click(await screen.findByRole("button", { name: "Rename" }));
  const main = screen.getByRole("main");
  const failure = await within(main).findByRole("alert");
  expect(failure).toHaveTextContent(/couldn't confirm the result/iu);
  expect(screen.getAllByText(failure.textContent!)).toHaveLength(1);
  expect(
    screen.queryByRole("complementary", { name: "Notification" }),
  ).toBeNull();
});

it("invalidates all keys for one project without invalidating the project list or another project's data", async () => {
  const cache = new QueryClient();
  const details = keys.project(project.id);
  const cards = keys.projectData(project.id, "cards", "sample");
  const other = keys.projectData("other", "cards");
  cache.setQueryData(details, project);
  cache.setQueryData(cards, []);
  cache.setQueryData(other, []);
  cache.setQueryData(keys.projects, [project]);

  await cache.invalidateQueries({ queryKey: keys.projectScope(project.id) });
  expect(cache.getQueryState(details)?.isInvalidated).toBe(true);
  expect(cache.getQueryState(cards)?.isInvalidated).toBe(true);
  expect(cache.getQueryState(other)?.isInvalidated).toBe(false);
  expect(cache.getQueryState(keys.projects)?.isInvalidated).toBe(false);
});
