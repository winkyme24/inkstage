import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import type { DraftStore } from "../../shared/draft-store";
import { getDraftStore } from "../../shared/draft-store";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { ProjectPage } from "../../shared/ScreenLayout";
import { useApi } from "../../shell/api-context";
import { registerNavigation } from "../../shell/navigation";
import { useProject } from "../../shell/project-context";
import { registerShellRoute } from "../../shell/routes";
import { Rules } from "./Rules";
import { SettingsEditor } from "./SettingsEditor";
import { visibleError } from "./editor-draft";
import { settingsKeys } from "./keys";
import {
  loadSettings,
  projectFields,
  registerSettingsWriters,
} from "./settings-data";
import styles from "./Settings.module.css";

function SettingsPage() {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const [store, setStore] = useState<DraftStore>();
  const settings = useQuery({
    queryKey: settingsKeys.document(project.id),
    queryFn: ({ signal }) => loadSettings(api, project.id, signal),
  });
  useEffect(() => {
    let active = true;
    void getDraftStore().then((drafts) => {
      if (active) setStore(drafts);
    });
    return () => {
      active = false;
    };
  }, []);
  const rules = <Rules store={store} />;
  if (store && settings.data) {
    return (
      <SettingsEditor
        initial={projectFields(project, settings.data)}
        store={store}
        rules={rules}
      />
    );
  }
  const failure = visibleError(settings.error);
  return (
    <ProjectPage title={t("project-settings:title")} layout="centered">
      <div className={styles.columns}>
        {failure ? (
          <ErrorState
            heading="h2"
            message={failure.message}
            retry={() => void settings.refetch()}
          />
        ) : (
          <LoadingState />
        )}
        <div className={styles.ruleColumn}>
          {failure && store ? rules : <LoadingState />}
        </div>
      </div>
    </ProjectPage>
  );
}

registerSettingsWriters();
registerNavigation({
  id: "settings",
  area: "project",
  order: 40,
  route: "/p/:project/settings",
  labelKey: "project-settings:title",
});
registerShellRoute({
  path: "/p/:project/settings/:rule?",
  Component: SettingsPage,
});
