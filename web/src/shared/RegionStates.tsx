import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { WarningMark } from "./WarningMark";
import styles from "./RegionStates.module.css";

export function StatusFrame({ children }: { children: ReactNode }) {
  return <div className={styles.statusFrame}>{children}</div>;
}

export function LoadingState() {
  const { t } = useTranslation();
  return (
    <div className={styles.panel} role="status">
      {t("common:loading")}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  actions,
  afterActions,
  heading: Heading = "h1",
  illustrated,
  standalone,
}: {
  title: string;
  description: string;
  actions?: ReactNode;
  afterActions?: ReactNode;
  heading?: "h1" | "h2" | "h3";
  illustrated?: boolean;
  standalone?: boolean;
}) {
  return (
    <section
      className={styles.panel}
      data-illustrated={illustrated || undefined}
      data-standalone={(illustrated && standalone) || undefined}
    >
      {illustrated && (
        <img className={styles.cover} src="/assets/lighthouse.svg" alt="" />
      )}
      <div>
        <Heading>{title}</Heading>
        <p>{description}</p>
        {actions && <div className={styles.actions}>{actions}</div>}
        {afterActions}
      </div>
    </section>
  );
}

export function ErrorState({
  message,
  retry,
  children,
  heading: Heading = "h1",
}: {
  message: string;
  retry?: () => void;
  heading?: "h1" | "h2" | "h3";
  children?: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <section className={styles.panel}>
      <Heading>{t("common:problem")}</Heading>
      <p role="alert">
        <WarningMark />
        {message}
      </p>
      {retry && (
        <button type="button" onClick={retry}>
          {t("common:retry")}
        </button>
      )}
      {children}
    </section>
  );
}
