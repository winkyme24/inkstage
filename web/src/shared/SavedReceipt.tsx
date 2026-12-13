import { useState } from "react";
import { useTranslation } from "react-i18next";
import styles from "./ScreenPatterns.module.css";

export function SavedReceipt({
  revision,
  onHeader,
}: {
  revision?: number;
  onHeader?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <span
      className={styles.savedReceipt}
      data-on-header={onHeader || undefined}
      role="status"
      aria-live="polite"
      aria-atomic="true"
    >
      {revision !== undefined && (
        <span key={revision}>
          <span aria-hidden="true">✓ </span>
          {t("patterns:saved")}
        </span>
      )}
    </span>
  );
}

export function useSavedReceipt() {
  const [revision, setRevision] = useState<number>();
  return {
    revision,
    saved: () => setRevision((previous) => (previous ?? 0) + 1),
    clear: () => setRevision(undefined),
  };
}
