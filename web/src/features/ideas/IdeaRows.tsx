import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import type { MouseEvent } from "react";
import { useTranslation } from "react-i18next";
import type { components } from "../../api/schema";
import { QuietAction, QuietLink } from "../../shared/Actions";
import { ConfirmDialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import type { Idea } from "./idea-helpers";
import {
  ideaPath,
  outcomeUnknown,
  useRefreshIdeas,
  visibleFailure,
} from "./idea-helpers";
import styles from "./Ideas.module.css";

type RowActions = {
  allowAction: (action: string, event: MouseEvent) => boolean;
  receipt: (message: string, changedId: string) => void;
};

function IdeaText({ idea }: { idea: Idea }) {
  const { t } = useTranslation();
  const { writing_language: language } = useProject();
  return (
    <>
      <p className={styles.manuscript} lang={language}>
        {idea.text}
      </p>
      {idea.verification && (
        <section>
          <h2>{t("ideas:verification")}</h2>
          <pre className={styles.verification} lang={language}>
            {JSON.stringify(idea.verification, null, 2)}
          </pre>
        </section>
      )}
    </>
  );
}

export function IdeaRow({
  idea,
  convert,
  resuming,
  allowAction,
  receipt,
}: {
  idea: Idea;
  convert: () => void;
  resuming: boolean;
} & RowActions) {
  const { t } = useTranslation();
  const api = useApi();
  const { id, writing_language: language } = useProject();
  const refresh = useRefreshIdeas();
  const [deleting, setDeleting] = useState(false);
  const params = { path: { project_id: id, idea_id: idea.id } };
  const status = useMutation({
    mutationFn: () =>
      api.PATCH("/api/projects/{project_id}/ideas/{idea_id}", {
        params,
        body: { status: idea.status === "loose" ? "discarded" : "loose" },
      }),
    async onSuccess() {
      receipt(
        idea.status === "loose" ? t("ideas:discarded") : t("ideas:broughtBack"),
        idea.id,
      );
      await refresh();
    },
    onError(error) {
      if (outcomeUnknown(error)) void refresh();
    },
  });
  const remove = useMutation({
    mutationFn: () =>
      api.DELETE("/api/projects/{project_id}/ideas/{idea_id}", { params }),
    async onSuccess() {
      setDeleting(false);
      receipt(t("ideas:deleted"), idea.id);
      await refresh(true);
    },
    onError(error) {
      if (outcomeUnknown(error)) void refresh(true);
    },
  });
  const statusFailure = visibleFailure(status.error);
  const deleteFailure = visibleFailure(remove.error);
  return (
    <li className={styles.ideaRow} data-idea-row="">
      <IdeaText idea={idea} />
      <div className={styles.rowFooter}>
        <ul
          className={styles.tags}
          lang={language}
          aria-label={t("ideas:tags")}
          role="list"
        >
          {idea.tags.map((tag, index) => (
            <li key={tag}>
              {index > 0 && <span aria-hidden="true">· </span>}
              {tag}
            </li>
          ))}
        </ul>
        <div className={styles.actions}>
          <QuietLink to={ideaPath(id, idea.id)} aria-label={t("ideas:edit")}>
            {t("ideas:editShort")}
          </QuietLink>
          <QuietAction
            disabled={status.isPending}
            onClick={(event) => {
              if (allowAction(idea.status, event)) status.mutate();
            }}
          >
            {idea.status === "loose"
              ? t("ideas:discard")
              : t("ideas:bringBack")}
          </QuietAction>
          <QuietAction onClick={convert}>
            {resuming ? t("ideas:resumeConversion") : t("ideas:convert")}
          </QuietAction>
          <ConfirmDialog
            open={deleting}
            onOpenChange={(next) => {
              if (next) remove.reset();
              setDeleting(next);
            }}
            title={t("ideas:deleteTitle")}
            confirmLabel={t("ideas:delete")}
            destructive
            trigger={
              <QuietAction destructive aria-label={t("ideas:delete")}>
                {t("ideas:deleteShort")}
              </QuietAction>
            }
            onConfirm={async () => {
              try {
                await remove.mutateAsync();
              } catch {
                return false;
              }
            }}
          >
            <Notice tone="warning" density="compact">
              {t("ideas:deleteDescription")}
            </Notice>
            {deleteFailure && (
              <Notice tone="warning">{deleteFailure.message}</Notice>
            )}
          </ConfirmDialog>
        </div>
      </div>
      {statusFailure && <Notice tone="warning">{statusFailure.message}</Notice>}
    </li>
  );
}

export function DeletedIdeaRow({
  idea,
  allowAction,
  receipt,
}: {
  idea: components["schemas"]["DeletedIdeaOutput"];
} & RowActions) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { id } = useProject();
  const refresh = useRefreshIdeas();
  const restore = useMutation({
    mutationFn: () =>
      api.POST("/api/projects/{project_id}/ideas/{idea_id}/restore", {
        params: { path: { project_id: id, idea_id: idea.id } },
      }),
    async onSuccess() {
      receipt(t("ideas:restored"), idea.id);
      await refresh(true);
    },
    onError(error) {
      if (outcomeUnknown(error)) void refresh(true);
    },
  });
  const failure = visibleFailure(restore.error);
  const time = new Intl.DateTimeFormat(i18n.resolvedLanguage ?? i18n.language, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(idea.deleted_at));
  return (
    <li className={styles.ideaRow} data-idea-row="">
      <IdeaText idea={idea} />
      <div className={styles.rowFooter}>
        <span className={styles.note}>{t("ideas:deletedAt", { time })}</span>
        <QuietAction
          disabled={restore.isPending}
          onClick={(event) => {
            if (allowAction("restore", event)) restore.mutate();
          }}
        >
          {t("ideas:restore")}
        </QuietAction>
      </div>
      {failure && <Notice tone="warning">{failure.message}</Notice>}
    </li>
  );
}
