import { registerNavigation } from "../../shell/navigation";
import { registerShellRoute } from "../../shell/routes";
import { registerDraftWriter } from "../../shared/draft-store";
import { Cards } from "./Cards";
import { cardResource, saveCard } from "./card-data";

registerNavigation({
  id: "cards",
  area: "project",
  route: "/p/:project/cards",
  labelKey: "cards:navigation",
  order: 20,
});
registerShellRoute({ path: "/p/:project/cards/:card?", Component: Cards });
registerDraftWriter(cardResource, async (api, draft) => {
  await saveCard(api, draft);
});
