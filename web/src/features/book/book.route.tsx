import { registerDraftWriter } from "../../shared/draft-store";
import { registerNavigation } from "../../shell/navigation";
import { registerShellRoute } from "../../shell/routes";
import { Book } from "./Book";
import { layoutResource, writeLayout } from "./book-data";

registerNavigation({
  id: "book",
  area: "project",
  route: "/p/:project/book",
  labelKey: "book:navigation",
  order: 12,
});
registerShellRoute({ path: "/p/:project/book", Component: Book });
registerDraftWriter(
  layoutResource,
  async (api, draft) =>
    (await writeLayout(api, draft.scope.projectId, draft)).revision,
);
