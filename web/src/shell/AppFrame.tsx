import { useContext } from "react";
import type { ComponentProps, ComponentType, ReactNode } from "react";
import { NavLink, generatePath, useMatch } from "react-router";
import { useTranslation } from "react-i18next";
import { SavedReceipt } from "../shared/SavedReceipt";
import { navigationEntries, projectHeaderActions } from "./navigation";
import type { NavigationEntry } from "./navigation";
import { ProjectContext } from "./project-context";
import { ProjectNavigation } from "./ProjectNavigation";
import { RenderBoundary } from "./RenderBoundary";
import { shellHeaderStatuses } from "./routes";
import { useFeatures } from "./useFeatures";
import styles from "./AppFrame.module.css";

function Brand() {
  const { t } = useTranslation();
  return (
    <span className={styles.brand}>
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M2 17l10 4 10-4M2 12l10 4 10-4M2 7l10-4 10 4-10 4z" />
      </svg>
      {t("common:title")}
    </span>
  );
}

export function AccountHeader({ children }: { children?: ReactNode } = {}) {
  return (
    <header className={styles.header}>
      <Brand />
      {children}
    </header>
  );
}

export function HeaderAction({
  className,
  ...props
}: ComponentProps<"button">) {
  return (
    <button
      type="button"
      {...props}
      className={
        className ? styles.quickAction + " " + className : styles.quickAction
      }
    />
  );
}

export function AppFrame({
  children,
  projectLabel,
  projectMissing,
  showStatus = true,
  signOut,
  accountHint,
  savedRevision,
  clearReceipt,
}: {
  children: ReactNode;
  projectLabel?: ReactNode;
  projectMissing?: boolean;
  showStatus?: boolean;
  signOut: ReactNode;
  accountHint?: ComponentType<{ fallback: string }>;
  savedRevision?: number;
  clearReceipt?: () => void;
}) {
  const { t, i18n } = useTranslation();
  const project = useMatch("/p/:project/*")?.params.project;
  const loadedProject = useContext(ProjectContext);
  const features = useFeatures();
  const entries = navigationEntries();
  const AccountHint = accountHint;

  function links(area: NavigationEntry["area"]) {
    return entries
      .filter(
        (entry) =>
          entry.area === area &&
          (!entry.feature || Object.hasOwn(features, entry.feature)),
      )
      .map((entry) => ({
        id: entry.id,
        to: generatePath(entry.route, { project: project ?? null }),
        end: entry.route === "/p/:project",
        label: i18n.getFixedT(i18n.language)(entry.labelKey),
      }));
  }

  const projectLinks = project && !projectMissing ? links("project") : [];
  const projectActions = loadedProject ? projectHeaderActions() : [];
  const fullTitle =
    loadedProject?.name ??
    (typeof projectLabel === "string" ? projectLabel : undefined);
  return (
    <div
      className={styles.frame}
      onInputCapture={clearReceipt}
      onFocusCapture={(event) => {
        if (
          event.target instanceof Element &&
          event.target.closest('[aria-modal="true"]')
        )
          clearReceipt?.();
      }}
    >
      <a className={styles.skip} href="#main">
        {t("shell:skip")}
      </a>
      <header
        className={styles.header}
        data-project-actions={projectActions.length > 0 || undefined}
        data-project-nav={projectLinks.length > 0 || undefined}
      >
        <Brand />
        {projectLabel && (
          <span
            className={styles.project}
            tabIndex={fullTitle ? 0 : undefined}
            title={fullTitle}
          >
            <span className={styles.projectName} title={fullTitle}>
              {projectLabel}
            </span>
          </span>
        )}
        {projectLinks.length > 0 && <ProjectNavigation links={projectLinks} />}
        <div className={styles.rightGroup}>
          <span className={styles.receiptSlot}>
            <SavedReceipt revision={savedRevision} onHeader />
          </span>
          {showStatus &&
            shellHeaderStatuses().map(([id, Status]) => (
              <RenderBoundary key={id} fallback={null}>
                <Status projectId={projectMissing ? undefined : project} />
              </RenderBoundary>
            ))}
          {projectActions.map(({ id, Component }) => (
            <RenderBoundary key={id} fallback={null}>
              <Component />
            </RenderBoundary>
          ))}
          <div className={styles.account}>
            <nav aria-label={t("shell:accountNav")} className={styles.nav}>
              {links("account").map(({ id, to, end, label }) => (
                <NavLink key={id} to={to} end={end}>
                  {to === "/me/keys" && AccountHint ? (
                    <AccountHint fallback={label} />
                  ) : (
                    label
                  )}
                </NavLink>
              ))}
            </nav>
            {signOut}
          </div>
        </div>
      </header>
      {children}
    </div>
  );
}
