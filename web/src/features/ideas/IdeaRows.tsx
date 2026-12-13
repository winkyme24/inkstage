import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import type { components } from "../../api/schema";
import { ConfirmDialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { useNotify } from "../../shell/notifications";
import { useProject } from "../../shell/project-context";
import type { Idea } from "./idea-helpers";
import {
  ideaPath,
  outcomeUnknown,
  useRefreshIdeas,
  visibleFailure,
} from "./idea-helpers";
import styles from "./Ideas.module.css";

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
}: {
  idea: Idea;
  convert: () => void;
  resuming: boolean;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const { id, writing_language: language } = useProject();
  const refresh = useRefreshIdeas();
  const notify = useNotify();
  const [deleting, setDeleting] = useState(false);
  const params = { path: { project_id: id, idea_id: idea.id } };
  const status = useMutation({
    mutationFn: () =>
      api.PATCH("/api/projects/{project_id}/ideas/{idea_id}", {
        params,
        body: { status: idea.status === "loose" ? "discarded" : "loose" },
      }),
    async onSuccess() {
      notify.saved();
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
      notify.saved();
      await refresh(true);
    },
    onError(error) {
      if (outcomeUnknown(error)) void refresh(true);
    },
  });
  const statusFailure = visibleFailure(status.error);
  const deleteFailure = visibleFailure(remove.error);
  return (
    <li className={styles.ideaRow}>
      <IdeaText idea={idea} />
      <div className={styles.rowFooter}>
        <ul
          className={styles.tags}
          lang={language}
          aria-label={t("ideas:tags")}
          role="list"
        >
          {idea.tags.map((tag) => (
            <li key={tag}>{tag}</li>
          ))}
        </ul>
        <div className={styles.actions}>
          <Link to={ideaPath(id, idea.id)}>{t("ideas:edit")}</Link>
          <button
            type="button"
            disabled={status.isPending}
            onClick={() => status.mutate()}
          >
            {idea.status === "loose"
              ? t("ideas:discard")
              : t("ideas:bringBack")}
          </button>
          <button type="button" onClick={convert}>
            {resuming ? t("ideas:finishConversion") : t("ideas:convert")}
          </button>
          <ConfirmDialog
            open={deleting}
            onOpenChange={(next) => {
              if (next) remove.reset();
              setDeleting(next);
            }}
            title={t("ideas:deleteTitle")}
            description={t("ideas:deleteDescription")}
            confirmLabel={t("ideas:delete")}
            destructive
            trigger={<button type="button">{t("ideas:delete")}</button>}
            onConfirm={async () => {
              try {
                await remove.mutateAsync();
              } catch {
                return false;
              }
            }}
          >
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
}: {
  idea: components["schemas"]["DeletedIdeaOutput"];
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { id } = useProject();
  const refresh = useRefreshIdeas();
  const notify = useNotify();
  const restore = useMutation({
    mutationFn: () =>
      api.POST("/api/projects/{project_id}/ideas/{idea_id}/restore", {
        params: { path: { project_id: id, idea_id: idea.id } },
      }),
    async onSuccess() {
      notify.saved();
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
    <li className={styles.ideaRow}>
      <IdeaText idea={idea} />
      <div className={styles.rowFooter}>
        <span className={styles.note}>{t("ideas:deletedAt", { time })}</span>
        <button
          type="button"
          disabled={restore.isPending}
          onClick={() => restore.mutate()}
        >
          {t("ideas:restore")}
        </button>
      </div>
      {failure && <Notice tone="warning">{failure.message}</Notice>}
    </li>
  );
}
