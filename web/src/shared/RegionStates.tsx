import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { WarningMark } from "./WarningMark";
import styles from "./RegionStates.module.css";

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
}: {
  title: string;
  description: string;
  actions?: ReactNode;
}) {
  return (
    <section className={styles.panel}>
      <h1>{title}</h1>
      <p>{description}</p>
      {actions && <div className={styles.actions}>{actions}</div>}
    </section>
  );
}

export function ErrorState({
  message,
  retry,
  children,
}: {
  message: string;
  retry?: () => void;
  children?: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <section className={styles.panel}>
      <h1>{t("common:problem")}</h1>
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
