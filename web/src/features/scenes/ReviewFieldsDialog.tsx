import { useState } from "react";
import { useTranslation } from "react-i18next";
import { QuietAction } from "../../shared/Actions";
import { ConfirmDialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import styles from "./Scenes.module.css";

export type ReviewField = { label: string; mine: string; saved: string };

export function ReviewFieldsDialog({
  title,
  language,
  fields,
  loading,
  failedLookup,
  retryLookup,
  close,
  keepEdits,
  useSaved,
}: {
  title: string;
  language: string;
  fields: ReviewField[];
  loading?: boolean;
  failedLookup?: boolean;
  retryLookup?: () => void;
  close: () => void;
  keepEdits: () => boolean;
  useSaved: () => boolean;
}) {
  const { t } = useTranslation();
  const [failed, setFailed] = useState(false);
  function apply(action: () => boolean) {
    if (!action()) {
      setFailed(true);
      return false;
    }
    close();
  }
  return (
    <ConfirmDialog
      open
      wide
      title={title}
      description={t("scenes:compareEditsHelp")}
      confirmLabel={t("scenes:keepEdits")}
      confirmDisabled={loading || failedLookup}
      onOpenChange={(open) => {
        if (!open) close();
      }}
      onConfirm={() => apply(keepEdits)}
      beforeConfirm={
        <QuietAction onClick={() => apply(useSaved)}>
          {t("scenes:useSaved")}
        </QuietAction>
      }
    >
      {loading && <p role="status">{t("common:loading")}</p>}
      {failedLookup && (
        <Notice
          tone="warning"
          action={
            <QuietAction onClick={retryLookup}>{t("common:retry")}</QuietAction>
          }
        >
          {t("scenes:reviewCardsUnavailable")}
        </Notice>
      )}
      {fields.length > 0 ? (
        fields.map(({ label, mine, saved }) => (
          <section className={styles.reviewField} key={label}>
            <h3>{label}</h3>
            <dl>
              <div>
                <dt>{t("scenes:mine")}</dt>
                <dd lang={language}>{mine || t("scenes:none")}</dd>
              </div>
              <div>
                <dt>{t("scenes:savedValue")}</dt>
                <dd lang={language}>{saved || t("scenes:none")}</dd>
              </div>
            </dl>
          </section>
        ))
      ) : !loading && !failedLookup ? (
        <p>{t("scenes:noDifferences")}</p>
      ) : null}
      {failed && <Notice tone="warning">{t("scenes:discardFailure")}</Notice>}
    </ConfirmDialog>
  );
}
