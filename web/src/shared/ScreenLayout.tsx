import { useRef } from "react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { useTranslation } from "react-i18next";
import { WarningMark } from "./WarningMark";
import styles from "./ScreenPatterns.module.css";

type PageProps = {
  title?: string;
  children?: ReactNode;
  actions?: ReactNode;
  subNavigation?: ReactNode;
  state?: "loading" | "refreshing" | "ready";
  compact?: boolean;
};

type ProjectLayout = "standard" | "outline" | "centered" | "scenes" | "book";

export function AccountPage(props: PageProps) {
  return <PageFrame {...props} kind="account" />;
}

export function ProjectPage(
  props: PageProps & {
    sidebar?: ReactNode;
    layout?: ProjectLayout;
    fill?: boolean;
  },
) {
  return <PageFrame {...props} kind="project" />;
}

function PageFrame({
  title,
  kind,
  sidebar,
  layout,
  children,
  actions,
  subNavigation,
  state = "ready",
  compact,
  fill,
}: PageProps & {
  kind: "project" | "account";
  sidebar?: ReactNode;
  layout?: ProjectLayout;
  fill?: boolean;
}) {
  const { t } = useTranslation();
  const loading = state === "loading";
  return (
    <div
      className={styles.page}
      data-page-frame=""
      data-kind={kind}
      data-layout={layout}
      data-sidebar={Boolean(sidebar) || undefined}
      data-compact={compact || undefined}
      data-fill={fill || undefined}
      aria-busy={state === "refreshing" || undefined}
    >
      {sidebar && (
        <aside className={styles.sidebar}>
          {loading ? (
            <div className={styles.listSkeleton} aria-hidden="true">
              <span />
              <span />
              <span />
            </div>
          ) : (
            sidebar
          )}
        </aside>
      )}
      <div className={styles.pageContent}>
        {(title || (!loading && actions)) && (
          <div className={styles.pageHeading}>
            {title && <h1>{title}</h1>}
            {!loading && actions && (
              <div className={styles.headerActions}>{actions}</div>
            )}
          </div>
        )}
        {subNavigation}
        {loading ? (
          <div
            role="status"
            aria-label={t("common:loading")}
            className={styles.editorSkeleton}
          >
            <span />
            <span />
            <span />
          </div>
        ) : (
          children
        )}
      </div>
    </div>
  );
}

export function SubNavigation({
  label,
  items,
}: {
  label: string;
  items: readonly {
    href: string;
    label: string;
    current?: boolean;
  }[];
}) {
  return (
    <nav className={styles.subNav} aria-label={label}>
      {items.map((item) => (
        <Link
          key={item.href}
          to={item.href}
          aria-current={item.current ? "page" : undefined}
        >
          {item.label}
        </Link>
      ))}
    </nav>
  );
}

type SaveStatus =
  | { state: "saving" }
  | { state: "saved" }
  | { state: "unsaved" }
  | { state: "failed"; reason: string; onRetry?: () => void }
  | { state: "idle" };

export function EditorFrame({
  title,
  metadata,
  status = { state: "idle" },
  onSave,
  actions,
  children,
  headingClassName,
  headingLeading,
  bodyClassName,
  secondarySave = false,
  columns = 1,
}: {
  title?: string;
  metadata?: { path?: ReactNode; state?: ReactNode; pin?: ReactNode };
  status?: SaveStatus;
  columns?: 1 | 2;
  onSave?: () => void;
  actions?: ReactNode;
  children: ReactNode;
  headingClassName?: string;
  headingLeading?: ReactNode;
  bodyClassName?: string;
  secondarySave?: boolean;
}) {
  const { t } = useTranslation();
  const composing = useRef(false);
  return (
    <section
      className={styles.editor}
      data-metadata={Boolean(metadata) || undefined}
      onCompositionStart={(event) => {
        if (
          event.target instanceof Node &&
          event.currentTarget.contains(event.target)
        )
          composing.current = true;
      }}
      onCompositionEnd={() => {
        composing.current = false;
      }}
      onKeyDown={(event) => {
        if (
          !onSave ||
          !(
            event.target instanceof Node &&
            event.currentTarget.contains(event.target)
          ) ||
          composing.current ||
          event.nativeEvent.isComposing ||
          event.keyCode === 229 ||
          !event.ctrlKey ||
          event.key.toLowerCase() !== "s"
        )
          return;
        event.preventDefault();
        if (
          !event.repeat &&
          status.state !== "saving" &&
          status.state !== "idle"
        )
          onSave();
      }}
    >
      {metadata && title && <h1 className={styles.editorTitle}>{title}</h1>}
      <div
        className={[styles.editorHeading, headingClassName]
          .filter(Boolean)
          .join(" ")}
      >
        {metadata ? (
          <div className={styles.editorMetadata}>
            {metadata.path}
            {metadata.state}
            {metadata.pin}
          </div>
        ) : (
          title && <h2>{title}</h2>
        )}
        <div className={styles.headerActions}>
          {headingLeading}
          {status.state !== "idle" && (
            <span
              className={styles.saveStatus}
              data-state={status.state}
              data-long={status.state === "failed" || undefined}
              role="status"
            >
              {status.state === "saving" ? (
                t("patterns:saving")
              ) : status.state === "saved" ? (
                <>
                  <span aria-hidden="true">✓ </span>
                  {t("patterns:saved")}
                </>
              ) : (
                <>
                  {status.state === "failed" && <WarningMark />}
                  {t("patterns:unsaved")}
                  {status.state === "failed" && (
                    <span>{": " + status.reason}</span>
                  )}
                </>
              )}
            </span>
          )}
          {status.state === "failed" && status.onRetry && (
            <button type="button" onClick={status.onRetry}>
              {t("common:retry")}
            </button>
          )}
          {actions}
          {onSave && (status.state !== "idle" || secondarySave) && (
            <button
              type="button"
              className={secondarySave ? undefined : styles.primary}
              disabled={status.state === "saving" || status.state === "idle"}
              onClick={onSave}
            >
              {t("patterns:save")}
            </button>
          )}
        </div>
      </div>
      <div
        className={[styles.editorBody, bodyClassName].filter(Boolean).join(" ")}
        data-columns={columns}
      >
        {children}
      </div>
    </section>
  );
}
