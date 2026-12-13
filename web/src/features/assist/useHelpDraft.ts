import { useEffect, useRef, useState } from "react";
import { getDraftStore } from "../../shared/draft-store";
import type {
  Draft,
  DraftFields,
  DraftScope,
  DraftStore,
} from "../../shared/draft-store";

export function useHelpDraft<Fields extends DraftFields>(
  scope: DraftScope,
  title: string,
) {
  const [store, setStore] = useState<DraftStore>();
  const [draft, setDraft] = useState<Draft<Fields>>();
  const latest = useRef<Draft<Fields>>(undefined);
  const { accountId, projectId, resource, resourceId } = scope;
  useEffect(() => {
    let mounted = true;
    let unsubscribe: (() => void) | undefined;
    void getDraftStore().then((next) => {
      if (!mounted) return;
      const address = {
        accountId,
        projectId,
        resource,
        resourceId,
      };
      const entries = next.list(accountId, address);
      latest.current = entries.find((entry) => entry.tabId === next.tabId) as
        Draft<Fields> | undefined;
      setDraft(latest.current);
      setStore(next);
      unsubscribe = next.subscribe((event) => {
        if (!latest.current || event.draft.tabId !== next.tabId) return;
        if (
          event.kind === "saved" &&
          (latest.current.version === event.draft.version ||
            latest.current.version === event.previousVersion)
        ) {
          latest.current = event.current as Draft<Fields> | undefined;
          setDraft(latest.current);
        } else if (
          event.kind === "failed" &&
          latest.current.version === event.draft.version
        ) {
          latest.current = event.draft as Draft<Fields>;
          setDraft(latest.current);
        }
      }, address);
    });
    return () => {
      mounted = false;
      unsubscribe?.();
    };
  }, [accountId, projectId, resource, resourceId]);

  function change(fields: Partial<Fields>) {
    if (!store) return;
    latest.current = store.write<Fields>(scope, 0, title, {
      ...latest.current?.fields,
      ...fields,
    }).draft;
    setDraft(latest.current);
  }

  function discard(candidate: Draft<Fields> | undefined = latest.current) {
    if (!candidate || !store?.discard(candidate)) return;
    if (latest.current?.version === candidate.version) {
      latest.current = undefined;
      setDraft(undefined);
    }
  }

  function discardIf(matches: (fields: Partial<Fields>) => boolean) {
    const candidate = latest.current;
    if (candidate && matches(candidate.fields)) discard(candidate);
  }

  async function save(write: (fields: Partial<Fields>) => Promise<void>) {
    const current = latest.current;
    if (!store) return;
    if (!current) {
      await write({});
      return;
    }
    try {
      await store.save(current, () => write(current.fields));
      if (latest.current?.version === current.version) {
        latest.current = undefined;
        setDraft(undefined);
      }
    } catch (error) {
      if (latest.current?.version === current.version) {
        latest.current = store
          .list(scope.accountId, scope)
          .find(({ version }) => version === current.version) as
          Draft<Fields> | undefined;
        setDraft(latest.current);
      }
      throw error;
    }
  }

  const other = !draft
    ? (store
        ?.list(accountId, scope)
        .find((entry) => entry.tabId !== store.tabId) as
        Draft<Fields> | undefined)
    : undefined;
  function recover() {
    if (other) change(other.fields);
  }
  const fields: Partial<Fields> = draft?.fields ?? {};
  return {
    ready: !!store,
    fields,
    changed: !!draft,
    stored: !draft || !!store?.isStored(draft),
    retryRequired: !!draft?.retryRequired,
    other,
    recover,
    change,
    discard,
    discardIf,
    save,
  };
}
