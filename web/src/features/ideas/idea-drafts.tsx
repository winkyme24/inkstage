import { QuietAction } from "../../shared/Actions";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import type { Api } from "../../api/client";
import { ApiError } from "../../api/errors";
import { Notice } from "../../shared/Notice";
import { getDraftStore } from "../../shared/draft-store";
import type { Draft, DraftFields, DraftStore } from "../../shared/draft-store";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { hasDraftText, ideaTextLimit, useRefreshIdeas } from "./idea-helpers";
import type { Idea } from "./idea-helpers";

export const captureResource = "idea-capture";
export const editResource = "idea-edit";
export const conversionResource = "idea-conversion";

type CaptureFields = { text: string };
export type EditFields = {
  text: string;
  tags: string[];
  pendingTag: string;
  baseText: string;
  baseTags: string[];
};

export function useIdeaDraftStore() {
  const [store, setStore] = useState<DraftStore>();
  useEffect(() => {
    let mounted = true;
    void getDraftStore().then((loaded) => {
      if (mounted) setStore(loaded);
    });
    return () => {
      mounted = false;
    };
  }, []);
  return store;
}

export function useIdeaDraft<T extends DraftFields>(
  store: DraftStore,
  resource: string,
  resourceId: string,
  title: string,
) {
  const { id: projectId } = useProject();
  const { id: accountId } = useSignedInUser();
  const refresh = useRefreshIdeas();
  const refreshCurrent = useRef(refresh);
  refreshCurrent.current = refresh;
  const scope = { accountId, projectId, resource, resourceId };
  const list = () => store.list(accountId, scope) as Draft<T>[];
  const [draft, setDraft] = useState(() =>
    list().find((record) => record.tabId === store.tabId),
  );
  const [otherDrafts, setOthers] = useState(() =>
    list().filter((record) => record.tabId !== store.tabId),
  );
  const current = useRef(draft);
  const saving = useRef(false);
  const [stored, setStored] = useState(() => !draft || store.isStored(draft));

  useEffect(() => {
    const scope = { accountId, projectId, resource, resourceId };
    function refreshCandidates() {
      const candidates = store.list(accountId, scope) as Draft<T>[];
      setOthers(candidates.filter((entry) => entry.tabId !== store.tabId));
    }
    const unsubscribe = store.subscribe((event) => {
      const own = current.current;
      if (!own || event.draft.tabId !== store.tabId) return;
      if (event.kind === "saved") {
        if (
          event.draft.version !== own.version &&
          event.previousVersion !== own.version
        )
          return;
        const next = event.current as Draft<T> | undefined;
        current.current = next;
        setDraft(next);
        setStored(!next || store.isStored(next));
        if (!saving.current) void refreshCurrent.current();
      } else if (
        event.kind === "failed" &&
        event.draft.version === own.version
      ) {
        const failed = event.draft as Draft<T>;
        current.current = failed;
        setDraft(failed);
        setStored(store.isStored(failed));
      }
    }, scope);
    window.addEventListener("storage", refreshCandidates);
    return () => {
      unsubscribe();
      window.removeEventListener("storage", refreshCandidates);
    };
  }, [accountId, projectId, resource, resourceId, store]);

  function write(fields: T, requireRetry = false) {
    const result = store.write<T>(scope, 0, title, fields, requireRetry);
    current.current = result.draft;
    setDraft(result.draft);
    setStored(result.stored);
    return result.draft;
  }

  function clear() {
    if (current.current && !store.discard(current.current)) {
      setStored(false);
      return false;
    }
    current.current = undefined;
    setDraft(undefined);
    setStored(true);
    return true;
  }

  async function save(snapshot: Draft<T>, send: () => Promise<void>) {
    saving.current = true;
    try {
      await store.save(snapshot, send);
    } finally {
      saving.current = false;
    }
  }

  return {
    draft,
    current,
    stored,
    otherDrafts,
    write,
    clear,
    save,
    open(other: Draft<T>, fallback: T) {
      write({ ...fallback, ...other.fields }, other.retryRequired);
    },
  };
}

export function IdeaDraftFeedback<T extends DraftFields>({
  draft,
  fallback,
}: {
  draft: ReturnType<typeof useIdeaDraft<T>>;
  fallback: T;
}) {
  const { t } = useTranslation();
  if (!draft.stored)
    return <Notice tone="warning">{t("ideas:draftStorageFailed")}</Notice>;
  return (
    !draft.draft &&
    draft.otherDrafts.map((other) => (
      <Notice
        key={other.version}
        action={
          <QuietAction
            type="button"
            onClick={() => draft.open(other, fallback)}
          >
            {t("ideas:openDraft")}
          </QuietAction>
        }
      >
        {t("ideas:earlierDraft")}
      </Notice>
    ))
  );
}

export async function sendCapture(
  api: Api,
  id: string,
  draft: Draft<CaptureFields>,
) {
  const text = draft.fields.text ?? "";
  if (!hasDraftText(text, ideaTextLimit)) throw new Error("Invalid idea draft");
  await api.POST("/api/projects/{project_id}/ideas", {
    params: { path: { project_id: id } },
    body: { text: text.trim() },
  });
}

export function withPendingTag(tags: string[], pendingTag: string) {
  const next = pendingTag.trim();
  return next && !tags.some((tag) => tag.toLowerCase() === next.toLowerCase())
    ? [...tags, next]
    : tags;
}

export async function loadIdea(
  api: Api,
  id: string,
  ideaId: string,
  signal?: AbortSignal,
) {
  const { data } = await api.GET("/api/projects/{project_id}/ideas/{idea_id}", {
    params: { path: { project_id: id, idea_id: ideaId } },
    signal,
  });
  if (!data) throw new Error("Missing idea record");
  return data;
}

export class IdeaEditConflict extends ApiError {
  constructor(
    readonly latest: Idea,
    message: string,
  ) {
    super(409, "revision_conflict", message);
  }
}

export async function prepareIdeaEdit(
  api: Api,
  id: string,
  ideaId: string,
  draft: Draft<EditFields>,
  conflictMessage: string,
  compared?: Idea,
) {
  const { text, tags, pendingTag, baseText, baseTags } = draft.fields;
  if (text === undefined || !tags || !hasDraftText(text, ideaTextLimit))
    throw new Error("Invalid idea draft");
  const nextTags = withPendingTag(tags, pendingTag ?? "");
  const changedTags = JSON.stringify(nextTags) !== JSON.stringify(baseTags);
  if (nextTags.length > 20 || nextTags.some((tag) => !hasDraftText(tag, 50)))
    throw new Error("Invalid idea tags");
  const latest = await loadIdea(api, id, ideaId);
  const latestTags = JSON.stringify(latest.tags);
  if (
    (text !== baseText &&
      latest.text !== text &&
      latest.text !== (compared?.text ?? baseText)) ||
    (changedTags &&
      latestTags !== JSON.stringify(nextTags) &&
      latestTags !== JSON.stringify(compared?.tags ?? baseTags))
  )
    throw new IdeaEditConflict(latest, conflictMessage);
  return {
    latest,
    body: {
      ...(text !== baseText && text !== latest.text ? { text } : {}),
      ...(changedTags && latestTags !== JSON.stringify(nextTags)
        ? { tags: nextTags }
        : {}),
    },
  };
}
