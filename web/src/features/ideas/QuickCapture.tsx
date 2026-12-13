import { useMutation } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { fieldErrors } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { Dialog } from "../../shared/Dialog";
import { GrowingTextarea } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { SavedReceipt, useSavedReceipt } from "../../shared/SavedReceipt";
import type { Draft, DraftStore } from "../../shared/draft-store";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import {
  hasDraftText,
  ideaTextLimit,
  outcomeUnknown,
  useCompositionGuard,
  useRefreshIdeas,
  visibleFailure,
} from "./idea-helpers";
import {
  captureResource,
  IdeaDraftFeedback,
  sendCapture,
  useIdeaDraft,
  useIdeaDraftStore,
} from "./idea-drafts";
import styles from "./Ideas.module.css";

export function QuickCapture(props: {
  inHeader?: boolean;
  visible?: boolean;
  filtered?: boolean;
}) {
  const store = useIdeaDraftStore();
  return store ? <CaptureForm store={store} {...props} /> : null;
}

function CaptureForm({
  store,
  inHeader = false,
  visible = true,
  filtered = false,
}: {
  store: DraftStore;
  inHeader?: boolean;
  visible?: boolean;
  filtered?: boolean;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { id, writing_language: language } = useProject();
  const refresh = useRefreshIdeas();
  const input = useRef<HTMLTextAreaElement>(null);
  const formId = useId();
  const inputId = useId();
  const hintId = useId();
  const [open, setOpen] = useState(false);
  const receipt = useSavedReceipt();
  const submitting = useRef(false);
  const draft = useIdeaDraft<{ text: string }>(
    store,
    captureResource,
    inHeader ? "header" : "page",
    t("ideas:quickCapture"),
  );
  const text = draft.draft?.fields.text ?? "";
  const composition = useCompositionGuard();
  const visibleView = useRef(visible);
  useEffect(() => {
    if (visibleView.current && !visible) receipt.clear();
    visibleView.current = visible;
  }, [receipt, visible]);
  const save = useMutation({
    mutationFn: (snapshot: Draft<{ text: string }>) =>
      draft.save(snapshot, () => sendCapture(api, id, snapshot)),
    async onSuccess() {
      setOpen(false);
      if (visibleView.current) receipt.saved();
      await refresh();
    },
    onError(error) {
      if (outcomeUnknown(error)) void refresh();
    },
    onSettled() {
      submitting.current = false;
    },
  });
  const failure = visibleFailure(save.error);
  const textError = failure
    ? fieldErrors(failure, i18n, ["text"]).text
    : undefined;
  const ready = !save.isPending && hasDraftText(text, ideaTextLimit);
  function submit() {
    const snapshot = draft.current.current;
    if (
      !snapshot ||
      !ready ||
      composition.composing.current ||
      submitting.current
    )
      return;
    submitting.current = true;
    receipt.clear();
    save.mutate(snapshot);
  }

  const saveButton = (
    <PrimaryAction type="submit" form={formId} disabled={!ready}>
      {save.isPending ? t("patterns:saving") : t("patterns:save")}
    </PrimaryAction>
  );
  let message = failure && !textError ? failure.message : undefined;
  if (!save.isPending && !save.isError) {
    if (draft.draft?.retryRequired) message = t("ideas:checkLastSave");
    else if (draft.draft?.failed) message = t("drafts:autosavePaused");
  }
  const count = Array.from(text).length;
  const form = (
    <form
      id={formId}
      className={styles.capture}
      {...composition.events}
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <IdeaDraftFeedback draft={draft} fallback={{ text: "" }} />
      <label className={styles.visuallyHidden} htmlFor={inputId}>
        {t("ideas:captureField")}
      </label>
      <div className={styles.captureControls}>
        <GrowingTextarea
          id={inputId}
          ref={input}
          name="text"
          variant="compact"
          lang={language}
          value={text}
          readOnly={save.isPending}
          aria-describedby={hintId}
          aria-invalid={textError ? true : undefined}
          onChange={(next) => {
            if (next) draft.write({ text: next });
            else draft.clear();
            receipt.clear();
            if (save.isError) save.reset();
          }}
          onKeyDown={(event) => {
            if (composition.blocksEnter(event)) return;
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              if (!event.repeat) submit();
            }
          }}
        />
        {!inHeader && saveButton}
      </div>
      <div id={hintId} className={styles.captureHint}>
        {inHeader && <span>{t("ideas:captureKeys")}</span>}
        {count >= 3600 && (
          <span>
            {t("patterns:characterCount", {
              length: count,
              limit: ideaTextLimit,
            })}
          </span>
        )}
        {textError && <p role="alert">{textError}</p>}
      </div>
      {message && <Notice tone="warning">{message}</Notice>}
    </form>
  );

  if (!inHeader)
    return (
      <>
        <div hidden={!visible}>{form}</div>
        {!visible && failure && (
          <Notice tone="warning">
            {t("ideas:pendingCaptureFailed")} {failure.message}
          </Notice>
        )}
        {visible && filtered && receipt.revision !== undefined ? (
          <p className={styles.receipt} role="status">
            {t("ideas:capturedFiltered")}
          </p>
        ) : (
          <SavedReceipt revision={visible ? receipt.revision : undefined} />
        )}
      </>
    );
  return (
    <div className={styles.headerCapture}>
      <Dialog
        title={t("ideas:captureTitle")}
        open={open}
        onOpenChange={(next) => {
          if (next) receipt.clear();
          setOpen(next);
        }}
        busy={save.isPending}
        initialFocus={input}
        trigger={
          <button type="button" className={styles.headerAction}>
            <span aria-hidden="true">＋ </span>
            {t("ideas:quickCapture")}
          </button>
        }
        actions={
          <>
            <QuietAction
              disabled={save.isPending}
              onClick={() => setOpen(false)}
            >
              {t("patterns:cancel")}
            </QuietAction>
            {saveButton}
          </>
        }
      >
        {form}
      </Dialog>
      <SavedReceipt revision={open ? undefined : receipt.revision} onHeader />
    </div>
  );
}

export function HeaderIdeaCapture() {
  return <QuickCapture inHeader />;
}
