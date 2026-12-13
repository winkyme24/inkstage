import { useEffect, useSyncExternalStore } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";
import { lastOpenedProject, projectPath } from "../../shell/last-project";
import { useSignedInUser } from "../../shell/user-context";
import { isActiveRun } from "../../shared/useRunPoller";
import { type RunEntry, useActiveRuns, useRun } from "./queries";
import { RunStatus } from "./RunPane";
import styles from "./RunningHelp.module.css";

const event = "inkstage:assist-projects";
const memory = new Map<string, string>();

function keyFor(userId: string) {
  return "inkstage:assist-projects:" + userId;
}

function subscribe(notify: () => void) {
  window.addEventListener(event, notify);
  window.addEventListener("storage", notify);
  return () => {
    window.removeEventListener(event, notify);
    window.removeEventListener("storage", notify);
  };
}

function snapshot(userId: string) {
  try {
    return localStorage.getItem(keyFor(userId)) ?? memory.get(userId) ?? "";
  } catch {
    return memory.get(userId) ?? "";
  }
}

export function rememberRunProject(
  userId: string,
  projectId: string,
  active: boolean,
) {
  const projects = new Set(snapshot(userId).split(",").filter(Boolean));
  if (active === projects.has(projectId)) return;
  if (active) projects.add(projectId);
  else projects.delete(projectId);
  const value = [...projects].join(",");
  memory.set(userId, value);
  try {
    localStorage.setItem(keyFor(userId), value);
  } catch {
    /* Keep active projects in memory when storage is blocked. */
  }
  window.dispatchEvent(new Event(event));
}

function RunLink({ run, open }: { run: RunEntry; open: boolean }) {
  const { t } = useTranslation();
  const latest = useRun(run.project_id, run.id, !open).data ?? run;
  if (!isActiveRun(latest)) return null;
  return (
    <Link
      className={styles.active}
      to={
        projectPath(run.project_id) + "?" + new URLSearchParams({ run: run.id })
      }
    >
      {t(`common:codes.ToolCode.${run.tool}`)} · <RunStatus run={latest} />
    </Link>
  );
}

function ProjectRuns({
  projectId,
  userId,
  open,
}: {
  projectId: string;
  userId: string;
  open: string | null;
}) {
  const { data, confirmed } = useActiveRuns(projectId);
  useEffect(() => {
    if (confirmed) rememberRunProject(userId, projectId, data.length > 0);
  }, [confirmed, data.length, projectId, userId]);
  return data.map((run) => (
    <RunLink key={run.id} run={run} open={open === run.id} />
  ));
}

export function RunningHelp({ projectId }: { projectId?: string }) {
  const { t } = useTranslation();
  const { id } = useSignedInUser();
  const [params] = useSearchParams();
  const remembered = useSyncExternalStore(subscribe, () => snapshot(id));
  const projects = new Set(
    [...remembered.split(","), projectId || lastOpenedProject(id)].filter(
      Boolean,
    ),
  );
  return (
    <div
      className={styles.runs}
      aria-label={t("assist:activeRuns")}
      role="group"
    >
      {[...projects].map(
        (project) =>
          project && (
            <ProjectRuns
              key={project}
              projectId={project}
              userId={id}
              open={params.get("run")}
            />
          ),
      )}
    </div>
  );
}
