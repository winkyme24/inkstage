import { registerNavigation } from "../../shell/navigation";
import { registerShellRoute } from "../../shell/routes";
import { Book } from "./Book";

registerNavigation({
  id: "book",
  area: "project",
  route: "/p/:project/book",
  labelKey: "book:navigation",
  order: 12,
});
registerShellRoute({ path: "/p/:project/book", Component: Book });
