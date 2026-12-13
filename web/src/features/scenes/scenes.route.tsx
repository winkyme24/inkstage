import { registerDraftWriter } from "../../shared/draft-store";
import { registerNavigation } from "../../shell/navigation";
import { registerShellRoute } from "../../shell/routes";
import { Scenes } from "./Scenes";
import { WritingSettings } from "./WritingSettings";
import { sceneResource, writeSceneDraft } from "./scene-data";
import { proseResource, writeProse } from "./draft-data";
import { writeSettings, writingResource } from "./writing-data";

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
  sceneResource,
  async (api, draft) => (await writeSceneDraft(api, draft)).revision,
);
registerDraftWriter(
  proseResource,
  async (api, draft) => (await writeProse(api, draft)).revision,
);
registerDraftWriter(
  writingResource,
  async (api, draft) => (await writeSettings(api, draft)).revision,
);
