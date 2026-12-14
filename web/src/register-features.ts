// Feature modules register their routes and navigation when the app starts.
import.meta.glob("./features/**/*.route.tsx", { eager: true });

export async function registerExtensionRoutes() {
  const routes = import.meta.glob("@inkstage-overlays/*/**/*.route.tsx");
  for (const load of Object.values(routes)) await load();
}
