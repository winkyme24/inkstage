import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { CredentialForm, useCredentialActions } from "../keys/public";
import styles from "./Setup.module.css";

export type KeyProgress = "skipped" | "not-ready" | "ready";

export function KeyStep({ next }: { next: (status: KeyProgress) => void }) {
  const { t } = useTranslation();
  const actions = useCredentialActions(true);
  const dirty = useRef(false);
  const [saved, setSaved] = useState(false);
  const [passed, setPassed] = useState(false);
  const [busy, setBusy] = useState(false);

  function advance() {
    if (!dirty.current || window.confirm(t("keys:discard"))) {
      next(!saved ? "skipped" : passed ? "ready" : "not-ready");
    }
  }

  return (
    <>
      <CredentialForm
        presentation="setup"
        {...actions}
        onDirtyChange={(changed) => {
          dirty.current = changed;
        }}
        onBusyChange={setBusy}
        onSaved={(row) => {
          setSaved(true);
          setPassed(false);
          actions.onComplete(row, true, false);
        }}
        onComplete={(row, tested, passed) => {
          setPassed(passed);
          actions.onComplete(row, tested, passed);
        }}
      />
      <div className={styles.actions}>
        {!saved && (
          <button
            type="button"
            className={styles.quiet}
            disabled={busy}
            onClick={advance}
          >
            {t("setup:skip")}
          </button>
        )}
        <button
          type="button"
          className={styles.primary}
          disabled={!saved || busy}
          onClick={advance}
        >
          {t("setup:next")} <span aria-hidden="true">›</span>
        </button>
      </div>
    </>
  );
}
