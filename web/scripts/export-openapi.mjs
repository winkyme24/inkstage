import { execFileSync } from "node:child_process";
import { writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

// Export the registered routes without initializing the application lifespan.
const source = `
import json
from app.core.config import Settings

Settings.model_config["env_file"] = None

from app.main import app

print(json.dumps(app.openapi(), indent=2, sort_keys=True))
`;
const schema = execFileSync("uv", ["run", "--locked", "python", "-c", source], {
  cwd: fileURLToPath(new URL("../../server/", import.meta.url)),
  stdio: ["ignore", "pipe", "inherit"],
  encoding: "utf8",
});
writeFileSync(
  new URL("../src/api/openapi.json", import.meta.url),
  schema.replaceAll("\r\n", "\n"),
);
