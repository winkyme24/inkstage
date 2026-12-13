import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../api/errors";
import { PrimaryAction, QuietAction } from "./Actions";
import { Dialog } from "./Dialog";
import { Notice } from "./Notice";
import styles from "./ConflictDialog.module.css";

export type ComparisonField = {
  label: string;
  mine: string;
  current: string;
};

export function ConflictDialog({
  fields,
  onClose,
  keepMine,
  keepCurrent,
  deleted,
  title,
  note,
  lang,
}: {
  fields: ComparisonField[];
  onClose: () => void;
  keepMine: () => Promise<void>;
  keepCurrent?: () => void | Promise<void>;
  deleted?: { title: string; description: string; restoreLabel: string };
  title?: string;
  note?: string;
  lang?: string;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  const cancel = useRef<HTMLButtonElement>(null);
  const [error, setError] = useState<string>();

  async function act(action: () => void | Promise<void>) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError(undefined);
    try {
      await action();
      onClose();
    } catch (failure) {
      setError(
        failure instanceof ApiError
          ? failure.message
          : t("drafts:actionFailed"),
      );
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  function copy() {
    return act(async () => {
      try {
        await navigator.clipboard.writeText(
          fields.map(({ label, mine }) => `${label}\n${mine}`).join("\n\n"),
        );
      } catch {
        throw new ApiError(0, "clipboard_failed", t("drafts:copyFailed"));
      }
      await keepCurrent?.();
    });
  }

  return (
    <Dialog
      open
      wide
      busy={busy}
      initialFocus={cancel}
      title={deleted?.title ?? title ?? t("drafts:conflict")}
      description={deleted?.description ?? t("drafts:conflictHelp")}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      actions={
        <>
          <QuietAction ref={cancel} disabled={busy} onClick={onClose}>
            {t("patterns:cancel")}
          </QuietAction>
          {keepCurrent && (
            <QuietAction disabled={busy} onClick={() => void act(keepCurrent)}>
              {t("drafts:keepCurrent")}
            </QuietAction>
          )}
          <QuietAction disabled={busy} onClick={() => void copy()}>
            {deleted ? t("drafts:copy") : t("drafts:copyKeepCurrent")}
          </QuietAction>
          <PrimaryAction disabled={busy} onClick={() => void act(keepMine)}>
            {deleted?.restoreLabel ?? t("drafts:keepMine")}
          </PrimaryAction>
        </>
      }
    >
      {note && <p>{note}</p>}
      <div className={styles.compare}>
        <section>
          <h3>{t("drafts:mine")}</h3>
          <dl>
            {fields.map(({ label, mine }, index) => (
              <div key={index}>
                <dt>{label}</dt>
                <dd lang={lang}>{mine}</dd>
              </div>
            ))}
          </dl>
        </section>
        {!deleted && (
          <section>
            <h3>{t("drafts:current")}</h3>
            <dl>
              {fields.map(({ label, current }, index) => (
                <div key={index}>
                  <dt>{label}</dt>
                  <dd lang={lang}>{current}</dd>
                </div>
              ))}
            </dl>
          </section>
        )}
      </div>
      {error && <Notice tone="warning">{error}</Notice>}
    </Dialog>
  );
}
