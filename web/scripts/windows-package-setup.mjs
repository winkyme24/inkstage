import { readFileSync } from "node:fs";
import { chromium } from "@playwright/test";

const { url, ownerOnly } = JSON.parse(readFileSync(0, "utf8"));
const origin = new URL(url).origin;
let step = "open Chromium";
const browser = await chromium.launch({
  args: ["--proxy-server=http://127.0.0.1:1", "--proxy-bypass-list=127.0.0.1"],
});
try {
  const context = await browser.newContext({
    locale: "en-US",
    serviceWorkers: "block",
  });
  let outbound = false;
  await context.route("**/*", (route) => {
    if (new URL(route.request().url()).origin === origin)
      return route.continue();
    outbound = true;
    return route.abort();
  });
  const page = await context.newPage();
  page.setDefaultTimeout(20_000);

  step = "create the owner from the launcher URL";
  await page.goto(url);
  await page.getByRole("radio", { name: "English" }).check();
  await page.getByRole("heading", { name: "Welcome to Inkstage" }).waitFor();
  if (new URL(page.url()).hash) throw new Error("Setup fragment was retained");
  await page.getByRole("button", { name: /^(Continue|继续)$/u }).click();

  step = "reach the model-key step";
  const skip = page.getByRole("button", { name: /^(Skip for now|先跳过)$/u });
  await skip.waitFor();
  let project = null;
  if (!ownerOnly) {
    await skip.click();
    step = "fill the first project form";
    const name = page.getByLabel(/^(Project name|项目名称)$/u);
    await name.fill("Sample project");
    step = "submit the first project form";
    const created = page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === "/api/projects" &&
        response.request().method() === "POST",
    );
    await name.press("Enter");
    const response = await created;
    if (response.status() !== 201) {
      console.error(`Project creation returned HTTP ${response.status()}`);
      throw new Error("Project creation failed");
    }
    project = (await response.json()).id;
    step = "open the first project";
    await page.waitForURL(`${origin}/p/${project}`);
  }
  const key = await page.evaluate(() =>
    localStorage.getItem("inkstage:session-key"),
  );
  const account = await context.request.get(`${origin}/api/current-user`, {
    headers: { "X-Inkstage-Session-Key": key },
  });
  if (!account.ok() || outbound) throw new Error("Setup checks failed");
  process.stdout.write(
    JSON.stringify({ id: (await account.json()).id, project }),
  );
} catch {
  // Browser diagnostics can include the temporary setup address and form contents.
  console.error(`Windows package browser test failed at step: ${step}`);
  process.exitCode = 1;
} finally {
  await browser.close();
}
