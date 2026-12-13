import { expect } from "@playwright/test";
import type { components } from "../src/api/schema";
import { test } from "./support/smoke";
import { enter, tabTo } from "./support/smoke-keyboard";

type Schema = components["schemas"];

test("reaches the author screens by keyboard and keeps focus through editing", async ({
  page,
}) => {
  test.setTimeout(150_000);
  const email = process.env.INKSTAGE_SMOKE_EMAIL;
  const password = process.env.INKSTAGE_SMOKE_PASSWORD;
  if (!email || !password) throw new Error("Smoke account unavailable.");
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.goto("/login");
  await tabTo(page, page.getByRole("textbox", { name: "Email" }));
  await page.keyboard.type(email);
  await tabTo(page, page.getByLabel("Password", { exact: true }));
  await page.keyboard.type(password);
  await enter(page, page.getByRole("button", { name: "Sign in" }));
  await expect(page).toHaveURL(/\/projects$/u);

  const created = await page.request.post("/api/projects", {
    data: { name: "The borrowed lantern", writing_language: "en" },
  });
  await expect(created).toBeOK();
  const project = (await created.json()) as Schema["ProjectOutput"];
  const path = `/p/${project.id}`;
  const api = `/api/projects/${project.id}`;
  const node = await page.request.post(`${api}/outline/nodes`, {
    data: { title: "A lantern at the door" },
  });
  await expect(node).toBeOK();
  for (const title of ["The light arrives", "The wind turns"]) {
    await expect(
      await page.request.post(`${api}/scenes`, {
        data: { title, placement: { placed: true } },
      }),
    ).toBeOK();
  }

  await page.reload();
  const link = (url: string) =>
    page.getByRole("banner").locator(`a[href="${url}"]`);
  await enter(
    page,
    page.getByRole("button", { name: project.name, exact: true }),
  );
  await tabTo(
    page,
    page.getByRole("treeitem", { name: /A lantern at the door/u }),
  );
  await page.keyboard.press("Home");
  await expect(
    page.getByRole("treeitem", { name: /A lantern at the door/u }),
  ).toBeFocused();
  await expect(
    page.getByRole("heading", { name: "A lantern at the door", exact: true }),
  ).toBeVisible();
  const outline = await page.getByRole("main").ariaSnapshot();
  expect(outline).toMatch(/tree [^\n]+[\s\S]+heading "A lantern at the door"/u);

  await page.setViewportSize({ width: 911, height: 512 });
  await enter(page, page.getByRole("button", { name: "Help", exact: true }));
  await expect(
    page.getByRole("heading", { name: "Help", exact: true }),
  ).toBeFocused();
  await expect(page.getByRole("tree")).toHaveCount(0);
  await enter(page, page.getByRole("button", { name: "Show the outline" }));
  await tabTo(
    page,
    page.getByRole("treeitem", { name: /A lantern at the door/u }),
  );
  await page.keyboard.press("Shift+Tab");
  await enter(page, page.getByRole("button", { name: "Hide the outline" }));
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(911);
  await page.setViewportSize({ width: 1920, height: 1080 });

  await enter(page, link(`${path}/settings`));
  const genre = page.getByRole("combobox", { name: "Genres" });
  async function saveSettings() {
    await expect(
      page.getByRole("button", { name: "Save settings", exact: true }),
    ).toBeEnabled();
    const response = page.waitForResponse(
      (entry) =>
        entry.request().method() === "PUT" &&
        new URL(entry.url()).pathname === `${api}/settings`,
      { timeout: 10_000 },
    );
    await page.keyboard.press("Control+s");
    expect((await response).ok()).toBe(true);
    await expect(
      page.getByRole("status").filter({ hasText: /^✓\s*Saved$/u }),
    ).toBeVisible();
  }
  await tabTo(page, genre);
  await page.keyboard.press("ArrowDown");
  await enter(page, page.getByRole("button", { name: "Add genre" }));
  await expect(genre).toBeFocused();
  await saveSettings();
  await enter(page, page.getByRole("button", { name: /^Remove /u }));
  await expect(genre).toBeFocused();
  await saveSettings();

  await enter(page, link(`${path}/scenes`));
  await enter(page, page.getByRole("button", { name: "Write", exact: true }));
  const workingDraft = page.getByRole("textbox", { name: "Working draft" });
  await expect(workingDraft).toBeFocused();
  await page.keyboard.type("The lantern flickers.");
  const draft = await page.getByRole("main").ariaSnapshot();
  expect(draft).toMatch(
    /heading "The light arrives"[\s\S]+textbox "Working draft"/u,
  );
  await page.keyboard.press("Control+s");
  await expect(
    page.getByRole("status").filter({ hasText: "Saved" }).first(),
  ).toBeVisible();
  const chooseDraft = { name: "Choose the working draft", exact: true };
  await enter(page, page.getByRole("button", chooseDraft));
  await enter(page, page.getByRole("dialog").getByRole("button", chooseDraft));
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await enter(
    page,
    page.getByRole("button", { name: "Version history", exact: true }),
  );
  await expect(
    page.getByRole("heading", { name: "Version history", exact: true }),
  ).toBeVisible();
  const clearChoice = { name: "Clear the choice", exact: true };
  await enter(page, page.getByRole("button", clearChoice));
  await enter(page, page.getByRole("dialog").getByRole("button", clearChoice));
  await expect(
    page.getByRole("heading", { name: "The light arrives", exact: true }),
  ).toBeFocused();
  await enter(page, page.getByRole("button", { name: /Back to plan/u }));
  await expect(
    page.getByRole("heading", { name: "The light arrives", exact: true }),
  ).toBeFocused();
  const notes = page.getByRole("textbox", { name: "Notes for this scene" });
  await tabTo(page, notes);
  await page.keyboard.type("Draft notes to discard.");
  await enter(
    page,
    page.getByRole("button", { name: "Discard changes", exact: true }),
  );
  await enter(
    page,
    page
      .getByRole("dialog")
      .getByRole("button", { name: "Discard changes", exact: true }),
  );
  await expect(notes).toBeFocused();

  const deleteScene = { name: "Delete scene", exact: true };
  await enter(page, page.getByRole("button", deleteScene));
  await enter(page, page.getByRole("dialog").getByRole("button", deleteScene));
  const putBack = page.getByRole("button", {
    name: "Put it back",
    exact: true,
  });
  await expect(putBack).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("heading", { name: "The light arrives", exact: true }),
  ).toBeFocused();

  const credential = await page.request.post("/api/me/credentials", {
    data: {
      provider: "anthropic",
      label: "Keyboard smoke fixture",
      key: "invented-key",
      priority: 100,
      tier_models: { "text.fast": "sample", "text.strong": "sample" },
    } satisfies Schema["CredentialCreate"],
  });
  await expect(credential).toBeOK();
  const credentialId = ((await credential.json()) as Schema["CredentialOutput"])
    .id;
  try {
    await page.reload();
    const approaches = page.getByRole("button", { name: "See approaches" });
    await enter(page, approaches);
    await enter(
      page,
      page.getByRole("button", { name: "Review what will be sent" }),
    );
    const send = page.getByRole("button", { name: "Send and start" });
    await expect(send).toBeEnabled();
    await tabTo(page, send);
    await page.keyboard.press("Escape");
    await expect(approaches).toBeFocused();
  } finally {
    await expect(
      await page.request.delete(`/api/me/credentials/${credentialId}`),
    ).toBeOK();
  }

  await enter(
    page,
    link(`${path}/settings/writing`).or(
      page.getByRole("link", { name: "Writing settings", exact: true }),
    ),
  );
  await expect(
    page.getByRole("heading", { name: "Writing settings", exact: true }),
  ).toBeVisible();
  await enter(page, link(`${path}/book`));
  await enter(page, page.getByRole("link", { name: /^Review and export/u }));
  await expect(page.getByRole("complementary")).toBeFocused();
  const book = await page.getByRole("main").ariaSnapshot();
  expect(book).toMatch(
    /region "Book"[\s\S]+complementary "Review and export"/u,
  );
  await enter(page, page.getByRole("button", { name: /^Plain text/u }));
  await expect(
    page.getByRole("dialog").getByRole("button", { name: "Cancel" }),
  ).toBeEnabled();
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("button", { name: /^Plain text/u }),
  ).toBeFocused();

  for (const [url, entry] of [
    [`${path}/cards`, /New card/u],
    [`${path}/ideas`, /^New idea/u],
    [`${path}/transfer`, /^Download project file/u],
    ["/me/keys", /^Add a model key/u],
  ] as const) {
    if (url.endsWith("/transfer") && !(await link(url).isVisible())) {
      await enter(
        page,
        page.getByRole("button", { name: "More", exact: true }),
      );
    }
    await enter(page, link(url));
    const control = page
      .getByRole("button", { name: entry })
      .or(page.getByRole("textbox", { name: entry }));
    await tabTo(page, control.first());
    if (url.endsWith("/cards")) {
      await page.keyboard.press("Enter");
      await tabTo(
        page,
        page.getByRole("textbox", { name: "Name", exact: true }),
      );
      await page.keyboard.type("A visitor with a lantern");
      await page.keyboard.press("Control+s");
      await expect(
        page.getByRole("heading", {
          name: "A visitor with a lantern",
          exact: true,
        }),
      ).toBeFocused();
    }
    if (url.endsWith("/ideas")) {
      await page.keyboard.type("The bell rings twice.");
      await page.keyboard.press("Enter");
      await enter(
        page,
        page.getByRole("button", { name: "Discard", exact: true }),
      );
      await expect(
        page.getByRole("region", { name: "Matching ideas" }),
      ).toBeFocused();
    }
  }
  await enter(page, link("/me/usage"));
  await tabTo(page, page.getByRole("button", { name: "Previous month" }));
  await enter(page, link("/me/account"));
  await expect(
    page.getByRole("heading", { name: "Account", exact: true }),
  ).toBeVisible();
  await enter(page, link("/projects"));
  await tabTo(
    page,
    page.getByRole("button", { name: project.name, exact: true }),
  );
});
