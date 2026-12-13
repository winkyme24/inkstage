import { lazy, Suspense } from "react";
import { registerNavigation } from "../../shell/navigation";
import { registerShellRoute } from "../../shell/routes";
import { registerDraftWriter } from "../../shared/draft-store";
import { LoadingState } from "../../shared/RegionStates";
import { cardResource, saveCard } from "./card-data";

const Cards = lazy(() =>
  import("./Cards").then(({ Cards }) => ({ default: Cards })),
);

function CardsRoute() {
  return (
    <Suspense fallback={<LoadingState />}>
      <Cards />
    </Suspense>
  );
}

registerNavigation({
  id: "cards",
  area: "project",
  route: "/p/:project/cards",
  labelKey: "cards:navigation",
  order: 20,
});
registerShellRoute({ path: "/p/:project/cards/:card?", Component: CardsRoute });
registerDraftWriter(cardResource, async (api, draft) => {
  await saveCard(api, draft);
});
