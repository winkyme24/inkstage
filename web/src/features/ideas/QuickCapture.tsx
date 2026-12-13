import { useMutation } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { fieldErrors } from "../../api/errors";
import { Dialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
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
  const [saved, setSaved] = useState(false);
  const submitting = useRef(false);
  const draft = useIdeaDraft<{ text: string }>(
    store,
    captureResource,
    inHeader ? "header" : "page",
    t("ideas:quickCapture"),
  );
  const text = draft.draft?.fields.text ?? "";
  const composition = useCompositionGuard();
  useEffect(() => {
    if (!visible) setSaved(false);
  }, [visible]);
  const save = useMutation({
    mutationFn: (snapshot: Draft<{ text: string }>) =>
      draft.save(snapshot, () => sendCapture(api, id, snapshot)),
    async onSuccess() {
      setOpen(false);
      setSaved(true);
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
    setSaved(false);
    save.mutate(snapshot);
  }

  const saveButton = (
    <button
      type="submit"
      form={formId}
      className={styles.primary}
      disabled={!ready}
    >
      {save.isPending ? t("patterns:saving") : t("patterns:save")}
    </button>
  );
  const message =
    failure && !textError
      ? failure.message
      : !save.isPending && !save.isError && draft.draft?.retryRequired
        ? t("ideas:checkLastSave")
        : undefined;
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
        <textarea
          id={inputId}
          ref={input}
          name="text"
          rows={1}
          lang={language}
          value={text}
          readOnly={save.isPending}
          aria-describedby={hintId}
          aria-invalid={textError ? true : undefined}
          onChange={(event) => {
            const next = event.target.value;
            if (next) draft.write({ text: next });
            else draft.clear();
            setSaved(false);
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
        {visible && saved && (
          <p className={styles.receipt} role="status">
            {filtered ? t("ideas:capturedFiltered") : t("ideas:captured")}
          </p>
        )}
      </>
    );
  return (
    <div className={styles.headerCapture}>
      <Dialog
        title={t("ideas:quickCapture")}
        open={open}
        onOpenChange={(next) => {
          if (next) setSaved(false);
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
            <button
              type="button"
              className={styles.quiet}
              disabled={save.isPending}
              onClick={() => setOpen(false)}
            >
              {t("patterns:cancel")}
            </button>
            {saveButton}
          </>
        }
      >
        {form}
      </Dialog>
      {saved && !open && (
        <span className={styles.headerReceipt} role="status">
          {t("ideas:captured")}
        </span>
      )}
    </div>
  );
}

export function HeaderIdeaCapture() {
  return <QuickCapture inHeader />;
}
