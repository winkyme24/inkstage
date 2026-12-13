import { useTranslation } from "react-i18next";
import { EmptyState } from "../shared/RegionStates";
import { registerNavigation } from "./navigation";
import type { NavigationEntry } from "./navigation";
import { registerShellRoute } from "./routes";

export const projectsNavigation = {
  id: "projects",
  area: "account",
  route: "/projects",
  labelKey: "shell:projects",
  order: 10,
} as const satisfies Omit<NavigationEntry, "feature">;

registerNavigation(projectsNavigation);
registerShellRoute({
  path: projectsNavigation.route,
  Component: ProjectsLanding,
});

export function ProjectsLanding() {
  const { t } = useTranslation();
  return (
    <EmptyState
      title={t("shell:projects")}
      description={t("shell:projectsHelp")}
    />
  );
}
