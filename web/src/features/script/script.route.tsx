import { registerDraftWriter } from "../../shared/draft-store";
import { registerNavigation } from "../../shell/navigation";
import { registerShellRoute } from "../../shell/routes";
import { resource, writeLayout } from "./data";
import { Script } from "./Script";

registerNavigation({
  id: "script",
  area: "project",
  route: "/p/:project/script",
  labelKey: "script:navigation",
  order: 13,
});
registerShellRoute({ path: "/p/:project/script", Component: Script });
registerDraftWriter(
  resource,
  async (api, draft) => (await writeLayout(api, draft)).revision,
);
