import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import type { Api } from "../../api/client";
import { Notice } from "../../shared/Notice";
import { getDraftStore, registerDraftWriter } from "../../shared/draft-store";
import type { Draft, DraftFields, DraftStore } from "../../shared/draft-store";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { hasDraftText, ideaTextLimit } from "./idea-helpers";
import styles from "./Ideas.module.css";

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
  const scope = { accountId, projectId, resource, resourceId };
  const list = () => store.list(accountId, scope) as Draft<T>[];
  const [draft, setDraft] = useState(() =>
    list().find((record) => record.tabId === store.tabId),
  );
  const [otherDrafts, setOthers] = useState(() =>
    list().filter((record) => record.tabId !== store.tabId),
  );
  const current = useRef(draft);
  const imported = useRef<Draft<T> | undefined>(undefined);
  const [stored, setStored] = useState(() => !draft || store.isStored(draft));

  function write(fields: T) {
    const result = store.write<T>(scope, 0, title, fields);
    current.current = result.draft;
    setDraft(result.draft);
    setStored(result.stored);
    return result.draft;
  }

  function clear() {
    if (current.current) store.discard(current.current);
    current.current = undefined;
    setDraft(undefined);
    setStored(true);
  }

  async function save(snapshot: Draft<T>, send: () => Promise<void>) {
    try {
      await store.save(snapshot, send);
    } catch (error) {
      const retry = list().find(
        (entry) => entry.version === current.current?.version,
      );
      if (retry) {
        current.current = retry;
        setDraft(retry);
        setStored(store.isStored(retry));
      }
      throw error;
    }
    if (current.current?.version === snapshot.version) clear();
    if (imported.current && store.discard(imported.current)) {
      const version = imported.current.version;
      setOthers((previous) =>
        previous.filter((entry) => entry.version !== version),
      );
    }
    imported.current = undefined;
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
      imported.current = other;
      write({ ...fallback, ...other.fields });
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
          <button
            type="button"
            className={styles.quiet}
            onClick={() => draft.open(other, fallback)}
          >
            {t("ideas:openDraft")}
          </button>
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

export async function sendEdit(
  api: Api,
  id: string,
  ideaId: string,
  draft: Draft<EditFields>,
) {
  const { text, tags, pendingTag, baseText, baseTags } = draft.fields;
  if (text === undefined || !tags || !hasDraftText(text, ideaTextLimit))
    throw new Error("Invalid idea draft");
  const nextTags = withPendingTag(tags, pendingTag ?? "");
  const changedTags = JSON.stringify(nextTags) !== JSON.stringify(baseTags);
  if (nextTags.length > 20 || nextTags.some((tag) => !hasDraftText(tag, 50)))
    throw new Error("Invalid idea tags");
  if (text !== baseText || changedTags) {
    await api.PATCH("/api/projects/{project_id}/ideas/{idea_id}", {
      params: { path: { project_id: id, idea_id: ideaId } },
      body: {
        ...(text !== baseText ? { text } : {}),
        ...(changedTags ? { tags: nextTags } : {}),
      },
    });
  }
}

export function registerIdeaWriters() {
  registerDraftWriter(captureResource, (api, draft) =>
    sendCapture(api, draft.scope.projectId, draft as Draft<CaptureFields>),
  );
  registerDraftWriter(editResource, (api, draft) =>
    sendEdit(
      api,
      draft.scope.projectId,
      draft.scope.resourceId,
      draft as Draft<EditFields>,
    ),
  );
}
