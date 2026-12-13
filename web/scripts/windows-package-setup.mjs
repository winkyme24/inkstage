import { readFileSync } from "node:fs";
import { chromium } from "@playwright/test";

const { url, email, password } = JSON.parse(readFileSync(0, "utf8"));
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
  await page.getByLabel(/^(Email|邮箱)$/u).fill(email);
  if (new URL(page.url()).hash) throw new Error("Setup fragment was retained");
  await page.getByLabel(/^(Display name|显示名称)$/u).fill("Sample");
  await page.getByLabel(/^(Password|密码)$/u).fill(password);
  const confirmation = page.getByLabel(/^(Confirm password|确认密码)$/u);
  await confirmation.fill(password);
  await confirmation.press("Enter");

  step = "skip the model key";
  await page.getByRole("button", { name: /^(Skip for now|先跳过)$/u }).click();

  step = "create the first project";
  const name = page.getByLabel(/^(Project name|项目名称)$/u);
  await name.fill("Sample project");
  await name.press("Enter");
  await page.waitForURL(/\/p\/[^/]+$/u);
  const account = await context.request.get(`${origin}/api/auth/me`);
  if (!account.ok() || outbound) throw new Error("Setup checks failed");
  const project = new URL(page.url()).pathname.split("/").at(-1);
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
