import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import type { FocusEvent } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../api/errors";
import { isConfirmedDraftRefusal } from "./draft-store";
import type { Draft, DraftFields, DraftScope, DraftStore } from "./draft-store";
import type { EditorFrame } from "./ScreenLayout";

type SaveStatus = NonNullable<Parameters<typeof EditorFrame>[0]["status"]>;
const autosaveDelay = 2200;

function matches<Fields extends DraftFields>(
  changes: Partial<Fields>,
  values: Fields,
) {
  return Object.entries(changes).every(
    ([key, value]) => JSON.stringify(values[key]) === JSON.stringify(value),
  );
}

type Editor<Fields extends DraftFields, RecordType> = {
  store: DraftStore;
  scope: DraftScope;
  record: RecordType;
  fields: (record: RecordType) => Fields;
  revision: (record: RecordType) => number;
  title: (fields: Fields) => string;
  merge: (
    record: RecordType,
    fields: Partial<Fields>,
    revision?: number,
  ) => RecordType;
  load: () => Promise<RecordType>;
  write: (draft: Draft<Fields>, conflict?: RecordType) => Promise<RecordType>;
  onSaved?: () => void;
  immediate?: readonly (keyof Fields)[];
  automatic?: boolean;
  deleted?: boolean;
  describeError?: (error: unknown, draft: Draft<Fields>) => string | undefined;
  errorFields?: (
    error: unknown,
    draft: Draft<Fields>,
  ) => Record<string, string>;
  reviewUnknown?: (
    draft: Draft<Fields>,
    record: RecordType,
  ) => Promise<"confirmed" | "retry" | undefined>;
};

/** Mount one editor per scope. Call `requestCancel` before closing an explicit-save dialog. */
export function useDraftedRecord<Fields extends DraftFields, RecordType>({
  store,
  scope,
  record,
  fields,
  revision,
  title,
  merge,
  load,
  write,
  onSaved,
  immediate,
  automatic = true,
  deleted = false,
  describeError,
  errorFields,
  reviewUnknown,
}: Editor<Fields, RecordType>) {
  const { t } = useTranslation();
  const [base, setBase] = useState(record);
  const [candidates, setCandidates] = useState(
    () => store.list(scope.accountId, scope) as Draft<Fields>[],
  );
  const [draft, setDraft] = useState(() =>
    candidates.find((entry) => entry.tabId === store.tabId),
  );
  const current = useRef(draft);
  const [stored, setStored] = useState(() => !draft || store.isStored(draft));
  const [status, setStatus] = useState<SaveStatus>(
    draft?.retryRequired || draft?.failed
      ? {
          state: "failed",
          reason: draft.retryRequired
            ? t("drafts:checkUnknown")
            : t("drafts:autosavePaused"),
        }
      : draft
        ? { state: "unsaved" }
        : { state: "idle" },
  );
  const [conflict, setConflict] = useState<RecordType | "deleted" | undefined>(
    () => (deleted && draft ? "deleted" : undefined),
  );
  const [remote, setRemote] = useState<RecordType>();
  const mergeWritten = useRef<RecordType | undefined>(undefined);
  const published = useRef(onSaved);
  published.current = onSaved;
  const loadLatest = useRef(load);
  loadLatest.current = load;
  const mergeLatest = useRef(merge);
  mergeLatest.current = merge;
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [timing, setTiming] = useState(0);
  const composing = useRef(false);
  const pending = useRef(false);
  const closed = useRef(false);
  const closingVersion = useRef<string | undefined>(undefined);
  const remoteRevision = useRef(0);
  const discardButton = useRef<HTMLButtonElement>(null);
  const autoBlocked = useRef(
    deleted || Boolean(draft?.retryRequired || draft?.failed),
  );
  const resumeOnEdit = useRef(Boolean(draft?.failed && !draft.retryRequired));
  const values = { ...fields(base), ...draft?.fields };
  const owner = useCallback(
    (candidate: Draft<Fields>) => store.owner(candidate),
    [store],
  );

  useEffect(() => {
    if (!current.current && !pending.current) setBase(record);
  }, [record]);
  useEffect(
    () =>
      store.subscribe((event) => {
        if (event.kind === "discarded" || event.kind === "written") {
          setCandidates(store.list(scope.accountId, scope) as Draft<Fields>[]);
        }
        if (event.draft.tabId !== store.tabId) return;
        const own = current.current;
        if (event.kind === "remote" && own?.version === event.draft.version) {
          remoteRevision.current = Math.max(
            remoteRevision.current,
            event.revision,
          );
          void loadLatest
            .current()
            .then(setRemote)
            .catch(() => undefined);
          return;
        }
        if (event.kind === "failed" && own?.version === event.draft.version) {
          const failed = event.draft as Draft<Fields>;
          current.current = failed;
          setDraft(failed);
          setStored(store.isStored(failed));
          setStatus({
            state: "failed",
            reason: failed.retryRequired
              ? t("drafts:checkUnknown")
              : t("drafts:autosavePaused"),
          });
          autoBlocked.current = true;
          resumeOnEdit.current = !failed.retryRequired;
          return;
        }
        if (event.kind !== "saved") return;
        if (
          !own ||
          (event.draft.version !== own.version &&
            event.previousVersion !== own.version)
        )
          return;
        const next = event.current as Draft<Fields> | undefined;
        const confirmed = mergeWritten.current;
        mergeWritten.current = undefined;
        setBase(
          (previous) =>
            confirmed ??
            mergeLatest.current(
              previous,
              event.draft.fields as Partial<Fields>,
              event.revision,
            ),
        );
        current.current = next;
        setDraft(next);
        setStored(!next || store.isStored(next));
        setStatus(next ? { state: "unsaved" } : { state: "saved" });
        setCandidates(store.list(scope.accountId, scope) as Draft<Fields>[]);
        setErrors({});
        setConflict(undefined);
        autoBlocked.current = Boolean(next?.retryRequired);
        resumeOnEdit.current = false;
        if (next && next.version !== event.draft.version)
          setTiming((value) => value + 1);
        published.current?.();
      }, scope),
    [scope, store, t],
  );
  useEffect(() => {
    const snapshot = current.current;
    const node =
      remote && revision(remote) >= revision(record) ? remote : record;
    const remotelySaved =
      remoteRevision.current > 0 && revision(node) >= remoteRevision.current;
    if (
      snapshot &&
      (snapshot.retryRequired || remotelySaved) &&
      !deleted &&
      revision(node) > snapshot.revision &&
      matches(snapshot.fields, fields(node))
    )
      store.acknowledge(snapshot, revision(node));
    if (remotelySaved) remoteRevision.current = 0;
  }, [deleted, remote, record, store, revision, fields]);
  useEffect(() => {
    if (deleted) {
      autoBlocked.current = true;
      if (current.current) setConflict("deleted");
    }
  }, [deleted]);

  function publish(next?: Draft<Fields>) {
    current.current = next;
    setDraft(next);
  }

  function stage(changes: Partial<Fields>) {
    const edited = {
      ...current.current?.fields,
      ...changes,
    };
    const result = store.write<Fields>(
      scope,
      current.current?.revision ?? revision(base),
      title({ ...fields(base), ...edited }),
      edited,
      current.current?.retryRequired,
      current.current?.source,
      !automatic,
    );
    publish(result.draft);
    setStored(result.stored);
    setErrors((previous) => ({
      ...previous,
      ...Object.fromEntries(Object.keys(changes).map((field) => [field, ""])),
    }));
    if (resumeOnEdit.current && !deleted) {
      autoBlocked.current = false;
      resumeOnEdit.current = false;
    }
    if (!autoBlocked.current) setStatus({ state: "unsaved" });
    setTiming((value) => value + 1);
  }

  function update<FieldName extends keyof Fields>(
    field: FieldName,
    input: Fields[FieldName],
  ) {
    const change: Partial<Fields> = {};
    change[field] = input;
    stage(change);
    if (immediate?.includes(field) && automatic && !autoBlocked.current)
      void save(false);
  }

  function reset(next: RecordType) {
    setBase(next);
    publish(undefined);
    setStored(true);
    setStatus({ state: "idle" });
    setErrors({});
    autoBlocked.current = false;
    resumeOnEdit.current = false;
  }

  async function save(
    manual = true,
    resolution?: RecordType,
    customWrite?: (draft: Draft<Fields>) => Promise<RecordType | void>,
  ): Promise<boolean> {
    const snapshot = current.current;
    if (
      !snapshot ||
      pending.current ||
      composing.current ||
      (!manual &&
        (!automatic ||
          autoBlocked.current ||
          document.activeElement === discardButton.current ||
          store.isFlushing() ||
          document.querySelector('[aria-modal="true"]') !== null))
    )
      return false;
    if (deleted && !customWrite) {
      setConflict("deleted");
      return false;
    }
    pending.current = true;
    setStatus({ state: "saving" });
    setErrors({});
    let followUp: Draft<Fields> | undefined;
    try {
      if (snapshot.retryRequired && !resolution) {
        const latest = await load();
        const latestRevision = revision(latest);
        const decision = reviewUnknown
          ? await reviewUnknown(snapshot, latest)
          : undefined;
        if (
          decision === "confirmed" ||
          (!customWrite &&
            latestRevision > snapshot.revision &&
            matches(snapshot.fields, fields(latest)))
        )
          return store.acknowledge(snapshot, latestRevision);
        if (latestRevision > snapshot.revision) {
          setConflict(latest);
          setStatus({ state: "failed", reason: t("drafts:resolveConflict") });
          return false;
        }
        if ((latestRevision === 0 || customWrite) && decision !== "retry") {
          setStatus({ state: "failed", reason: t("drafts:checkUnknown") });
          return false;
        }
      }
      await store.save(snapshot, async () => {
        const next = customWrite
          ? await customWrite(snapshot)
          : await write(snapshot, resolution);
        if (next === undefined) return;
        mergeWritten.current = next;
        return revision(next);
      });
      if (closed.current) {
        published.current?.();
        // The first confirmation may have rebased typing that was still waiting
        // when the editor closed. Only send the draft this editor left behind.
        if (closingVersion.current !== snapshot.version)
          followUp = (
            store.list(scope.accountId, scope) as Draft<Fields>[]
          ).find(
            (entry) =>
              entry.version === closingVersion.current &&
              entry.tabId === store.tabId &&
              !entry.failed &&
              !entry.retryRequired,
          );
      }
    } catch (failure) {
      if (closed.current) return false;
      autoBlocked.current = true;
      resumeOnEdit.current = isConfirmedDraftRefusal(failure);
      if (failure instanceof DOMException && failure.name === "AbortError")
        return false;
      const reason =
        describeError?.(failure, snapshot) ??
        (failure instanceof ApiError
          ? failure.message
          : t("drafts:actionFailed"));
      setStatus({
        state: "failed",
        reason:
          snapshot.retryRequired || !isConfirmedDraftRefusal(failure)
            ? reason
            : `${reason} ${t("drafts:autosavePaused")}`,
        onRetry: () => void save(),
      });
      setStored(store.isStored(snapshot));
      setErrors(errorFields?.(failure, snapshot) ?? {});
      if (failure instanceof ApiError) {
        if (
          (failure.code === "not_found" || failure.status === 404) &&
          !store.isFlushing()
        )
          setConflict("deleted");
        if (failure.code === "revision_conflict" && !store.isFlushing()) {
          try {
            const remote = await load();
            if (
              remote &&
              revision(remote) > 0 &&
              matches(snapshot.fields, fields(remote)) &&
              store.acknowledge(snapshot, revision(remote))
            )
              return true;
            if (remote)
              setStatus({
                state: "failed",
                reason: t("drafts:resolveConflict"),
              });
            setConflict(remote);
          } catch (refreshError) {
            if (refreshError instanceof ApiError && refreshError.status === 404)
              setConflict("deleted");
            else if (refreshError instanceof ApiError) {
              setStatus({
                state: "failed",
                reason: refreshError.message,
                onRetry: () => void save(),
              });
            }
          }
        } else if (
          failure.code === "network" ||
          failure.code === "unexpected"
        ) {
          await load()
            .then(setRemote)
            .catch(() => undefined);
        }
      } else {
        await load()
          .then(setRemote)
          .catch(() => undefined);
      }
      if (resolution || customWrite) throw failure;
      return false;
    } finally {
      pending.current = false;
    }
    if (followUp) {
      current.current = followUp;
      return save(false);
    }
    return true;
  }

  const saveAutomatically = useRef(() => void save(false));
  saveAutomatically.current = () => void save(false);

  useLayoutEffect(() => {
    closed.current = false;
    return () => {
      closed.current = true;
      closingVersion.current = current.current?.version;
      saveAutomatically.current();
    };
  }, []);

  useEffect(() => {
    if (!automatic || !current.current || autoBlocked.current) return;
    const timeout = window.setTimeout(
      () => saveAutomatically.current(),
      autosaveDelay,
    );
    return () => window.clearTimeout(timeout);
  }, [automatic, timing]);

  function openDraft(candidate: Draft<Fields>) {
    if (current.current || !store.has(candidate)) {
      setCandidates(store.list(scope.accountId, scope) as Draft<Fields>[]);
      return;
    }
    const restored = store.write<Fields>(
      scope,
      candidate.revision,
      candidate.title,
      candidate.fields,
      candidate.retryRequired,
      candidate.tabId === store.tabId ? candidate.source : candidate,
      !automatic,
    );
    publish(restored.draft);
    setStored(restored.stored);
    setStatus(
      candidate.retryRequired
        ? { state: "failed", reason: t("drafts:checkUnknown") }
        : { state: "unsaved" },
    );
    autoBlocked.current = true;
    resumeOnEdit.current = !candidate.retryRequired;
    setCandidates((entries) =>
      entries.filter((entry) => entry.version !== candidate.version),
    );
    if (deleted) setConflict("deleted");
  }

  function discard(next = record) {
    const original = current.current;
    if (original && !store.discard(original)) {
      setStatus({ state: "failed", reason: t("drafts:actionFailed") });
      return false;
    }
    setCandidates(store.list(scope.accountId, scope) as Draft<Fields>[]);
    reset(next);
    return true;
  }

  async function discardSource(candidate: Draft<Fields>) {
    const removed = await store.discardClosed(scope, candidate);
    if (removed)
      setCandidates(store.list(scope.accountId, scope) as Draft<Fields>[]);
    return removed;
  }

  useEffect(() => {
    const refresh = () =>
      setCandidates(store.list(scope.accountId, scope) as Draft<Fields>[]);
    window.addEventListener("storage", refresh);
    return () => window.removeEventListener("storage", refresh);
  }, [scope, store]);

  const [confirmCancel, setConfirmCancel] = useState(false);
  function requestCancel() {
    if (pending.current) return false;
    if (!current.current) return true;
    setConfirmCancel(true);
    return false;
  }

  return {
    base,
    values,
    draft,
    stored,
    status,
    errors,
    conflict,
    setConflict,
    update,
    stage,
    save,
    candidates,
    openDraft,
    discard,
    discardSource,
    owner,
    confirmCancel,
    setConfirmCancel,
    requestCancel,
    discardButton,
    resumeAfterDiscardFocus: () => setTiming((value) => value + 1),
    fieldEvents: {
      onBlur: (event: FocusEvent<HTMLElement>) => {
        if (
          !event.relatedTarget ||
          event.relatedTarget !== discardButton.current
        )
          saveAutomatically.current();
      },
      onCompositionStart: () => {
        composing.current = true;
      },
      onCompositionEnd: () => {
        composing.current = false;
        setTiming((value) => value + 1);
      },
    },
  };
}
