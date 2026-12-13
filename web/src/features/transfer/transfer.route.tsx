import { registerNavigation } from "../../shell/navigation";
import { registerShellRoute } from "../../shell/routes";
import { TransferScreen } from "./TransferScreen";

const path = "/p/:project/transfer";

registerNavigation({
  id: "transfer",
  area: "project",
  route: path,
  labelKey: "transfer:title",
  order: 50,
});

registerShellRoute({ path, Component: TransferScreen });
