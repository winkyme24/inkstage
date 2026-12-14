import { execFileSync, spawnSync } from "node:child_process";
import {
  cpSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  renameSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "vitest";

const web = fileURLToPath(new URL("../", import.meta.url));
const fixture = join(web, "tests", "fixtures", "extension-overlay");
const overlay = join("src", "extensions");
const sample = join(overlay, "sample");
const marker = "An invented notebook.";

function isolatedWeb(run) {
  const root = mkdtempSync(join(tmpdir(), "inkstage-overlay-"));
  try {
    for (const relative of [
      "src",
      "src/extensions/README.md",
      "public",
      "index.html",
      "package.json",
      "postcss.config.mjs",
      "tsconfig.json",
      "tsconfig.tools.json",
      "vite.config.ts",
      "tests/locales.test.ts",
      "tests/locale-coverage.ts",
      "tests/support/index.tsx",
    ]) {
      cpSync(join(web, relative), join(root, relative), {
        recursive: true,
        filter: (path) => path !== join(web, overlay),
      });
    }
    symlinkSync(
      join(web, "node_modules"),
      join(root, "node_modules"),
      "junction",
    );
    mkdirSync(join(root, overlay), { recursive: true });
    run(root);
  } finally {
    // The dependency entry is a link to the original installation.
    rmSync(root, { recursive: true, force: true, maxRetries: 3 });
  }
}

function installSample(root) {
  cpSync(join(fixture, "sample"), join(root, sample), { recursive: true });
  renameSync(
    join(root, sample, "sample.route.tsx.txt"),
    join(root, sample, "sample.route.tsx"),
  );
}

function nodeTool(root, tool, args, nodeEnv) {
  const result = spawnSync(
    process.execPath,
    [join(root, "node_modules", tool), ...args],
    {
      cwd: root,
      encoding: "utf8",
      timeout: 90_000,
      env: { ...process.env, NODE_ENV: nodeEnv },
    },
  );
  if (result.error) throw result.error;
  return { status: result.status, output: result.stdout + result.stderr };
}

function build(root, mode) {
  const result = nodeTool(
    root,
    "vite/bin/vite.js",
    ["build", ...(mode ? ["--mode", mode] : [])],
    "production",
  );
  expect(result.status, result.output).toBe(0);
  const assets = join(root, "dist", "assets");
  return Object.fromEntries(
    readdirSync(assets)
      .filter((name) => /\.(js|css)$/u.test(name))
      .map((name) => [name, readFileSync(join(assets, name), "utf8")]),
  );
}

test("tracks only the README under the ignored extension directory", () => {
  const files = execFileSync("git", ["ls-files", "--", "src/extensions/"], {
    cwd: web,
    encoding: "utf8",
  });
  expect(files.trim().split(/\r?\n/u)).toEqual(["src/extensions/README.md"]);
  expect(
    execFileSync(
      "git",
      ["check-ignore", "--", "src/extensions/test/route.tsx"],
      {
        cwd: web,
        encoding: "utf8",
      },
    ).trim(),
  ).toBe("src/extensions/test/route.tsx");
});

test("ordinary builds have no extension chunks even with ignored extension code", () => {
  isolatedWeb((root) => {
    const ordinary = build(root);
    installSample(root);
    const route = join(root, sample, "sample.route.tsx");
    const source = readFileSync(route, "utf8");
    writeFileSync(route, 'import "./missing-overlay-dependency";');
    const publicWithOverlay = build(root);
    expect(Object.keys(publicWithOverlay)).toEqual(Object.keys(ordinary));
    for (const output of [ordinary, publicWithOverlay]) {
      const contents = Object.values(output).join("");
      expect(contents.includes(marker)).toBe(false);
      expect(contents.includes("/me/x/sample")).toBe(false);
    }
    writeFileSync(route, source);
    const extended = build(root, "extensions");
    expect(Object.values(extended).join("")).toContain(marker);
    expect(Object.values(extended).join("")).toContain("/me/x/sample");
  });
}, 180_000);

test("loads the sample overlay and fails locale coverage if a translated key disappears", () => {
  isolatedWeb((root) => {
    installSample(root);
    cpSync(
      join(fixture, "overlay.test.tsx.txt"),
      join(root, "tests", "overlay.test.tsx"),
    );
    const args = [
      "run",
      "--no-cache",
      "--mode",
      "extensions",
      "--maxWorkers=1",
    ];
    const valid = nodeTool(root, "vitest/vitest.mjs", [
      ...args,
      "overlay.test.tsx",
      "locales.test.ts",
    ]);
    expect(valid.status, valid.output).toBe(0);

    writeFileSync(
      join(root, sample, "locales", "zh-CN", "x-sample.json"),
      JSON.stringify({ title: "示例笔记本" }),
    );
    const missing = nodeTool(root, "vitest/vitest.mjs", [
      ...args,
      "locales.test.ts",
    ]);
    expect(missing.status, missing.output).toBe(1);
    expect(missing.output).toContain("x-sample:body");
  });
}, 180_000);
