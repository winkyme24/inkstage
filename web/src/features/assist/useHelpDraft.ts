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
    void getDraftStore().then((next) => {
      if (!mounted) return;
      const entries = next.list(accountId, {
        accountId,
        projectId,
        resource,
        resourceId,
      });
      latest.current = entries.find((entry) => entry.tabId === next.tabId) as
        Draft<Fields> | undefined;
      setDraft(latest.current);
      setStore(next);
    });
    return () => {
      mounted = false;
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
    save,
  };
}
