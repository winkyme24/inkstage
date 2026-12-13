import { registerNavigation } from "../../shell/navigation";
import { registerShellRoute } from "../../shell/routes";
import { registerDraftWriter } from "../../shared/draft-store";
import { Outline } from "./Outline";
import { nodeResource, patchNode } from "./outline-data";

registerNavigation({
  id: "outline",
  area: "project",
  route: "/p/:project",
  labelKey: "outline:navigation",
  order: 10,
});
registerShellRoute({ path: "/p/:project", Component: Outline });
registerDraftWriter(nodeResource, async (api, draft) => {
  return (await patchNode(api, draft)).revision;
});
