import { registerNavigation } from "../../shell/navigation";
import { registerShellRoute } from "../../shell/routes";
import { AccountScreen } from "./AccountScreen";
import { ProjectsScreen } from "./ProjectsScreen";

registerShellRoute({ path: "/projects", Component: ProjectsScreen });
registerShellRoute({ path: "/me/account", Component: AccountScreen });
registerNavigation({
  id: "projects",
  area: "account",
  route: "/projects",
  labelKey: "projects:navigation",
  order: 10,
});
registerNavigation({
  id: "account",
  area: "account",
  route: "/me/account",
  labelKey: "projects:account.title",
  order: 40,
});
