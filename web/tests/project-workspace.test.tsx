// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { render, screen } from "@testing-library/react";
import { I18nextProvider } from "react-i18next";
import { expect, it } from "vitest";
import { initializeI18n } from "../src/locales/i18n";
import { ProjectPage } from "../src/shared/ScreenLayout";

it("lets workspace content own the heading while keeping its sidebar and the default heading", async () => {
  const language = await initializeI18n("en");
  render(
    <I18nextProvider i18n={language}>
      <ProjectPage title="Standard title">Content</ProjectPage>
      <ProjectPage
        workspace
        title="Fallback title"
        sidebar={<p>Outline tree</p>}
      >
        <h1>Workspace title</h1>
      </ProjectPage>
    </I18nextProvider>,
  );
  expect(screen.getByRole("heading", { name: "Standard title" })).toBeVisible();
  expect(
    screen.getByRole("heading", { name: "Workspace title" }),
  ).toBeVisible();
  expect(screen.queryByRole("heading", { name: "Fallback title" })).toBeNull();
  expect(screen.getByText("Outline tree")).toBeVisible();
});
