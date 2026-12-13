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
import { isConfirmedDraftRefusal, isDatabaseBusy } from "./draft-store";
import type { Draft, DraftFields, DraftScope, DraftStore } from "./draft-store";
import type { EditorFrame } from "./ScreenLayout";

type SaveStatus = NonNullable<Parameters<typeof EditorFrame>[0]["status"]>;
export type DraftSaveResult<RecordType> =
  | { status: "confirmed"; record: RecordType }
  | {
      status: "unsaved";
      reason: "blocked" | "conflict" | "deleted" | "unknown" | "failed";
    };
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
  /** Unversioned query callers cancel in-flight reads before caching a save. */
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
  versioned?: boolean;
  missingIsDeleted?: boolean;
  suspended?: boolean;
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
  versioned = true,
  missingIsDeleted = true,
  suspended,
  deleted = false,
  describeError,
  errorFields,
  reviewUnknown,
}: Editor<Fields, RecordType>) {
  const { t } = useTranslation();
  const [base, setBase] = useState(record);
  const confirmedRecord = useRef(record);
  const confirmedFromResponse = useRef(true);
  const confirmation = useRef(0);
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
            : automatic
              ? t("drafts:autosavePaused")
              : t("drafts:actionFailed"),
        }
      : draft
        ? { state: "unsaved" }
        : { state: "idle" },
  );
  const [conflict, setConflict] = useState<RecordType | "deleted" | undefined>(
    () => (deleted && draft ? "deleted" : undefined),
  );
  const [conflictOpen, setConflictOpen] = useState(true);
  function showConflict(value: RecordType | "deleted") {
    setConflict(value);
    setConflictOpen(true);
  }
  const [remote, setRemote] = useState<RecordType>();
  const mergeWritten = useRef<RecordType | undefined>(undefined);
  const published = useRef(onSaved);
  published.current = onSaved;
  const loadLatest = useRef(load);
  loadLatest.current = load;
  const mergeLatest = useRef(merge);
  mergeLatest.current = merge;
  const revisionLatest = useRef(revision);
  revisionLatest.current = revision;
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [timing, setTiming] = useState(0);
  const retryAt = useRef(0);
  const composing = useRef(false);
  const pending = useRef<Promise<DraftSaveResult<RecordType>> | undefined>(
    undefined,
  );
  const pendingVersion = useRef<string | undefined>(undefined);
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
  const [modalOpen, setModalOpen] = useState(
    () => !!document.querySelector('[aria-modal="true"]'),
  );
  const autosaveSuspended = suspended ?? modalOpen;
  useEffect(() => {
    if (!automatic || suspended !== undefined) return;
    const refresh = () =>
      setModalOpen(!!document.querySelector('[aria-modal="true"]'));
    const observer = new MutationObserver(refresh);
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["aria-modal"],
    });
    refresh();
    return () => observer.disconnect();
  }, [automatic, suspended]);

  useLayoutEffect(() => {
    const draftRevision = current.current?.revision;
    const revisionOf = revisionLatest.current;
    if (versioned && revisionOf(record) < revisionOf(confirmedRecord.current))
      return;
    if (
      (!current.current && !pending.current) ||
      (versioned &&
        revisionOf(record) === draftRevision &&
        revisionOf(record) > revisionOf(confirmedRecord.current))
    ) {
      confirmedRecord.current = record;
      confirmedFromResponse.current = true;
      setBase(record);
    }
  }, [record, versioned]);
  useEffect(
    () =>
      store.subscribe((event) => {
        if (event.kind === "discarded" || event.kind === "written") {
          setCandidates(store.list(scope.accountId, scope) as Draft<Fields>[]);
        }
        if (event.draft.tabId !== store.tabId) return;
        const own = current.current;
        if (event.kind === "rebased" && own?.version === event.draft.version) {
          const next = event.draft as Draft<Fields>;
          current.current = next;
          setDraft(next);
          setStored(store.isStored(next));
          setTiming((value) => value + 1);
          return;
        }
        if (event.kind === "remote" && own?.version === event.draft.version) {
          remoteRevision.current = Math.max(
            remoteRevision.current,
            event.revision,
          );
          void readRecord()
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
              : automatic
                ? t("drafts:autosavePaused")
                : t("drafts:actionFailed"),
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
        remember(
          confirmed ??
            mergeLatest.current(
              confirmedRecord.current,
              event.draft.fields as Partial<Fields>,
              event.revision,
            ),
          confirmed !== undefined,
        );
        confirmation.current += 1;
        setBase(confirmedRecord.current);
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
    [automatic, scope, store, t],
  );
  useEffect(() => {
    const snapshot = current.current;
    const node =
      remote && revision(remote) >= revision(record) ? remote : record;
    if (versioned && revision(node) < revision(confirmedRecord.current)) return;
    const remotelySaved =
      remoteRevision.current > 0 && revision(node) >= remoteRevision.current;
    if (
      snapshot &&
      versioned &&
      (snapshot.retryRequired || remotelySaved) &&
      !deleted &&
      revision(node) > snapshot.revision &&
      matches(snapshot.fields, fields(node))
    )
      store.acknowledge(snapshot, revision(node));
    if (remotelySaved) remoteRevision.current = 0;
  }, [deleted, remote, record, store, revision, fields, versioned]);
  useEffect(() => {
    if (deleted) {
      autoBlocked.current = true;
      if (current.current) showConflict("deleted");
    }
  }, [deleted]);

  function publish(next?: Draft<Fields>) {
    current.current = next;
    setDraft(next);
  }

  function stage(changes: Partial<Fields>) {
    // Our write can be confirmed before React commits the corresponding base.
    const confirmed = confirmedRecord.current;
    const edited = {
      ...current.current?.fields,
      ...changes,
    };
    const result = store.write<Fields>(
      scope,
      current.current?.revision ?? revision(confirmed),
      title({ ...fields(confirmed), ...edited }),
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
    if (immediate?.includes(field) && !pending.current) void attempt(false);
  }

  function remember(next: RecordType, fromResponse = true) {
    if (
      !versioned ||
      revisionLatest.current(next) >=
        revisionLatest.current(confirmedRecord.current)
    ) {
      confirmedRecord.current = next;
      confirmedFromResponse.current = fromResponse;
    }
    return confirmedRecord.current;
  }

  async function readRecord() {
    const started = confirmation.current;
    const next = await loadLatest.current();
    const stale = versioned
      ? revisionLatest.current(next) <
        revisionLatest.current(confirmedRecord.current)
      : started !== confirmation.current;
    if (!stale) return next;
    if (confirmedFromResponse.current) return confirmedRecord.current;
    throw new DOMException("The read was superseded", "AbortError");
  }

  function reset(next: RecordType) {
    setBase(remember(next));
    publish(undefined);
    setStored(true);
    setStatus({ state: "idle" });
    setErrors({});
    autoBlocked.current = false;
    resumeOnEdit.current = false;
  }

  function acknowledge(snapshot: Draft<Fields>, confirmed: RecordType) {
    mergeWritten.current = confirmed;
    if (store.acknowledge(snapshot, revision(confirmed))) {
      remember(confirmed);
      return true;
    }
    mergeWritten.current = undefined;
    return false;
  }

  async function performSave(
    manual = true,
    resolution?: RecordType,
    customWrite?: (draft: Draft<Fields>) => Promise<RecordType | void>,
  ): Promise<DraftSaveResult<RecordType>> {
    if (
      !current.current ||
      composing.current ||
      (!manual &&
        (!automatic ||
          autoBlocked.current ||
          Date.now() < retryAt.current ||
          document.activeElement === discardButton.current ||
          store.isFlushing() ||
          (suspended ?? !!document.querySelector('[aria-modal="true"]'))))
    )
      return { status: "unsaved", reason: "blocked" };
    if (deleted && !customWrite) {
      showConflict("deleted");
      return { status: "unsaved", reason: "deleted" };
    }
    const change = store.pendingRevisionChange(scope);
    if (change) {
      await change;
      if (closed.current) {
        const latest = store
          .list(scope.accountId, scope)
          .find(({ tabId }) => tabId === store.tabId) as
          Draft<Fields> | undefined;
        if (latest?.version !== current.current?.version)
          return { status: "unsaved", reason: "blocked" };
        current.current = latest;
      }
    }
    const snapshot = current.current;
    if (!snapshot || composing.current)
      return { status: "unsaved", reason: "blocked" };
    setStatus({ state: "saving" });
    setErrors({});
    let followUp: Draft<Fields> | undefined;
    try {
      if (snapshot.retryRequired) {
        const latest = await readRecord();
        const latestRevision = revision(latest);
        const decision = reviewUnknown
          ? await reviewUnknown(snapshot, latest)
          : undefined;
        if (
          decision === "confirmed" ||
          (versioned &&
            !customWrite &&
            latestRevision > snapshot.revision &&
            matches(snapshot.fields, fields(latest)))
        )
          return acknowledge(snapshot, latest)
            ? { status: "confirmed", record: latest }
            : { status: "unsaved", reason: "blocked" };
        const resolutionMatches =
          versioned &&
          resolution !== undefined &&
          revision(resolution) === latestRevision;
        if (
          versioned &&
          latestRevision > snapshot.revision &&
          !resolutionMatches
        ) {
          showConflict(latest);
          setStatus({ state: "failed", reason: t("drafts:resolveConflict") });
          return { status: "unsaved", reason: "conflict" };
        }
        if (
          (!versioned ||
            customWrite ||
            (latestRevision !== snapshot.revision && !resolutionMatches)) &&
          decision !== "retry"
        ) {
          setStatus({ state: "failed", reason: t("drafts:checkUnknown") });
          return { status: "unsaved", reason: "unknown" };
        }
      }
      await store.save(snapshot, async () => {
        const next = customWrite
          ? await customWrite(snapshot)
          : await write(snapshot, resolution);
        if (next === undefined) return;
        mergeWritten.current = next;
        remember(next);
        confirmation.current += 1;
        return versioned ? revision(next) : 0;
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
      if (closed.current) return { status: "unsaved", reason: "failed" };
      if (
        automatic &&
        !customWrite &&
        !resolution &&
        !snapshot.retryRequired &&
        !store.isFlushing() &&
        isDatabaseBusy(failure)
      ) {
        autoBlocked.current = false;
        resumeOnEdit.current = false;
        retryAt.current = Date.now() + 2000;
        setStatus({ state: "failed", reason: t("drafts:busyRetry") });
        setTiming((value) => value + 1);
        return { status: "unsaved", reason: "failed" };
      }
      autoBlocked.current = true;
      resumeOnEdit.current = isConfirmedDraftRefusal(failure);
      if (failure instanceof DOMException && failure.name === "AbortError")
        return { status: "unsaved", reason: "blocked" };
      const reason =
        describeError?.(failure, snapshot) ??
        (failure instanceof ApiError
          ? failure.message
          : t("drafts:actionFailed"));
      setStatus({
        state: "failed",
        reason:
          !automatic ||
          snapshot.retryRequired ||
          !isConfirmedDraftRefusal(failure)
            ? reason
            : `${reason} ${t("drafts:autosavePaused")}`,
        onRetry: () => void save(),
      });
      setStored(store.isStored(snapshot));
      setErrors(errorFields?.(failure, snapshot) ?? {});
      if (failure instanceof ApiError) {
        if (
          missingIsDeleted &&
          (failure.code === "not_found" || failure.status === 404) &&
          !store.isFlushing()
        )
          showConflict("deleted");
        if (failure.code === "revision_conflict" && !store.isFlushing()) {
          try {
            const remote = await readRecord();
            if (
              remote &&
              versioned &&
              revision(remote) > snapshot.revision &&
              matches(snapshot.fields, fields(remote)) &&
              acknowledge(snapshot, remote)
            )
              return { status: "confirmed", record: remote };
            if (remote)
              setStatus({
                state: "failed",
                reason: t("drafts:resolveConflict"),
              });
            showConflict(remote);
          } catch (refreshError) {
            if (refreshError instanceof ApiError && refreshError.status === 404)
              showConflict("deleted");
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
          const latest = await readRecord().catch(() => undefined);
          if (latest) {
            if (
              versioned &&
              !customWrite &&
              revision(latest) > snapshot.revision &&
              matches(snapshot.fields, fields(latest)) &&
              acknowledge(snapshot, latest)
            )
              return { status: "confirmed", record: latest };
            setRemote(latest);
          }
        }
      } else {
        await readRecord()
          .then(setRemote)
          .catch(() => undefined);
      }
      if (resolution || customWrite) throw failure;
      const reasonCode =
        missingIsDeleted &&
        failure instanceof ApiError &&
        (failure.code === "not_found" || failure.status === 404)
          ? "deleted"
          : failure instanceof ApiError && failure.code === "revision_conflict"
            ? "conflict"
            : isConfirmedDraftRefusal(failure)
              ? "failed"
              : "unknown";
      return { status: "unsaved", reason: reasonCode };
    }
    if (followUp) {
      current.current = followUp;
      return performSave(false);
    }
    return { status: "confirmed", record: confirmedRecord.current };
  }

  function attempt(...args: Parameters<typeof performSave>) {
    pendingVersion.current = current.current?.version;
    const work = performSave(...args).finally(() => {
      if (pending.current === work) pending.current = undefined;
    });
    pending.current = work;
    return work;
  }

  const saveLatest = useRef(attempt);
  saveLatest.current = attempt;

  async function flushDraft(): Promise<DraftSaveResult<RecordType>> {
    if (deleted) return { status: "unsaved", reason: "deleted" };
    if (conflict && !pending.current)
      return {
        status: "unsaved",
        reason: conflict === "deleted" ? "deleted" : "conflict",
      };
    for (;;) {
      const version = pending.current
        ? pendingVersion.current
        : current.current?.version;
      if (pending.current || current.current) {
        const result = await (pending.current ?? saveLatest.current()).catch(
          () => ({ status: "unsaved", reason: "failed" }) as const,
        );
        if (result.status === "unsaved") return result;
        if (current.current && current.current.version !== version) continue;
      }
      if (!confirmedFromResponse.current) {
        // A different writer may only have reported the revision through the store.
        const waiting = current.current?.version;
        const latest = await loadLatest.current().catch(() => undefined);
        if (waiting !== current.current?.version) continue;
        if (
          latest === undefined ||
          (versioned && revision(latest) < revision(confirmedRecord.current))
        )
          return { status: "unsaved", reason: "failed" };
        setBase(remember(latest));
      }
      return { status: "confirmed", record: confirmedRecord.current };
    }
  }

  async function save() {
    if (pending.current) return false;
    if (conflict) {
      setConflictOpen(true);
      return false;
    }
    return (await attempt()).status === "confirmed";
  }

  const saveAutomatically = useRef(() => {});
  saveAutomatically.current = () => {
    if (!pending.current) void attempt(false);
  };

  useLayoutEffect(() => {
    closed.current = false;
    return () => {
      closed.current = true;
      closingVersion.current = current.current?.version;
      saveAutomatically.current();
    };
  }, []);

  useEffect(() => {
    if (
      !automatic ||
      autosaveSuspended ||
      !current.current ||
      autoBlocked.current
    )
      return;
    const timeout = window.setTimeout(
      () => saveAutomatically.current(),
      Math.max(autosaveDelay, retryAt.current - Date.now()),
    );
    return () => window.clearTimeout(timeout);
  }, [automatic, autosaveSuspended, timing]);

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
    if (deleted) showConflict("deleted");
  }

  function discard(next = record) {
    const original = current.current;
    if (original && !store.discard(original)) {
      setStatus({ state: "failed", reason: t("drafts:actionFailed") });
      return false;
    }
    setCandidates(store.list(scope.accountId, scope) as Draft<Fields>[]);
    reset(next);
    setConflict(undefined);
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

  // A placeholder or a locally reconstructed record alone cannot prove that a
  // draft is already on the server. Only hide exact matches to saved fields.
  const saved =
    confirmedFromResponse.current &&
    revision(confirmedRecord.current) >= revision(record)
      ? confirmedRecord.current
      : record;
  const savedFields =
    !deleted && revision(saved) > 0 ? fields(saved) : undefined;
  const offeredDrafts = savedFields
    ? candidates.filter(
        (entry) =>
          entry.tabId === store.tabId ||
          Object.keys(entry.fields).length === 0 ||
          !matches(entry.fields, savedFields),
      )
    : candidates;

  return {
    base,
    values,
    draft,
    stored,
    status,
    errors,
    conflict: {
      current: conflict,
      open: conflictOpen && conflict !== undefined,
      close: () => setConflictOpen(false),
      async resolve(customWrite?: Parameters<typeof performSave>[2]) {
        if (!conflict || pending.current) return false;
        return (
          (
            await attempt(
              true,
              conflict === "deleted" ? undefined : conflict,
              customWrite,
            )
          ).status === "confirmed"
        );
      },
    },
    update,
    stage,
    save,
    flushDraft,
    discard,
    recovery: {
      candidates: offeredDrafts,
      currentTab: store.tabId,
      openDraft,
      discardSource,
      owner,
    },
    cancel: {
      open: confirmCancel,
      request: requestCancel,
      close: () => setConfirmCancel(false),
      discard() {
        if (!discard()) return false;
        setConfirmCancel(false);
        return true;
      },
    },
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
