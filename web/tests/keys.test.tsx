// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, it, vi } from "vitest";
import type { components } from "../src/api/schema";
import "../src/features/keys/keys.route";
import {
  accessible,
  error,
  mockSignedIn,
  renderWithProviders,
  server,
  url,
  useTestServer,
} from "./support";

type Schema = components["schemas"];
const collection = "/api/me/credentials";
const generate = "/api/playground/generate";
const key = {
  id: "00000000-0000-4000-8000-000000000009",
  provider: "openai",
  label: "Sample key",
  base_url: null,
  masked_key: "…demo",
  tier_models: { "text.fast": "sample-fast", "text.strong": "sample-strong" },
  priority: 0,
  monthly_cap_usd: "0.012300",
  status: "active",
  created_at: "2025-01-01T00:00:00Z",
  unreadable: false,
  priced: { "text.fast": true, "text.strong": false },
  cap_unreliable: false,
} satisfies Schema["CredentialOutput"];

const preset = {
  name: "Sample preset",
  provider: "openai",
  tier_models: key.tier_models,
  gaps: ["Preset note from the server."],
} satisfies Schema["ModelPreset"];

function recordList(rows: Schema["CredentialOutput"][]) {
  server.use(http.get(url(collection), () => HttpResponse.json(rows)));
}

function presets() {
  server.use(
    http.get(url("/api/model-presets"), () => HttpResponse.json([preset])),
  );
}

async function page() {
  mockSignedIn();
  return renderWithProviders({ path: "/me/keys" });
}

useTestServer();

it("keeps the list framed while loading and shows an accessible empty state", async () => {
  let finish = () => {};
  const gate = new Promise<void>((resolve) => {
    finish = resolve;
  });
  server.use(
    http.get(url(collection), async () => {
      await gate;
      return HttpResponse.json([]);
    }),
  );
  await page();
  expect(
    await screen.findByRole("heading", { name: "Model keys" }),
  ).toBeVisible();
  expect(screen.getByRole("status", { name: "Loading…" })).toBeVisible();
  finish();
  expect(await screen.findByText("No model keys yet")).toBeVisible();
  await accessible();
});

it("shows a load error and lets the author retry the region", async () => {
  const load = vi
    .fn()
    .mockReturnValueOnce(
      error(500, "internal_error", "Could not load the keys."),
    )
    .mockReturnValue(HttpResponse.json<Schema["CredentialOutput"][]>([key]));
  server.use(http.get(url(collection), load));
  await page();
  expect(await screen.findByText("Could not load the keys.")).toBeVisible();
  await accessible();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText(key.label)).toBeVisible();
  expect(load).toHaveBeenCalledTimes(2);
});

it.each(["rejected", "model"] as const)(
  "saves first and handles a %s failure without repeating it",
  async (failure) => {
    recordList([]);
    presets();
    const calls: string[] = [];
    server.use(
      http.post(url(collection), async ({ request }) => {
        const body = (await request.json()) as Schema["CredentialCreate"];
        expect(body).toMatchObject({
          key: "invented-sample-only",
          tier_models: key.tier_models,
        });
        calls.push("save");
        recordList([key]);
        return HttpResponse.json(key, { status: 201 });
      }),
      http.post(url(generate), async ({ request }) => {
        const body = (await request.json()) as Schema["PlaygroundInput"];
        expect(body.credential_id).toBe(key.id);
        expect(body).not.toHaveProperty("key");
        calls.push(body.model!);
        if (body.model === "sample-fast") {
          return failure === "rejected"
            ? error(502, "ai.all_credentials_failed", "Generic failure.", {
                errors: ["AuthFailed"],
              })
            : error(422, "ai.invalid_request", "Generic invalid request.");
        }
        const result = {
          action_id: key.id,
          call_id: key.id,
          cost_usd: "0.001200",
          stop_reason: "end",
          text: "OK",
          usage: null,
        } satisfies Schema["PlaygroundOutput"];
        return HttpResponse.json(result);
      }),
    );
    await page();
    await userEvent.click(
      await screen.findByRole("button", { name: "Add a model key" }),
    );
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.selectOptions(
      dialog.getByLabelText("Provider preset"),
      "0",
    );
    expect(dialog.getByText(preset.gaps[0]!)).toBeVisible();
    await userEvent.type(
      dialog.getByLabelText("API key"),
      "invented-sample-only",
    );
    await userEvent.click(
      dialog.getByRole("button", { name: "Save and test" }),
    );
    if (failure === "rejected") {
      expect(
        await dialog.findByText(/service rejected the key/u),
      ).toBeVisible();
      expect(dialog.getByText("Not tested")).toBeVisible();
      expect(
        dialog.queryByRole("button", { name: "Save and test" }),
      ).not.toBeInTheDocument();
      expect(calls).toEqual(["save", "sample-fast"]);
    } else {
      expect(await dialog.findByText(/Passed · \$0\.001200/u)).toBeVisible();
      expect(dialog.getByText(/check the model name/iu)).toBeVisible();
      expect(calls).toEqual(["save", "sample-fast", "sample-strong"]);
    }
    expect(
      dialog.queryByDisplayValue("invented-sample-only"),
    ).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("invented-sample-only");
    expect(Object.values(localStorage)).not.toContain("invented-sample-only");
    await accessible();
  },
);

it("keeps errors inside the dialog and vetoes Enter during IME composition", async () => {
  recordList([key]);
  const save = vi.fn(() =>
    error(409, "credentials.duplicate_label", "This name is already taken."),
  );
  server.use(http.patch(url(collection + "/:id"), save));
  await page();
  const edit = await screen.findByRole("button", { name: "Edit Sample key" });
  await userEvent.click(edit);
  const dialog = within(await screen.findByRole("dialog"));
  const label = dialog.getByLabelText("Name");
  await userEvent.clear(label);
  await userEvent.type(label, "样例");
  fireEvent.compositionStart(label);
  const saveButton = dialog.getByRole("button", { name: "Save only" });
  fireEvent.submit(saveButton.closest("form")!);
  expect(save).not.toHaveBeenCalled();
  fireEvent.compositionEnd(label);
  await userEvent.click(saveButton);
  expect(await dialog.findByRole("alert")).toHaveTextContent(
    "This name is already taken.",
  );
  expect(label).toHaveValue("样例");
  await accessible();
  await userEvent.keyboard("{Escape}");
  await waitFor(() => expect(edit).toHaveFocus());
});

it("shows readability and distinct cap warnings, and handles failed deletion in place", async () => {
  recordList([
    {
      ...key,
      unreadable: true,
      cap_unreliable: true,
      tier_models: { "text.fast": "sample-fast" },
      priced: {},
    },
  ]);
  server.use(
    http.delete(url(collection + "/:id"), () =>
      error(500, "internal_error", "Deletion could not be confirmed."),
    ),
  );
  await page();
  expect(await screen.findByText("Can no longer be read")).toBeVisible();
  expect(screen.getByText(/cap may be reached later/u)).toBeVisible();
  await userEvent.click(
    screen.getByRole("button", { name: "Replace key for Sample key" }),
  );
  const replacement = within(await screen.findByRole("dialog"));
  expect(replacement.getByLabelText("API key")).toHaveValue("");
  expect(replacement.getByText(/No model set/u)).toBeVisible();
  expect(replacement.getAllByText(/limit cannot work/u)).toHaveLength(1);
  await userEvent.keyboard("{Escape}");
  await userEvent.click(
    screen.getByRole("button", { name: "Delete Sample key" }),
  );
  const dialog = within(await screen.findByRole("dialog"));
  expect(dialog.getByText(/Database backups/u)).toBeVisible();
  await userEvent.click(
    dialog.getByRole("button", { name: "Delete Sample key" }),
  );
  expect(await dialog.findByRole("alert")).toHaveTextContent(
    "Deletion could not be confirmed.",
  );
});
