import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { fieldErrors } from "../../api/errors";
import { Dialog } from "../../shared/Dialog";
import { Field, GrowingTextarea } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { useNotify } from "../../shell/notifications";
import { useProject } from "../../shell/project-context";
import {
  hasDraftText,
  ideaTextLimit,
  outcomeUnknown,
  useCompositionGuard,
  useDraftReloadVeto,
  useRefreshIdeas,
  visibleFailure,
} from "./idea-helpers";
import styles from "./Ideas.module.css";

export function QuickCapture({ inHeader = false }: { inHeader?: boolean }) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { id, writing_language: language } = useProject();
  const refresh = useRefreshIdeas();
  const notify = useNotify();
  const input = useRef<HTMLTextAreaElement>(null);
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const composition = useCompositionGuard();
  useDraftReloadVeto(Boolean(text));
  const save = useMutation({
    mutationFn: (value: string) =>
      api.POST("/api/projects/{project_id}/ideas", {
        params: { path: { project_id: id } },
        body: { text: value.trim() },
      }),
    async onSuccess() {
      setText("");
      setOpen(false);
      notify.saved();
      await refresh();
    },
    onError(error) {
      if (outcomeUnknown(error)) void refresh();
    },
  });
  const failure = visibleFailure(save.error);
  const textError = failure
    ? fieldErrors(failure, i18n, ["text"]).text
    : undefined;
  const ready = !save.isPending && hasDraftText(text, ideaTextLimit);
  function submit() {
    if (ready && !composition.composing.current) save.mutate(text);
  }

  const form = (
    <form
      className={styles.capture}
      {...composition.events}
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <Field
        label={t("ideas:captureField")}
        hint={t("ideas:captureKeys")}
        error={textError}
        manuscript
        control={(props) => (
          <GrowingTextarea
            {...props}
            ref={input}
            lang={language}
            value={text}
            limit={ideaTextLimit}
            readOnly={save.isPending}
            onChange={(next) => {
              setText(next);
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
        )}
      />
      <button type="submit" className={styles.primary} disabled={!ready}>
        {save.isPending ? t("patterns:saving") : t("patterns:save")}
      </button>
      {failure && !textError && (
        <Notice tone="warning">{failure.message}</Notice>
      )}
    </form>
  );

  if (!inHeader) return form;
  return (
    <Dialog
      title={t("ideas:quickCapture")}
      open={open}
      onOpenChange={setOpen}
      busy={save.isPending}
      initialFocus={input}
      trigger={
        <button type="button" className={styles.headerAction}>
          {t("ideas:quickCapture")}
        </button>
      }
    >
      {form}
    </Dialog>
  );
}

export function HeaderIdeaCapture() {
  return <QuickCapture inHeader />;
}
