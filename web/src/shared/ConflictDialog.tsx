import { copyText } from "./browser";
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
  variant,
  archived,
}: {
  fields: ComparisonField[];
  onClose: () => void;
  keepMine: () => Promise<void>;
  keepCurrent?: () => void | Promise<void>;
  deleted?: { title: string; description: string; restoreLabel: string };
  title?: string;
  note?: string;
  lang?: string;
  variant?: "settings";
  archived?: {
    description: string;
    later: string;
    mine: string;
    other: string;
    keepMine: string;
    keepOther: string;
  };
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
        await copyText(
          fields.map(({ label, mine }) => `${label}\n${mine}`).join("\n\n"),
        );
      } catch {
        throw new ApiError(0, "clipboard_failed", t("drafts:copyFailed"));
      }
      await keepCurrent?.();
    });
  }

  function comparison(side: "mine" | "current") {
    if (archived) {
      return fields.map((field) => (
        <div
          className={styles.prose}
          lang={lang}
          tabIndex={0}
          key={field.label}
        >
          {field[side]}
        </div>
      ));
    }
    return (
      <dl>
        {fields.map((field, index) => (
          <div key={index}>
            <dt>{field.label}</dt>
            <dd lang={lang}>{field[side]}</dd>
          </div>
        ))}
      </dl>
    );
  }

  return (
    <Dialog
      open
      wide
      busy={busy}
      descriptionClassName={
        variant === "settings" ? styles.settingsDescription : undefined
      }
      initialFocus={cancel}
      title={deleted?.title ?? title ?? t("drafts:conflict")}
      description={
        deleted?.description ??
        archived?.description ??
        t("drafts:conflictHelp")
      }
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      actions={
        <>
          <QuietAction ref={cancel} disabled={busy} onClick={onClose}>
            {archived?.later ?? t("patterns:cancel")}
          </QuietAction>
          {keepCurrent && (
            <QuietAction disabled={busy} onClick={() => void act(keepCurrent)}>
              {archived?.keepOther ?? t("drafts:keepCurrent")}
            </QuietAction>
          )}
          {!archived && (
            <QuietAction disabled={busy} onClick={() => void copy()}>
              {deleted ? t("drafts:copy") : t("drafts:copyKeepCurrent")}
            </QuietAction>
          )}
          <PrimaryAction disabled={busy} onClick={() => void act(keepMine)}>
            {deleted?.restoreLabel ??
              archived?.keepMine ??
              t("drafts:keepMine")}
          </PrimaryAction>
        </>
      }
    >
      {note && <p>{note}</p>}
      <div
        className={styles.compare}
        data-archived={Boolean(archived) || undefined}
        data-variant={variant}
      >
        <section>
          <h3>{archived?.mine ?? t("drafts:mine")}</h3>
          {comparison("mine")}
        </section>
        {!deleted && (
          <section>
            <h3>{archived?.other ?? t("drafts:current")}</h3>
            {comparison("current")}
          </section>
        )}
      </div>
      {error && <Notice tone="warning">{error}</Notice>}
    </Dialog>
  );
}
