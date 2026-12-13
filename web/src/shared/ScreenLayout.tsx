import { useRef } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { WarningMark } from "./WarningMark";
import styles from "./ScreenPatterns.module.css";

type PageProps = {
  title: string;
  children?: ReactNode;
  actions?: ReactNode;
  subNavigation?: ReactNode;
  state?: "loading" | "refreshing" | "ready";
};

export function AccountPage(props: PageProps) {
  return <PageFrame {...props} kind="account" />;
}

export function ProjectPage(props: PageProps & { sidebar?: ReactNode }) {
  return <PageFrame {...props} kind="project" />;
}

function PageFrame({
  title,
  kind,
  sidebar,
  children,
  actions,
  subNavigation,
  state = "ready",
}: PageProps & {
  kind: "project" | "account";
  sidebar?: ReactNode;
}) {
  const { t } = useTranslation();
  const loading = state === "loading";
  return (
    <div
      className={styles.page}
      data-kind={kind}
      data-sidebar={Boolean(sidebar) || undefined}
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
        <div className={styles.pageHeading}>
          <h1>{title}</h1>
          {!loading && actions && (
            <div className={styles.headerActions}>{actions}</div>
          )}
        </div>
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
        <a
          key={item.href}
          href={item.href}
          aria-current={item.current ? "page" : undefined}
        >
          {item.label}
        </a>
      ))}
    </nav>
  );
}

type SaveStatus =
  | { state: "saving" }
  | { state: "saved" }
  | { state: "unsaved"; reason?: string; onRetry?: () => void };

export function EditorFrame({
  title,
  status,
  onSave,
  actions,
  children,
  columns = 1,
}: {
  title: string;
  status: SaveStatus;
  columns?: 1 | 2;
  onSave?: () => void;
  actions?: ReactNode;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const composing = useRef(false);
  return (
    <section
      className={styles.editor}
      onCompositionStart={() => {
        composing.current = true;
      }}
      onCompositionEnd={() => {
        composing.current = false;
      }}
      onKeyDown={(event) => {
        if (
          !onSave ||
          composing.current ||
          event.nativeEvent.isComposing ||
          event.keyCode === 229 ||
          !event.ctrlKey ||
          event.key.toLowerCase() !== "s"
        )
          return;
        event.preventDefault();
        if (!event.repeat && status.state !== "saving") onSave();
      }}
    >
      <div className={styles.editorHeading}>
        <h2>{title}</h2>
        <div className={styles.headerActions}>
          <span
            className={styles.saveStatus}
            data-state={status.state}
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
                <WarningMark />
                {t("patterns:unsaved")}
                {status.reason && <span>{": " + status.reason}</span>}
              </>
            )}
          </span>
          {status.state === "unsaved" && status.onRetry && (
            <button type="button" onClick={status.onRetry}>
              {t("common:retry")}
            </button>
          )}
          {actions}
          {onSave && (
            <button
              type="button"
              className={styles.primary}
              disabled={status.state === "saving"}
              onClick={onSave}
            >
              {t("patterns:save")}
            </button>
          )}
        </div>
      </div>
      <div className={styles.editorBody} data-columns={columns}>
        {children}
      </div>
    </section>
  );
}
