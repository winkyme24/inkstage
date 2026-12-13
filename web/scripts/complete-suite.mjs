import { globSync } from "node:fs";
import { relative } from "node:path";
import { fileURLToPath } from "node:url";

const testDir = fileURLToPath(new URL("../tests/", import.meta.url));
const normalized = (path) => path.replaceAll("\\", "/");

export default class CompleteSuite {
  onTestRunEnd(modules) {
    const expected = globSync(
      "**/*.{test,spec}.{js,mjs,cjs,jsx,ts,mts,cts,tsx}",
      { cwd: testDir },
    ).map(normalized);
    const completed = new Set();
    const incomplete = [];
    for (const module of modules) {
      const file = normalized(relative(testDir, module.moduleId));
      const tests = [...module.children.allTests()];
      if (
        tests.length === 0 ||
        tests.some(
          (test) => !["passed", "failed"].includes(test.result().state),
        )
      ) {
        incomplete.push(file);
      } else {
        completed.add(file);
      }
    }
    const missing = expected.filter((file) => !completed.has(file));
    if (expected.length === 0 || missing.length || incomplete.length) {
      const files = [...new Set([...missing, ...incomplete])];
      console.error(
        `Incomplete web test suite. Missing or unfinished files: ${files.join(", ") || "(no tests found)"}`,
      );
      process.exitCode = 1;
    }
  }
}
