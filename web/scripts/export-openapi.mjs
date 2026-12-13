import { execFileSync } from "node:child_process";
import { writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

// Export the registered routes without initializing the application lifespan.
const schema = execFileSync(
  "uv",
  ["run", "--locked", "python", "-m", "app.cli", "openapi"],
  {
    cwd: fileURLToPath(new URL("../../server/", import.meta.url)),
    stdio: ["ignore", "pipe", "inherit"],
    encoding: "utf8",
  },
);
writeFileSync(
  new URL("../src/api/openapi.json", import.meta.url),
  schema.replaceAll("\r\n", "\n"),
);
