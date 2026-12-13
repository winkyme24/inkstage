import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { CredentialForm, useCredentialActions } from "../keys/public";
import styles from "./Setup.module.css";

export function KeyStep({ next }: { next: (skipped: boolean) => void }) {
  const { t } = useTranslation();
  const actions = useCredentialActions(true);
  const dirty = useRef(false);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);

  function advance() {
    if (!dirty.current || window.confirm(t("keys:discard"))) next(!saved);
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
        onSaved={() => setSaved(true)}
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
