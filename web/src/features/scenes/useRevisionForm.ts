import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { isSaveShortcut } from "../../shared/save-shortcut";
import { ApiError } from "../../api/errors";
import type {
  Draft,
  DraftFields,
  DraftScope,
  DraftStore,
} from "../../shared/draft-store";

export function useRevisionForm<Fields extends DraftFields>({
  store,
  scope,
  initial,
  revision,
  title,
}: {
  store: DraftStore;
  scope: DraftScope;
  initial: Fields;
  revision: number;
  title: string;
}) {
  const [base, setBase] = useState({ fields: initial, revision });
  const baseRef = useRef(base);
  const [draft, setDraft] = useState(
    () =>
      store
        .list(scope.accountId, scope)
        .find((entry) => entry.tabId === store.tabId) as
        Draft<Fields> | undefined,
  );
  const current = useRef(draft);
  const [stored, setStored] = useState(() => !draft || store.isStored(draft));
  const [error, setError] = useState<ApiError>();
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const composing = useRef(false);

  useEffect(() => {
    if (
      !current.current &&
      !pending.current &&
      revision !== baseRef.current.revision
    ) {
      const next = { fields: initial, revision };
      baseRef.current = next;
      setBase(next);
    }
  }, [initial, revision]);

  useEffect(
    () =>
      store.subscribe((event) => {
        if (event.draft.tabId !== store.tabId) return;
        const own = current.current;
        if (event.kind === "rebased" && own?.version === event.draft.version) {
          const next = event.draft as Draft<Fields>;
          current.current = next;
          setDraft(next);
          setStored(store.isStored(next));
          return;
        }
        if (event.kind !== "saved") return;
        if (
          own?.version !== event.draft.version &&
          own?.version !== event.previousVersion
        )
          return;
        const nextBase = {
          fields: { ...baseRef.current.fields, ...event.draft.fields },
          revision: event.revision ?? baseRef.current.revision,
        };
        baseRef.current = nextBase;
        setBase(nextBase);
        const next = event.current as Draft<Fields> | undefined;
        current.current = next;
        setDraft(next);
        setStored(!next || store.isStored(next));
        setError(undefined);
      }, scope),
    [scope, store],
  );

  function change<Key extends keyof Fields>(key: Key, value: Fields[Key]) {
    const prior = current.current;
    const fields = { ...prior?.fields } as Partial<Fields>;
    fields[key] = value;
    const written = store.write<Fields>(
      scope,
      prior?.revision ?? baseRef.current.revision,
      title,
      fields,
      prior?.retryRequired,
      prior?.source,
      true,
    );
    current.current = written.draft;
    setDraft(written.draft);
    setStored(written.stored);
    if (!written.draft.retryRequired && error?.code !== "revision_conflict")
      setError(undefined);
  }

  async function save(
    write: (snapshot: Draft<Fields>) => Promise<number | void>,
  ) {
    const snapshot = current.current;
    if (
      !snapshot ||
      snapshot.retryRequired ||
      pending.current ||
      composing.current ||
      error?.code === "revision_conflict"
    )
      return false;
    pending.current = true;
    setBusy(true);
    setError(undefined);
    try {
      await store.save(snapshot, () => write(snapshot));
      return true;
    } catch (failure) {
      const latest = store
        .list(scope.accountId, scope)
        .find(({ tabId }) => tabId === store.tabId) as
        Draft<Fields> | undefined;
      current.current = latest;
      setDraft(latest);
      setStored(!latest || store.isStored(latest));
      report(failure);
      return false;
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }

  function report(failure: unknown) {
    if (
      failure instanceof ApiError &&
      ![
        "auth.authentication_required",
        "auth.password_change_required",
        "auth.origin_not_allowed",
      ].includes(failure.code)
    )
      setError(failure);
  }

  function review(fields: Fields, confirmedRevision: number) {
    const old = current.current;
    if (!old || pending.current) return false;
    const nextBase = { fields, revision: confirmedRevision };
    if (
      Object.entries(old.fields).every(
        ([key, value]) => JSON.stringify(value) === JSON.stringify(fields[key]),
      )
    ) {
      if (!store.acknowledge(old, confirmedRevision)) return false;
      baseRef.current = nextBase;
      setBase(nextBase);
      return true;
    }
    if (!store.discard(old)) return false;
    const written = store.write<Fields>(
      scope,
      confirmedRevision,
      title,
      old.fields,
      undefined,
      old.source,
      true,
    );
    baseRef.current = nextBase;
    setBase(nextBase);
    current.current = written.draft;
    setDraft(written.draft);
    setStored(written.stored);
    setError(undefined);
    return true;
  }

  function discard() {
    const old = current.current;
    if (old && !store.discard(old)) return false;
    current.current = undefined;
    setDraft(undefined);
    setStored(true);
    setError(undefined);
    return true;
  }

  return {
    values: { ...base.fields, ...draft?.fields } as Fields,
    differsFromSaved<Key extends keyof Fields>(key: Key, saved: Fields[Key]) {
      return (
        draft !== undefined &&
        Object.hasOwn(draft.fields, key) &&
        JSON.stringify(draft.fields[key]) !== JSON.stringify(saved)
      );
    },
    draft,
    stored,
    error,
    busy,
    change,
    save,
    report,
    review,
    discard,
    composition: {
      onKeyDown: (event: KeyboardEvent<HTMLFormElement>) => {
        if (composing.current || !isSaveShortcut(event)) return;
        event.preventDefault();
        if (!event.repeat) event.currentTarget.requestSubmit();
      },
      onCompositionStart: () => {
        composing.current = true;
      },
      onCompositionEnd: () => {
        composing.current = false;
      },
    },
  };
}
