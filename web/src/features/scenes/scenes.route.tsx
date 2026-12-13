import { registerDraftWriter } from "../../shared/draft-store";
import { registerNavigation } from "../../shell/navigation";
import { registerShellRoute } from "../../shell/routes";
import { Scenes } from "./Scenes";
import { sceneResource, writeSceneDraft } from "./scene-data";

registerNavigation({
  id: "scenes",
  area: "project",
  route: "/p/:project/scenes",
  labelKey: "scenes:navigation",
  order: 11,
});
registerShellRoute({ path: "/p/:project/scenes/:scene?", Component: Scenes });
registerDraftWriter(
  sceneResource,
  async (api, draft) => (await writeSceneDraft(api, draft)).revision,
);
