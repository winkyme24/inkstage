// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { I18nextProvider } from "react-i18next";
import { afterEach, expect, it, vi } from "vitest";
import type { components } from "../src/api/schema";
import { CredentialForm } from "../src/features/keys/public";
import { initializeI18n } from "../src/locales/i18n";

afterEach(cleanup);

it.each([false, true])(
  "applies late model suggestions while preserving an edited name (%s)",
  async (editFast) => {
    const language = await initializeI18n("en");
    const preset = {
      name: "Sample service",
      provider: "openai",
      base_url: null,
      tier_models: {
        "text.fast": "suggested-fast",
        "text.strong": "suggested-strong",
      },
      gaps: [],
    } satisfies components["schemas"]["ModelPreset"];
    const unused = vi.fn();
    const view = (presets: (typeof preset)[]) => (
      <I18nextProvider i18n={language}>
        <CredentialForm
          presentation="setup"
          presets={presets}
          presetsLoading={!presets.length}
          create={unused}
          update={unused}
          test={unused}
        />
      </I18nextProvider>
    );
    const mounted = render(view([]));
    await userEvent.selectOptions(screen.getByLabelText("Provider"), "openai");
    if (editFast)
      fireEvent.change(screen.getByLabelText("Fast model"), {
        target: { value: "author-model" },
      });
    mounted.rerender(view([preset]));
    expect(screen.getByLabelText("Provider")).toHaveDisplayValue(
      "Sample service",
    );
    expect(screen.getByLabelText("Fast model")).toHaveValue(
      editFast ? "author-model" : "suggested-fast",
    );
    expect(screen.getByLabelText("Strong model")).toHaveValue(
      "suggested-strong",
    );
  },
);

it("uses an opt-in first-run layout and keeps the secret out of the result", async () => {
  const preset = {
    name: "Sample gateway",
    provider: "openai_compatible",
    base_url: "https://models.example.test/v1",
    tier_models: { "text.fast": "sample-fast", "text.strong": "sample-strong" },
    gaps: ["Sample note supplied by the service."],
  } satisfies components["schemas"]["ModelPreset"];
  const row = {
    ...preset,
    id: "00000000-0000-4000-8000-000000000020",
    label: preset.name,
    created_at: "2026-01-01T00:00:00Z",
    status: "active",
    priority: 0,
    masked_key: "…demo",
    unreadable: false,
    cap_unreliable: false,
    unsettled_calls: 0,
    monthly_cap_usd: null,
    priced: {},
  } satisfies components["schemas"]["CredentialOutput"];
  const create = vi.fn(async () => row);
  const result = {
    action_id: row.id,
    call_id: row.id,
    cost_usd: null,
    stop_reason: "end",
    text: "OK",
    usage: null,
  } satisfies components["schemas"]["PlaygroundOutput"];
  const test = vi.fn(async () => result);
  const language = await initializeI18n("en");
  render(
    <I18nextProvider i18n={language}>
      <CredentialForm
        presentation="setup"
        presets={[preset]}
        create={create}
        update={create}
        test={test}
      />
    </I18nextProvider>,
  );
  const user = userEvent.setup();
  await user.selectOptions(screen.getByLabelText("Provider"), "preset:0");
  expect(screen.getByText(preset.gaps[0]!)).toBeVisible();
  expect(screen.getByLabelText("Base URL")).toHaveValue(preset.base_url);
  expect(screen.getByLabelText("Fast model")).toHaveValue("sample-fast");
  expect(screen.queryByLabelText("Priority")).not.toBeInTheDocument();
  await user.type(screen.getByLabelText("API key"), "invented-key-fixture");
  await user.click(screen.getByRole("button", { name: "Save and test" }));
  await waitFor(() =>
    expect(screen.getAllByText(/Cost unknown/u)).toHaveLength(2),
  );
  expect(create).toHaveBeenCalledWith(
    expect.objectContaining({ label: preset.name }),
  );
  expect(test.mock.calls).toHaveLength(2);
  expect(screen.getByLabelText("API key")).toHaveValue(row.masked_key);
  expect(
    screen.queryByDisplayValue("invented-key-fixture"),
  ).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Replace key" }));
  expect(screen.getByLabelText("API key")).toHaveFocus();
  expect(screen.getByLabelText("API key")).toHaveValue("");
}, 15_000);
