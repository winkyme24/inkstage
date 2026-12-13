import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useRef } from "react";
import { useTranslation } from "react-i18next";
import { fieldErrors } from "../../api/errors";
import { Dialog, DraftDialog } from "../../shared/Dialog";
import type { Draft, DraftStore } from "../../shared/draft-store";
import { Field, GrowingTextarea, TagInput } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { cacheConfirmedRecord } from "../../shared/record-cache";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import type { EditFields } from "./idea-drafts";
import {
  editResource,
  IdeaDraftFeedback,
  sendEdit,
  useIdeaDraft,
  useIdeaDraftStore,
  withPendingTag,
} from "./idea-drafts";
import type { Idea } from "./idea-helpers";
import {
  hasDraftText,
  ideaTextLimit,
  outcomeUnknown,
  useCompositionGuard,
  useRefreshIdeas,
  visibleFailure,
} from "./idea-helpers";
import { ideasKey } from "./keys";
import styles from "./Ideas.module.css";

function EditForm({
  idea,
  close,
  saved,
  store,
}: {
  idea: Idea;
  close: () => void;
  saved: () => void;
  store: DraftStore;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { id, writing_language: language } = useProject();
  const refresh = useRefreshIdeas();
  const initial = {
    text: idea.text,
    tags: idea.tags,
    pendingTag: "",
    baseText: idea.text,
    baseTags: idea.tags,
  };
  const draft = useIdeaDraft<EditFields>(
    store,
    editResource,
    idea.id,
    t("ideas:edit"),
  );
  const value = { ...initial, ...draft.draft?.fields };
  const cache = useQueryClient();
  const input = useRef<HTMLTextAreaElement>(null);
  const submitting = useRef(false);
  const form = useId();
  const composition = useCompositionGuard();
  const save = useMutation({
    mutationFn: (snapshot: Draft<EditFields>) =>
      draft.save(snapshot, async () => {
        const confirmed = await sendEdit(api, id, idea.id, snapshot);
        if (confirmed)
          cacheConfirmedRecord(cache, ideasKey.detail(id, idea.id), confirmed);
      }),
    async onSuccess() {
      saved();
      close();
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
  const errors = failure ? fieldErrors(failure, i18n, ["text", "tags"]) : {};
  const nextTags = withPendingTag(value.tags, value.pendingTag);
  const tagsInvalid =
    nextTags.length > 20 || nextTags.some((tag) => !hasDraftText(tag, 50));
  const changed =
    value.text !== value.baseText ||
    JSON.stringify(nextTags) !== JSON.stringify(value.baseTags);
  const ready = Boolean(
    draft.draft &&
    changed &&
    hasDraftText(value.text, ideaTextLimit) &&
    !tagsInvalid &&
    !save.isPending,
  );
  function update(change: Partial<EditFields>) {
    draft.write({ ...initial, ...draft.current.current?.fields, ...change });
    if (save.isError) save.reset();
  }

  return (
    <DraftDialog
      title={t("ideas:edit")}
      open
      onOpenChange={(open) => !open && close()}
      busy={save.isPending}
      initialFocus={input}
      dirty={Boolean(draft.draft)}
      discard={draft.clear}
      actions={
        <PrimaryAction type="submit" form={form} disabled={!ready}>
          {save.isPending ? t("patterns:saving") : t("patterns:save")}
        </PrimaryAction>
      }
    >
      <form
        id={form}
        className={styles.form}
        {...composition.events}
        onKeyDown={(event) => {
          if (
            composition.blocksEnter(event) &&
            !(event.target instanceof HTMLTextAreaElement)
          )
            event.preventDefault();
        }}
        onSubmit={(event) => {
          event.preventDefault();
          const snapshot = draft.current.current;
          if (
            !snapshot ||
            !ready ||
            composition.composing.current ||
            submitting.current
          )
            return;
          submitting.current = true;
          save.mutate(snapshot);
        }}
      >
        <IdeaDraftFeedback draft={draft} fallback={initial} />
        {draft.draft && !save.isPending && (
          <p className={styles.note} role="status">
            {t("patterns:unsaved")}
          </p>
        )}
        <Field
          label={t("ideas:text")}
          error={errors.text}
          manuscript
          control={(props) => (
            <GrowingTextarea
              {...props}
              ref={input}
              lang={language}
              value={value.text}
              limit={ideaTextLimit}
              readOnly={save.isPending}
              onChange={(text) => update({ text })}
            />
          )}
        />
        <TagInput
          label={t("ideas:tags")}
          tags={value.tags}
          draft={value.pendingTag}
          onDraftChange={(pendingTag) => update({ pendingTag })}
          onChange={(tags) => update({ tags, pendingTag: "" })}
          disabled={save.isPending}
          error={
            errors.tags ?? (tagsInvalid ? t("ideas:tagLimits") : undefined)
          }
        />
        {failure && !Object.keys(errors).length && (
          <Notice tone="warning">{failure.message}</Notice>
        )}
        {!save.isPending && !save.isError && draft.draft?.failed && (
          <Notice tone="warning">{t("drafts:autosavePaused")}</Notice>
        )}
      </form>
    </DraftDialog>
  );
}

export function IdeaEdit({
  ideaId,
  close,
  saved,
}: {
  ideaId: string;
  close: () => void;
  saved: () => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const store = useIdeaDraftStore();
  const refresh = useRefreshIdeas();
  const { id } = useProject();
  const query = useQuery({
    queryKey: ideasKey.detail(id, ideaId),
    refetchOnMount: "always",
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects/{project_id}/ideas/{idea_id}", {
          params: { path: { project_id: id, idea_id: ideaId } },
          signal,
        })
      ).data,
  });
  const failure = visibleFailure(query.error);
  if (store && query.data && failure?.status !== 404) {
    return (
      <EditForm
        key={ideaId}
        idea={query.data}
        store={store}
        close={close}
        saved={saved}
      />
    );
  }
  return (
    <Dialog
      title={t("ideas:edit")}
      open
      onOpenChange={(open) => !open && close()}
    >
      {failure?.status === 404 ? (
        <Notice
          tone="warning"
          action={
            <QuietAction
              type="button"
              onClick={() => {
                void refresh();
                close();
              }}
            >
              {t("ideas:refreshPool")}
            </QuietAction>
          }
        >
          {t("ideas:ideaGone")}
        </Notice>
      ) : failure ? (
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
