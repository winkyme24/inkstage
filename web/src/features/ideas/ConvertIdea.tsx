import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { fieldErrors } from "../../api/errors";
import { keys } from "../../api/keys";
import { Dialog } from "../../shared/Dialog";
import { Field, GrowingTextarea } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { useNotify } from "../../shell/notifications";
import { useProject } from "../../shell/project-context";
import type { Idea, IdeaStatus } from "./idea-helpers";
import {
  hasDraftText,
  ideaTextLimit,
  nodeTitleLimit,
  outcomeUnknown,
  useCompositionGuard,
  useDraftReloadVeto,
  useRefreshIdeas,
  visibleFailure,
} from "./idea-helpers";
import styles from "./Ideas.module.css";

type Step = "create" | "update" | "unknown";

export function ConvertIdea({
  idea,
  open,
  close,
}: {
  idea: Idea;
  open: boolean;
  close: (keepRecord: boolean) => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { id, writing_language: language } = useProject();
  const query = useQueryClient();
  const refresh = useRefreshIdeas();
  const notify = useNotify();
  const [title, setTitle] = useState(() =>
    Array.from(idea.text.trim().split(/\r?\n/u, 1)[0] ?? "")
      .slice(0, nodeTitleLimit)
      .join(""),
  );
  const [body, setBody] = useState(idea.text);
  const [choice, setChoice] = useState<IdeaStatus>(idea.status);
  const [step, setStep] = useState<Step>("create");
  const submitting = useRef(false);
  const guard = useCompositionGuard();
  useDraftReloadVeto(open && Boolean(title || body));
  function refreshOutline() {
    return query.invalidateQueries({
      queryKey: keys.projectData(id, "outline"),
    });
  }
  const convert = useMutation({
    async mutationFn() {
      if (step === "create") {
        try {
          await api.POST("/api/projects/{project_id}/outline/nodes", {
            params: { path: { project_id: id } },
            body: {
              title: title.trim(),
              body,
              pinned: false,
              state: "rough",
              unplaced: true,
            },
          });
        } catch (error) {
          if (outcomeUnknown(error)) {
            setStep("unknown");
            void refreshOutline();
          }
          throw error;
        }
        setStep("update");
        void refreshOutline();
      }
      if (choice !== idea.status) {
        await api.PATCH("/api/projects/{project_id}/ideas/{idea_id}", {
          params: { path: { project_id: id, idea_id: idea.id } },
          body: { status: choice },
        });
      }
    },
    onSuccess() {
      close(false);
      notify.saved();
    },
    async onSettled() {
      submitting.current = false;
      await refresh();
    },
  });
  const ready =
    !convert.isPending &&
    step !== "unknown" &&
    (step === "update" ||
      (hasDraftText(title, nodeTitleLimit) &&
        Array.from(body).length <= ideaTextLimit));
  const failure = visibleFailure(convert.error);
  const fields =
    failure && step === "create"
      ? fieldErrors(failure, i18n, ["title", "body"])
      : {};
  return (
    <Dialog
      title={t("ideas:convert")}
      open={open}
      onOpenChange={(next) => !next && close(step !== "create")}
      busy={convert.isPending}
    >
      <form
        className={styles.form}
        {...guard.events}
        onKeyDown={(event) => {
          if (
            guard.blocksEnter(event) &&
            !(event.target instanceof HTMLTextAreaElement)
          ) {
            event.preventDefault();
          }
        }}
        onSubmit={(event) => {
          event.preventDefault();
          if (!ready || guard.composing.current || submitting.current) return;
          submitting.current = true;
          convert.mutate();
        }}
      >
        <Field
          label={t("ideas:nodeTitle")}
          error={fields.title}
          control={(props) => (
            <input
              {...props}
              lang={language}
              value={title}
              readOnly={step !== "create" || convert.isPending}
              onChange={(event) => setTitle(event.target.value)}
            />
          )}
        />
        <Field
          label={t("ideas:nodeBody")}
          error={fields.body}
          manuscript
          control={(props) => (
            <GrowingTextarea
              {...props}
              lang={language}
              value={body}
              limit={ideaTextLimit}
              readOnly={step !== "create" || convert.isPending}
              onChange={setBody}
            />
          )}
        />
        <Field
          label={t("ideas:originalIdea")}
          control={(props) => (
            <select
              {...props}
              value={choice}
              disabled={step !== "create" || convert.isPending}
              onChange={(event) =>
                setChoice(
                  event.target.value === "loose" ? "loose" : "discarded",
                )
              }
            >
              <option value="loose">{t("ideas:keepIdea")}</option>
              <option value="discarded">{t("ideas:discardIdea")}</option>
            </select>
          )}
        />
        {step === "update" && failure && (
          <Notice tone="warning">
            <p>{t("ideas:conversionPartial")}</p>
            {failure.message}
          </Notice>
        )}
        {step !== "update" && failure && !Object.keys(fields).length && (
          <Notice tone="warning">{failure.message}</Notice>
        )}
        <div className={styles.actions}>
          <button
            type="button"
            disabled={convert.isPending}
            onClick={() => close(step !== "create")}
          >
            {step === "create" ? t("patterns:cancel") : t("patterns:close")}
          </button>
          {step !== "unknown" && (
            <button type="submit" disabled={!ready} className={styles.primary}>
              {step === "update"
                ? t("ideas:retryIdeaUpdate")
                : t("ideas:createNode")}
            </button>
          )}
        </div>
      </form>
    </Dialog>
  );
}
