import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { fieldErrors } from "../../api/errors";
import { Dialog } from "../../shared/Dialog";
import { Field, GrowingTextarea, TagInput } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { useApi } from "../../shell/api-context";
import { useNotify } from "../../shell/notifications";
import { useProject } from "../../shell/project-context";
import type { Idea } from "./idea-helpers";
import {
  hasDraftText,
  ideaTextLimit,
  outcomeUnknown,
  useCompositionGuard,
  useDraftReloadVeto,
  useRefreshIdeas,
  visibleFailure,
} from "./idea-helpers";
import { ideasKey } from "./keys";
import styles from "./Ideas.module.css";

function EditForm({ idea, close }: { idea: Idea; close: () => void }) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { id, writing_language: language } = useProject();
  const refresh = useRefreshIdeas();
  const notify = useNotify();
  const [draft, setDraft] = useState(() => ({
    text: idea.text,
    tags: idea.tags,
  }));
  const [tagDraft, setTagDraft] = useState("");
  const guard = useCompositionGuard();
  useDraftReloadVeto(
    draft.text !== idea.text || draft.tags !== idea.tags || Boolean(tagDraft),
  );

  const save = useMutation({
    mutationFn: () =>
      api.PATCH("/api/projects/{project_id}/ideas/{idea_id}", {
        params: { path: { project_id: id, idea_id: idea.id } },
        body: { text: draft.text, tags: draft.tags },
      }),
    async onSuccess() {
      close();
      notify.saved();
      await refresh();
    },
    onError(error) {
      if (outcomeUnknown(error)) void refresh();
    },
  });
  const failure = visibleFailure(save.error);
  const fields = failure ? fieldErrors(failure, i18n, ["text", "tags"]) : {};
  return (
    <Dialog
      title={t("ideas:edit")}
      open
      onOpenChange={(open) => !open && close()}
      busy={save.isPending}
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
          if (
            !guard.composing.current &&
            !save.isPending &&
            hasDraftText(draft.text, ideaTextLimit)
          ) {
            save.mutate();
          }
        }}
      >
        <Field
          label={t("ideas:text")}
          error={fields.text}
          manuscript
          control={(props) => (
            <GrowingTextarea
              {...props}
              lang={language}
              value={draft.text}
              limit={ideaTextLimit}
              readOnly={save.isPending}
              onChange={(text) =>
                setDraft((previous) => ({ ...previous, text }))
              }
            />
          )}
        />
        <TagInput
          label={t("ideas:tags")}
          tags={draft.tags}
          draft={tagDraft}
          onDraftChange={setTagDraft}
          onChange={(tags) => setDraft((previous) => ({ ...previous, tags }))}
          disabled={save.isPending}
          error={fields.tags}
        />
        {failure && !Object.keys(fields).length && (
          <Notice tone="warning">{failure.message}</Notice>
        )}
        <div className={styles.actions}>
          <button type="button" onClick={close} disabled={save.isPending}>
            {t("patterns:cancel")}
          </button>
          <button
            type="submit"
            className={styles.primary}
            disabled={
              save.isPending || !hasDraftText(draft.text, ideaTextLimit)
            }
          >
            {save.isPending ? t("patterns:saving") : t("patterns:save")}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

export function IdeaEdit({
  ideaId,
  close,
}: {
  ideaId: string;
  close: () => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const { id } = useProject();
  const query = useQuery({
    queryKey: ideasKey.detail(id, ideaId),
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects/{project_id}/ideas/{idea_id}", {
          params: { path: { project_id: id, idea_id: ideaId } },
          signal,
        })
      ).data,
  });
  if (query.data)
    return <EditForm key={ideaId} idea={query.data} close={close} />;
  const failure = visibleFailure(query.error);
  return (
    <Dialog
      title={t("ideas:edit")}
      open
      onOpenChange={(open) => !open && close()}
    >
      {failure ? (
        <ErrorState
          heading="h3"
          message={failure.message}
          retry={() => void query.refetch()}
        />
      ) : (
        <LoadingState />
      )}
    </Dialog>
  );
}
