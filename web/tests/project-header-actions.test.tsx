// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { expect, it, vi } from "vitest";
import "../src/features/projects/projects.route";
import { projectPath } from "../src/shell/last-project";
import { registerProjectHeaderAction } from "../src/shell/navigation";
import { useProject } from "../src/shell/project-context";
import { registerShellRoute } from "../src/shell/routes";
import {
  error,
  mockProject,
  mockSignedIn,
  project,
  renderWithProviders,
  server,
  url,
  useTestServer,
} from "./support";

registerShellRoute({
  path: "/p/:project/sample",
  Component: () => <h1>Sample project page</h1>,
});
registerProjectHeaderAction({
  id: "second",
  order: 30,
  Component: () => <button type="button">Second action</button>,
});
registerProjectHeaderAction({
  id: "broken",
  order: 20,
  Component: () => {
    throw new Error("Test action failure");
  },
});
registerProjectHeaderAction({
  id: "first",
  order: 10,
  Component: function FirstAction() {
    const { name } = useProject();
    return <button type="button">First action for {name}</button>;
  },
});

useTestServer();

const screenPath = `${projectPath(project.id)}/sample`;

it("renders ordered actions with project context and isolates a broken action", async () => {
  mockProject();
  const onCaughtError = vi.fn();
  await renderWithProviders({ path: screenPath, onCaughtError });
  expect(
    await screen.findByRole("heading", { name: "Sample project page" }),
  ).toBeVisible();
  const banner = within(screen.getByRole("banner"));
  const first = banner.getByRole("button", {
    name: `First action for ${project.name}`,
  });
  const second = banner.getByRole("button", { name: "Second action" });
  expect(banner.getAllByRole("button", { name: /action/ })).toEqual([
    first,
    second,
  ]);
  expect(banner.getByRole("button", { name: "Lock Inkstage" })).toBeVisible();
  expect(onCaughtError).toHaveBeenCalledOnce();
});

it("hides actions while loading and after a project is found to be missing", async () => {
  mockSignedIn();
  let release = () => {};
  const pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  server.use(
    http.get(url(`/api/projects/${project.id}`), async () => {
      await pending;
      return error(404, "not_found", "Project not found");
    }),
  );
  await renderWithProviders({ path: screenPath });
  const banner = within(await screen.findByRole("banner"));
  expect(
    within(screen.getByRole("main")).getByRole("status"),
  ).toHaveTextContent("Loading");
  expect(banner.queryByRole("button", { name: /action/ })).toBeNull();
  release();
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Project not found",
  );
  expect(banner.queryByRole("button", { name: /action/ })).toBeNull();
});

it("hides project header actions on account pages", async () => {
  mockSignedIn();
  server.use(http.get(url("/api/projects"), () => HttpResponse.json([])));
  await renderWithProviders({ path: "/projects" });
  expect(
    await screen.findByRole("heading", { name: "Project list" }),
  ).toBeVisible();
  expect(
    within(screen.getByRole("banner")).queryByRole("button", {
      name: /action/,
    }),
  ).toBeNull();
});
