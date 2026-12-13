// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { focusManager } from "@tanstack/react-query";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, it, vi } from "vitest";
import type { components } from "../src/api/schema";
import "../src/features/keys/keys.route";
import {
  accessible,
  account,
  error,
  meta,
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
  unsettled_calls: 0,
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

it.each([
  {
    locale: "en",
    note: "The limit is checked only before each call starts. When several calls run at the same time, spending for the month may exceed the limit.",
    edit: "Edit Sample key",
    cap: "Monthly cap (USD)",
  },
  {
    locale: "zh-CN",
    note: "限额只在每次调用开始前检查。几次调用同时进行时，本月花费可能超过限额。",
    edit: "编辑「Sample key」",
    cap: "月限额",
  },
] as const)(
  "shows when the cap is checked in $locale",
  async ({ locale, note, edit, cap }) => {
    mockSignedIn({ ...account, locale });
    recordList([key]);
    presets();
    await renderWithProviders({ path: "/me/keys" });
    expect(await screen.findByText(note)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: edit }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText(cap)).toHaveAccessibleDescription(
      expect.stringContaining(note),
    );
  },
);

it("shows the date of the loaded official rates on the Model keys page", async () => {
  recordList([]);
  server.use(
    http.get(url("/api/meta"), () =>
      HttpResponse.json({ ...meta, official_prices_as_of: "2026-12-13" }),
    ),
  );
  await page();
  expect(
    await screen.findByText(
      "Estimates use official prices as of 2026-12-13. Very long prompts, Fast mode selected in your provider’s project, and regional endpoints can cost more. The provider’s bill is final.",
    ),
  ).toBeVisible();
});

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
  expect(screen.queryByText(/official prices/u)).not.toBeInTheDocument();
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

it.each(["rejected", "model", "passed", "proxy"] as const)(
  "saves and tests once with the %s outcome",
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
        if (body.model === "sample-fast" && failure !== "passed") {
          if (failure === "proxy")
            return error(
              502,
              "ai.proxy_connection_failed",
              "Check the outbound proxy.",
              {
                proxy_reached: false,
              },
            );
          return failure === "rejected"
            ? error(502, "ai.all_credentials_failed", "Generic failure.", {
                errors: ["AuthFailed"],
                proxy_reached: true,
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
          proxy_reached: true,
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
    if (failure === "passed") {
      await waitFor(() =>
        expect(dialog.getAllByText(/Passed · \$0\.001200/u)).toHaveLength(2),
      );
      expect(dialog.getAllByText(/The outbound proxy responded/u)).toHaveLength(
        2,
      );
      const done = dialog.getByRole("button", { name: "Done" });
      expect(done.className).toContain("primaryAction");
      expect(
        dialog.getByRole("button", { name: "Save and test" }).className,
      ).toContain("quietAction");
      await userEvent.click(done);
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(calls).toEqual(["save", "sample-fast", "sample-strong"]);
      return;
    }
    if (failure === "proxy") {
      expect(
        await dialog.findByText(/Check the outbound proxy/u),
      ).toBeVisible();
      expect(
        dialog.getByText(
          /Could not confirm that the outbound proxy responded/u,
        ),
      ).toBeVisible();
      expect(dialog.getByLabelText("API key")).not.toHaveAttribute(
        "aria-invalid",
        "true",
      );
      expect(dialog.getByLabelText("Fast tier")).not.toHaveAttribute(
        "aria-invalid",
        "true",
      );
      expect(calls).toEqual(["save", "sample-fast"]);
      return;
    }
    if (failure === "rejected") {
      expect(
        await dialog.findByText(/service rejected the key/u),
      ).toBeVisible();
      expect(dialog.getByText("Not tested")).toBeVisible();
      expect(dialog.getByLabelText("API key")).toHaveAttribute(
        "aria-invalid",
        "true",
      );
      expect(dialog.getByLabelText("API key")).toHaveAccessibleDescription(
        /service rejected the key/u,
      );
      expect(dialog.getByLabelText("Fast tier")).not.toHaveAttribute(
        "aria-invalid",
        "true",
      );
      expect(
        dialog.queryByRole("button", { name: "Save and test" }),
      ).not.toBeInTheDocument();
      expect(calls).toEqual(["save", "sample-fast"]);
    } else {
      expect(await dialog.findByText(/Passed · \$0\.001200/u)).toBeVisible();
      expect(dialog.getByText(/check the model name/iu)).toBeVisible();
      expect(dialog.getByLabelText("Fast tier")).toHaveAttribute(
        "aria-invalid",
        "true",
      );
      expect(calls).toEqual(["save", "sample-fast", "sample-strong"]);
    }
    expect(
      dialog.queryByDisplayValue("invented-sample-only"),
    ).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("invented-sample-only");
    expect(Object.values(localStorage)).not.toContain("invented-sample-only");
    await waitFor(() =>
      expect(
        dialog.getByRole("region", { name: "Model test results" }),
      ).toHaveFocus(),
    );
    if (failure === "model") {
      const fast = dialog.getByLabelText("Fast tier");
      await userEvent.clear(fast);
      await userEvent.type(fast, "different-model");
      expect(
        dialog.queryByText(/check the model name/iu),
      ).not.toBeInTheDocument();
      expect(dialog.getByText(/Passed ·/u)).toBeVisible();
    }
    await userEvent.click(dialog.getByRole("button", { name: "Replace key" }));
    expect(dialog.queryByText(/Not tested|Passed ·/u)).not.toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Replace key" })).toBeVisible();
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
  const discard = vi.spyOn(window, "confirm").mockReturnValue(true);
  await userEvent.keyboard("{Escape}");
  await waitFor(() => expect(edit).toHaveFocus());
  expect(discard).toHaveBeenCalledOnce();
  discard.mockRestore();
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
  expect(
    replacement.getAllByText(/still be used without prices/u),
  ).toHaveLength(1);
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

it("masks the text field, protects it on Escape, and stops after a closed test", async () => {
  recordList([]);
  presets();
  server.use(
    http.post(url(collection), () => HttpResponse.json(key, { status: 201 })),
  );
  let finish = () => {};
  const pending = new Promise<void>((resolve) => {
    finish = resolve;
  });
  let signal: AbortSignal | undefined;
  const generateCall = vi.fn(async ({ request }: { request: Request }) => {
    signal = request.signal;
    await pending;
    return HttpResponse.json({ cost_usd: "0.001200" });
  });
  server.use(http.post(url(generate), generateCall));
  await page();
  await userEvent.click(
    await screen.findByRole("button", { name: "Add a model key" }),
  );
  const dialog = within(await screen.findByRole("dialog"));
  await userEvent.selectOptions(dialog.getByLabelText("Provider preset"), "0");
  const input = dialog.getByLabelText("API key");
  expect(input).toHaveAttribute("type", "text");
  expect(input).toHaveAttribute("autocomplete", "off");
  await userEvent.type(input, "invented-key");
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
  await userEvent.keyboard("{Escape}");
  expect(confirm).toHaveBeenCalledOnce();
  expect(input).toHaveValue("invented-key");
  await userEvent.click(dialog.getByRole("button", { name: "Save and test" }));
  expect(await dialog.findByText(/Testing…/u)).toBeVisible();
  expect(
    dialog.getByRole("region", { name: "Model test results" }),
  ).toHaveFocus();
  expect(dialog.queryByDisplayValue("invented-key")).not.toBeInTheDocument();
  await waitFor(() => expect(generateCall).toHaveBeenCalledOnce());
  await userEvent.keyboard("{Escape}");
  await waitFor(() =>
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
  );
  expect(confirm).toHaveBeenCalledOnce();
  expect(signal?.aborted).toBe(true);
  finish();
  expect(generateCall).toHaveBeenCalledOnce();
  confirm.mockRestore();
});

it("keeps the remote cap and priority by sending only the changed name", async () => {
  recordList([key]);
  const updated = { ...key, monthly_cap_usd: "5.0", priority: 42 };
  const patch = vi.fn(async ({ request }: { request: Request }) => {
    expect(await request.json()).toEqual({ label: "Renamed" });
    return HttpResponse.json({ ...updated, label: "Renamed" });
  });
  server.use(http.patch(url(collection + "/:id"), patch));
  await page();
  await userEvent.click(
    await screen.findByRole("button", { name: "Edit Sample key" }),
  );
  const dialog = within(await screen.findByRole("dialog"));
  await userEvent.clear(dialog.getByLabelText("Name"));
  await userEvent.type(dialog.getByLabelText("Name"), "Renamed");
  recordList([updated]);
  await userEvent.click(dialog.getByRole("button", { name: "Save only" }));
  await waitFor(() =>
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
  );
  expect(patch).toHaveBeenCalledOnce();
});

it.each(["   ", "sample strong"])(
  "refuses the model name %j in its field",
  async (model) => {
    recordList([key]);
    const patch = vi.fn(() => HttpResponse.json(key));
    server.use(http.patch(url(collection + "/:id"), patch));
    await page();
    await userEvent.click(
      await screen.findByRole("button", { name: "Edit Sample key" }),
    );
    const dialog = within(await screen.findByRole("dialog"));
    const strong = dialog.getByLabelText("Strong tier");
    await userEvent.clear(strong);
    await userEvent.type(strong, model);
    await userEvent.click(dialog.getByRole("button", { name: "Save only" }));
    expect(
      dialog.getByText("Enter a model name with no spaces."),
    ).toBeVisible();
    expect(strong).toHaveFocus();
    expect(strong).toHaveAttribute("aria-invalid", "true");
    expect(patch).not.toHaveBeenCalled();
  },
);

it("keeps the key field open and explains a deletion from another window", async () => {
  recordList([{ ...key, unreadable: true }]);
  focusManager.setFocused(false);
  await page();
  await userEvent.click(
    await screen.findByRole("button", { name: "Replace key for Sample key" }),
  );
  const dialog = within(await screen.findByRole("dialog"));
  const input = dialog.getByLabelText("API key");
  await userEvent.type(input, "invented-key");
  recordList([]);
  focusManager.setFocused(true);
  expect(
    await dialog.findByText(/may have been deleted in another window/u),
  ).toBeVisible();
  expect(input).toHaveValue("invented-key");
  expect(dialog.getByRole("button", { name: "Save and test" })).toBeDisabled();
  focusManager.setFocused(undefined);
});
