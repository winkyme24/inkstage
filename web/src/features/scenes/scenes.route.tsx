import { registerDraftWriter } from "../../shared/draft-store";
import { registerNavigation } from "../../shell/navigation";
import { registerShellRoute } from "../../shell/routes";
import { Scenes } from "./Scenes";
import { WritingSettings } from "./WritingSettings";
import { proseResource, screenplayResource, writeProse } from "./draft-data";

registerNavigation({
  id: "scenes",
  area: "project",
  route: "/p/:project/scenes",
  labelKey: "scenes:navigation",
  order: 11,
});
registerShellRoute({ path: "/p/:project/scenes/:scene?", Component: Scenes });
registerShellRoute({
  path: "/p/:project/settings/writing",
  Component: WritingSettings,
});
registerDraftWriter(
  proseResource,
  async (api, draft) => (await writeProse(api, draft)).revision,
);

registerDraftWriter(
  screenplayResource,
  async (api, draft) => (await writeProse(api, draft)).revision,
);
