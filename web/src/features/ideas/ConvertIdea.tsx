import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { fieldErrors } from "../../api/errors";
import { keys } from "../../api/keys";
import { Dialog } from "../../shared/Dialog";
import type { DraftStore } from "../../shared/draft-store";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import {
  conversionResource,
  IdeaDraftFeedback,
  useIdeaDraft,
  useIdeaDraftStore,
} from "./idea-drafts";
import type { Idea, IdeaStatus } from "./idea-helpers";
import {
  hasDraftText,
  ideaTextLimit,
  nodeTitleLimit,
  outcomeUnknown,
  useCompositionGuard,
  useRefreshIdeas,
  visibleFailure,
} from "./idea-helpers";
import styles from "./Ideas.module.css";

type Step = "create" | "update" | "unknown";
type Conversion = {
  title: string;
  body: string;
  choice: IdeaStatus;
  step: Step;
};
type ConvertProps = {
  idea: Idea;
  open: boolean;
  close: (keepRecord: boolean) => void;
  saved: () => void;
};

export function ConvertIdea(props: ConvertProps) {
  const store = useIdeaDraftStore();
  return store ? <ConversionForm {...props} store={store} /> : null;
}

function ConversionForm({
  idea,
  open,
  close,
  saved,
  store,
}: ConvertProps & { store: DraftStore }) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { id, writing_language: language } = useProject();
  const query = useQueryClient();
  const refresh = useRefreshIdeas();
  const submitting = useRef(false);
  const guard = useCompositionGuard();
  const form = useId();
  const draft = useIdeaDraft<Conversion>(
    store,
    conversionResource,
    idea.id,
    t("ideas:convert"),
  );
  const initial: Conversion = {
    title: Array.from(idea.text.trim().split(/\r?\n/u, 1)[0] ?? "")
      .slice(0, nodeTitleLimit)
      .join(""),
    body: idea.text,
    choice: idea.status,
    step: "create",
  };
  const value = { ...initial, ...draft.draft?.fields };
  const { title, body, choice, step } = value;
  function refreshOutline() {
    return query.invalidateQueries({
      queryKey: keys.projectData(id, "outline"),
    });
  }

  const convert = useMutation({
    async mutationFn() {
      if (step === "create") {
        // If the document closes during the POST, the next window must verify the outcome.
        draft.write({ ...value, step: "unknown" });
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
          if (
            outcomeUnknown(error) ||
            (error instanceof Error && error.name === "AbortError")
          )
            void refreshOutline();
          else draft.write({ ...value, step: "create" });
          throw error;
        }
        draft.write({ ...value, step: "update" });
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
      draft.clear();
      close(false);
      saved();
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
      actions={
        <>
          <button
            type="button"
            className={styles.quiet}
            disabled={convert.isPending}
            onClick={() => close(step !== "create")}
          >
            {step === "create" ? t("patterns:cancel") : t("patterns:close")}
          </button>
          {step === "unknown" && !convert.isPending ? (
            <button
              type="button"
              className={styles.quiet}
              onClick={() => {
                draft.write({ ...value, step: "create" });
                convert.reset();
              }}
            >
              {t("ideas:confirmedNoNode")}
            </button>
          ) : (
            <button
              type="submit"
              form={form}
              disabled={!ready}
              className={styles.primary}
            >
              {step === "update"
                ? t("ideas:retryIdeaUpdate")
                : t("ideas:createNode")}
            </button>
          )}
        </>
      }
    >
      <form
        id={form}
        className={styles.form}
        {...guard.events}
        onKeyDown={(event) => {
          if (
            guard.blocksEnter(event) &&
            !(event.target instanceof HTMLTextAreaElement)
          )
            event.preventDefault();
        }}
        onSubmit={(event) => {
          event.preventDefault();
          if (!ready || guard.composing.current || submitting.current) return;
          submitting.current = true;
          convert.mutate();
        }}
      >
        <IdeaDraftFeedback draft={draft} fallback={initial} />
        <Field
          label={t("ideas:nodeTitle")}
          error={fields.title}
          hint={
            Array.from(title).length > nodeTitleLimit
              ? t("patterns:characterCount", {
                  length: Array.from(title).length,
                  limit: nodeTitleLimit,
                })
              : undefined
          }
          control={(props) => (
            <input
              {...props}
              lang={language}
              value={title}
              readOnly={step !== "create" || convert.isPending}
              onChange={(event) =>
                draft.write({ ...value, title: event.target.value })
              }
            />
          )}
        />
        <Field
          label={t("ideas:nodeBody")}
          error={fields.body}
          hint={
            Array.from(body).length > ideaTextLimit
              ? t("patterns:characterCount", {
                  length: Array.from(body).length,
                  limit: ideaTextLimit,
                })
              : undefined
          }
          control={(props) => (
            <textarea
              {...props}
              className={styles.compactText}
              rows={1}
              lang={language}
              value={body}
              readOnly={step !== "create" || convert.isPending}
              onChange={(event) =>
                draft.write({ ...value, body: event.target.value })
              }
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
                draft.write({
                  ...value,
                  choice:
                    event.target.value === "loose" ? "loose" : "discarded",
                })
              }
            >
              <option value="loose">{t("ideas:keepIdea")}</option>
              <option value="discarded">{t("ideas:discardIdea")}</option>
            </select>
          )}
        />
        {step === "update" && !convert.isPending && (
          <Notice tone="warning">
            <p>{t("ideas:conversionPartial")}</p>
            {failure?.message}
          </Notice>
        )}
        {step === "unknown" && !convert.isPending && (
          <Notice
            tone="warning"
            action={
              <Link className={styles.quiet} to={`/p/${id}`}>
                {t("ideas:checkOutline")}
              </Link>
            }
          >
            {t("ideas:unknownNode", { title })}
          </Notice>
        )}
        {step === "create" && failure && !Object.keys(fields).length && (
          <Notice tone="warning">{failure.message}</Notice>
        )}
      </form>
    </Dialog>
  );
}
