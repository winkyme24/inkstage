import { useTranslation } from "react-i18next";
import { WarningMark } from "../shared/WarningMark";
import type { Notice } from "./notifications";
import styles from "./App.module.css";

export function Notices({
  notices,
  dismiss,
  undo,
}: {
  notices: Notice[];
  dismiss: (id: number) => void;
  undo: (notice: Notice) => void;
}) {
  const { t } = useTranslation();
  const actionable = notices.find((notice) => notice.undo);
  const transient = notices.find((notice) => !notice.undo && !notice.savedOn);
  const visible = [actionable, transient].filter(
    (notice) => notice !== undefined,
  );
  const polite = [...visible]
    .sort((a, b) => b.id - a.id)
    .find((notice) => !notice.failure);
  const failure = transient?.failure ? transient : undefined;

  return (
    <>
      <div
        aria-live="polite"
        aria-atomic="true"
        className={styles.announcement}
      >
        {polite && (
          <span key={polite.id}>
            {polite.message}
            {polite.undo && ` ${t("shell:undo")}`}
          </span>
        )}
      </div>
      <div
        aria-live="assertive"
        aria-atomic="true"
        className={styles.announcement}
      >
        {failure && <span key={failure.id}>{failure.message}</span>}
      </div>
      {visible.length > 0 && (
        <aside className={styles.notices} aria-label={t("shell:notice")}>
          {visible.map((notice) => (
            <div
              key={notice.id}
              className={
                notice.failure ? styles.failureNotice : styles.successNotice
              }
            >
              <p>
                {notice.failure && <WarningMark />}
                {notice.message}
              </p>
              {notice.undo && (
                <button type="button" onClick={() => undo(notice)}>
                  {t("shell:undo")}
                </button>
              )}
              <button type="button" onClick={() => dismiss(notice.id)}>
                {t("common:dismiss")}
              </button>
            </div>
          ))}
        </aside>
      )}
    </>
  );
}
