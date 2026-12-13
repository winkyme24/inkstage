import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { fieldErrors } from "../../api/errors";
import { Dialog, DraftDialog } from "../../shared/Dialog";
import { ConflictDialog } from "../../shared/ConflictDialog";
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
  IdeaEditConflict,
  IdeaDraftFeedback,
  loadIdea,
  prepareIdeaEdit,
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
  const [conflict, setConflict] = useState<IdeaEditConflict>();
  const form = useId();
  const composition = useCompositionGuard();
  const save = useMutation({
    async mutationFn({
      snapshot,
      compared,
    }: {
      snapshot: Draft<EditFields>;
      compared?: Idea;
    }) {
      async function write() {
        const { latest, body } = await prepareIdeaEdit(
          api,
          id,
          idea.id,
          snapshot,
          t("drafts:resolveConflict"),
          compared,
        );
        await draft.save(snapshot, async () => {
          const confirmed = Object.keys(body).length
            ? (
                await api.PATCH("/api/projects/{project_id}/ideas/{idea_id}", {
                  params: { path: { project_id: id, idea_id: idea.id } },
                  body,
                })
              ).data
            : latest;
          if (!confirmed) throw new Error("Missing saved idea");
          cacheConfirmedRecord(cache, ideasKey.detail(id, idea.id), confirmed);
        });
      }
      return navigator.locks
        ? navigator.locks.request(`inkstage:idea:${id}:${idea.id}`, write)
        : write();
    },
    async onSuccess() {
      saved();
      close();
      await refresh();
    },
    onError(error) {
      if (error instanceof IdeaEditConflict) setConflict(error);
      if (outcomeUnknown(error)) void refresh();
    },
    onSettled() {
      submitting.current = false;
    },
  });
  const failure = conflict ? undefined : visibleFailure(save.error);
  const errors = failure ? fieldErrors(failure, i18n, ["text", "tags"]) : {};
  const nextTags = withPendingTag(value.tags, value.pendingTag);
  const tagsInvalid =
    nextTags.length > 20 || nextTags.some((tag) => !hasDraftText(tag, 50));
  const changedText = value.text !== value.baseText;
  const changedTags =
    JSON.stringify(nextTags) !== JSON.stringify(value.baseTags);
  const ready = Boolean(
    draft.draft &&
    (changedText || changedTags) &&
    hasDraftText(value.text, ideaTextLimit) &&
    !tagsInvalid &&
    !save.isPending,
  );
  function update(change: Partial<EditFields>) {
    draft.write({ ...initial, ...draft.current.current?.fields, ...change });
    if (save.isError) save.reset();
  }

  return (
    <>
      <DraftDialog
        title={t("ideas:edit")}
        open={!conflict}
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
            save.mutate({ snapshot });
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
      {conflict && (
        <ConflictDialog
          lang={language}
          fields={[
            ...(changedText
              ? [
                  {
                    label: t("ideas:text"),
                    mine: value.text,
                    current: conflict.latest.text,
                  },
                ]
              : []),
            ...(changedTags
              ? [
                  {
                    label: t("ideas:tags"),
                    mine: nextTags.join(", "),
                    current: conflict.latest.tags.join(", "),
                  },
                ]
              : []),
          ]}
          onClose={() => {
            setConflict(undefined);
            save.reset();
          }}
          keepCurrent={() => {
            if (!draft.clear()) throw new Error("Draft could not be cleared");
            close();
            void refresh();
          }}
          keepMine={async () => {
            const snapshot = draft.current.current;
            if (snapshot)
              await save.mutateAsync({ snapshot, compared: conflict.latest });
          }}
        />
      )}
    </>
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
  const [opened, setOpened] = useState(false);
  const query = useQuery({
    queryKey: ideasKey.detail(id, ideaId),
    refetchOnMount: "always",
    queryFn: ({ signal }) => loadIdea(api, id, ideaId, signal),
  });
  const fresh = query.isFetchedAfterMount && query.isSuccess;
  useEffect(() => {
    if (fresh) setOpened(true);
  }, [fresh]);
  const failure = visibleFailure(query.error);
  if (store && query.data && (opened || fresh)) {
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
