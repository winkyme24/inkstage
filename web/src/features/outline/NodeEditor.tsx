import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, fieldErrors } from "../../api/errors";
import { ConflictDialog } from "../../shared/ConflictDialog";
import { Field, GrowingTextarea } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { EditorFrame } from "../../shared/ScreenLayout";
import type { Draft, DraftScope, DraftStore } from "../../shared/draft-store";
import { useApi } from "../../shell/api-context";
import type { CardPickerSelection } from "../../shared/CardPicker";
import { OutlinePicker } from "./OutlinePicker";
import {
  addNode,
  cleanText,
  editableFields,
  loadNode,
  patchNode,
  states,
} from "./outline-data";
import type { Editable, NodeDetail } from "./outline-data";
import type { EditTarget } from "./OutlineTree";
import { outlineKeys } from "./keys";
import styles from "./NodeEditor.module.css";

type SaveStatus = NonNullable<Parameters<typeof EditorFrame>[0]["status"]>;
type EditIntent = { target: EditTarget };
type Conflict = NodeDetail | "deleted";
const autosaveDelay = 2200;

function editable(node: NodeDetail): Editable {
  const { title, body, purpose, state, pinned } = node;
  return { title, body, purpose, state, pinned };
}

function sameFields(a: Partial<Editable>, b: NodeDetail) {
  return editableFields.every((field) =>
    field === "entity_ids"
      ? a.entity_ids === undefined ||
        JSON.stringify(a.entity_ids) ===
          JSON.stringify((b.entities ?? []).map(({ id }) => id))
      : a[field] === b[field],
  );
}

export function NodeEditor({
  node,
  scope,
  store,
  language,
  editIntent,
  select,
  deleted = false,
  actions,
}: {
  node: NodeDetail;
  scope: DraftScope;
  store: DraftStore;
  language: string;
  editIntent?: EditIntent;
  select: (id: string) => void;
  deleted?: boolean;
  actions?: ReactNode;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const [base, setBase] = useState(node);
  const [candidates, setCandidates] = useState(() =>
    (store.list(scope.accountId, scope) as Draft<Editable>[]).sort(
      (a, b) => b.revision - a.revision,
    ),
  );
  const [draft, setDraft] = useState(() =>
    candidates.find((entry) => entry.tabId === store.tabId),
  );
  const current = useRef(draft);
  const adopted = useRef<Draft<Editable> | undefined>(undefined);
  const [stored, setStored] = useState(() => !draft || store.isStored(draft));
  const [status, setStatus] = useState<SaveStatus>(
    draft ? { state: "unsaved" } : { state: "idle" },
  );
  const [conflict, setConflict] = useState<Conflict | undefined>(() =>
    deleted && draft ? "deleted" : undefined,
  );
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [removedControls, setRemovedControls] = useState(false);
  const [picker, setPicker] = useState(false);
  const [pickedCards, setPickedCards] = useState<CardPickerSelection[]>([]);
  const [timing, setTiming] = useState(0);
  const composing = useRef(false);
  const pending = useRef(false);
  const autoBlocked = useRef(deleted || Boolean(draft?.retryRequired));
  const form = useRef<HTMLDivElement>(null);
  const values = { ...editable(base), ...draft?.fields };

  useEffect(() => {
    if (!current.current && !pending.current) setBase(node);
  }, [node]);
  useEffect(() => {
    if (deleted) {
      autoBlocked.current = true;
      if (current.current) setConflict("deleted");
    }
  }, [deleted]);

  useEffect(() => {
    if (editIntent) {
      form.current
        ?.querySelector<HTMLElement>(`[name="${editIntent.target}"]`)
        ?.focus();
    }
  }, [editIntent]);

  function publish(next?: Draft<Editable>) {
    current.current = next;
    setDraft(next);
  }

  function update<FieldName extends keyof Editable>(
    field: FieldName,
    input: Editable[FieldName],
  ) {
    const clean = typeof input === "string" ? cleanText(input) : input;
    if (clean !== input) setRemovedControls(true);
    const edited = {
      ...editable(base),
      ...current.current?.fields,
      [field]: clean,
    };
    const result = store.write<Editable>(
      scope,
      current.current?.revision ?? base.revision,
      edited.title || base.title,
      edited,
    );
    publish(result.draft);
    setStored(result.stored);
    setErrors((previous) => ({ ...previous, [field]: "" }));
    setStatus({ state: "unsaved" });
    setTiming((value) => value + 1);
    if ((field === "state" || field === "pinned") && !autoBlocked.current)
      void save(false);
  }

  async function latestNode() {
    return cache.fetchQuery({
      queryKey: outlineKeys.node(scope.projectId, scope.resourceId),
      queryFn: ({ signal }) =>
        loadNode(api, scope.projectId, scope.resourceId, signal),
    });
  }

  function reset(next: NodeDetail) {
    setBase(next);
    publish(undefined);
    setStored(true);
    setStatus({ state: "idle" });
    setErrors({});
    setRemovedControls(false);
    autoBlocked.current = false;
  }

  function saved(next: NodeDetail, snapshot: Draft<Editable>) {
    const newer = current.current;
    if (!newer || newer.version === snapshot.version) {
      reset(next);
      setStatus({ state: "saved" });
    } else if (sameFields(newer.fields, next)) {
      store.discard(newer);
      reset(next);
      setStatus({ state: "saved" });
    } else {
      const updated = store.write<Editable>(
        scope,
        next.revision,
        newer.title,
        newer.fields,
      );
      if (updated.stored) store.discard(newer);
      setBase(next);
      publish(updated.draft);
      setStored(updated.stored);
      setStatus({ state: "unsaved" });
      autoBlocked.current = false;
      setTiming((value) => value + 1);
    }
    if (adopted.current) {
      store.discard(adopted.current);
      adopted.current = undefined;
    }
    cache.setQueryData(
      outlineKeys.node(scope.projectId, scope.resourceId),
      next,
    );
    void cache.invalidateQueries({
      queryKey: outlineKeys.tree(scope.projectId),
      exact: true,
    });
    void cache.invalidateQueries({
      queryKey: outlineKeys.contents(scope.projectId),
      exact: true,
    });
  }

  async function save(manual: boolean, revision?: number) {
    const snapshot = current.current;
    if (
      !snapshot ||
      pending.current ||
      composing.current ||
      (!manual && autoBlocked.current)
    )
      return;
    if (deleted && revision === undefined) {
      setConflict("deleted");
      return;
    }
    pending.current = true;
    setStatus({ state: "saving" });
    setErrors({});
    try {
      let next: NodeDetail | undefined;
      await store.save(snapshot, async () => {
        next = await patchNode(api, snapshot, revision);
      });
      if (next) saved(next, snapshot);
    } catch (failure) {
      autoBlocked.current = true;
      if (failure instanceof DOMException && failure.name === "AbortError")
        return;
      const reason =
        failure instanceof ApiError
          ? failure.message
          : t("drafts:actionFailed");
      setStatus({ state: "failed", reason, onRetry: () => void save(true) });
      setStored(store.isStored(snapshot));
      if (failure instanceof ApiError) {
        setErrors(fieldErrors(failure, i18n, editableFields));
        if (failure.code === "not_found" || failure.status === 404)
          setConflict("deleted");
        if (failure.code === "revision_conflict") {
          try {
            setConflict(await latestNode());
          } catch (refreshError) {
            if (refreshError instanceof ApiError && refreshError.status === 404)
              setConflict("deleted");
            else if (refreshError instanceof ApiError) {
              setStatus({
                state: "failed",
                reason: refreshError.message,
                onRetry: () => void save(true),
              });
            }
          }
        } else if (
          failure.code === "network" ||
          failure.code === "unexpected"
        ) {
          await latestNode().catch(() => undefined);
        }
      } else {
        await latestNode().catch(() => undefined);
      }
      if (revision !== undefined) throw failure;
    } finally {
      pending.current = false;
    }
  }

  const saveAutomatically = useRef(() => void save(false));
  saveAutomatically.current = () => void save(false);

  useEffect(() => {
    if (timing === 0) return;
    const timeout = window.setTimeout(
      () => saveAutomatically.current(),
      autosaveDelay,
    );
    return () => window.clearTimeout(timeout);
  }, [timing]);

  function openDraft(candidate: Draft<Editable>) {
    adopted.current = candidate;
    const restored = store.write<Editable>(
      scope,
      candidate.revision,
      candidate.title,
      candidate.fields,
    );
    publish(restored.draft);
    setStored(restored.stored);
    setStatus({ state: "unsaved" });
    autoBlocked.current = true;
    setCandidates((entries) =>
      entries.filter((entry) => entry.version !== candidate.version),
    );
    if (deleted) setConflict("deleted");
  }

  function discard(next = node) {
    const original = current.current;
    if (original) store.discard(original);
    if (adopted.current) store.discard(adopted.current);
    adopted.current = undefined;
    reset(next);
  }

  function comparison() {
    const server = conflict && conflict !== "deleted" ? conflict : base;
    const describeState = (state: Editable["state"]) =>
      t(`common:codes.State.${state}`);
    const pin = (value: boolean) =>
      value ? t("outline:pinned") : t("outline:unpinned");
    return [
      { label: t("outline:title"), mine: values.title, current: server.title },
      {
        label: t("outline:body"),
        mine: values.body ?? "",
        current: server.body ?? "",
      },
      {
        label: t("outline:purpose"),
        mine: values.purpose ?? "",
        current: server.purpose ?? "",
      },
      {
        label: t("outline:state"),
        mine: describeState(values.state),
        current: describeState(server.state),
      },
      {
        label: t("outline:pin"),
        mine: pin(values.pinned),
        current: pin(server.pinned),
      },
      ...(values.entity_ids
        ? [
            {
              label: t("outline:involved"),
              mine: cardSelection(values.entity_ids)
                .map((card) => card.name ?? card.id)
                .join(" · "),
              current: (server.entities ?? [])
                .map((card) => ("name" in card ? card.name : card.id))
                .join(" · "),
            },
          ]
        : []),
    ];
  }

  function cardSelection(ids: string[]): CardPickerSelection[] {
    const known = new Map(
      [...(node.entities ?? []), ...pickedCards].map((card) => [card.id, card]),
    );
    return ids.map((id) => known.get(id) ?? { id, missing: true });
  }

  async function recoverDeleted() {
    const snapshot = current.current;
    if (!snapshot) return;
    let created: NodeDetail | undefined;
    try {
      await store.save(snapshot, async () => {
        created = await addNode(api, scope.projectId, values, true);
      });
    } catch (error) {
      if (
        !(error instanceof ApiError) ||
        error.code === "network" ||
        error.code === "unexpected"
      )
        await cache.invalidateQueries({
          queryKey: outlineKeys.tree(scope.projectId),
          exact: true,
        });
      throw error;
    }
    if (created) {
      if (adopted.current) store.discard(adopted.current);
      await cache.invalidateQueries({
        queryKey: outlineKeys.tree(scope.projectId),
        exact: true,
      });
      select(created.id);
    }
  }

  return (
    <div className={styles.editor}>
      <EditorFrame
        title={t("outline:node")}
        status={
          stored
            ? status
            : { state: "failed", reason: t("outline:storageFailed") }
        }
        onSave={() => (conflict ? setConflict(conflict) : void save(true))}
        actions={
          <>
            {actions}
            {!deleted && (
              <button
                className={styles.quiet}
                type="button"
                onClick={() => setPicker(true)}
              >
                {t("outline:editCards")}
              </button>
            )}
            {draft && status.state !== "saving" && (
              <button type="button" onClick={() => discard()}>
                {t("outline:discardDraft")}
              </button>
            )}
          </>
        }
      >
        {!draft &&
          candidates
            .filter((entry) => entry.tabId !== store.tabId)
            .map((entry) => (
              <Notice
                key={entry.version}
                action={
                  <button type="button" onClick={() => openDraft(entry)}>
                    {t("outline:openDraft")}
                  </button>
                }
              >
                {t("outline:earlierDraft")}
              </Notice>
            ))}
        {removedControls && <Notice>{t("outline:controlsRemoved")}</Notice>}
        <div
          className={styles.fields}
          ref={form}
          onCompositionStart={() => {
            composing.current = true;
          }}
          onCompositionEnd={() => {
            composing.current = false;
            setTiming((value) => value + 1);
          }}
          onBlur={() => void save(false)}
        >
          <Field
            label={t("outline:title")}
            className={styles.titleField}
            manuscript
            error={errors.title}
            hint={
              Array.from(values.title).length >= 180
                ? t("patterns:characterCount", {
                    length: Array.from(values.title).length,
                    limit: 200,
                  })
                : undefined
            }
            control={(props) => (
              <input
                {...props}
                name="title"
                lang={language}
                value={values.title}
                onChange={(event) => update("title", event.target.value)}
              />
            )}
          />
          <Field
            label={t("outline:body")}
            className={styles.manuscript}
            manuscript
            error={errors.body}
            control={(props) => (
              <GrowingTextarea
                {...props}
                className={styles.body}
                name="body"
                lang={language}
                limit={4000}
                value={values.body ?? ""}
                onChange={(value) => update("body", value)}
              />
            )}
          />
          <Field
            label={t("outline:purpose")}
            className={styles.manuscript}
            manuscript
            error={errors.purpose}
            control={(props) => (
              <GrowingTextarea
                {...props}
                className={styles.purpose}
                name="purpose"
                lang={language}
                limit={1000}
                value={values.purpose ?? ""}
                onChange={(value) => update("purpose", value)}
              />
            )}
          />
          <Field
            label={t("outline:state")}
            className={styles.nodeState}
            error={errors.state}
            control={(props) => (
              <select
                {...props}
                name="state"
                value={values.state}
                onChange={(event) =>
                  update("state", event.target.value as Editable["state"])
                }
              >
                {states.map((state) => (
                  <option key={state} value={state}>
                    {t(`common:codes.State.${state}`)}
                  </option>
                ))}
              </select>
            )}
          />
          <Field
            label={t("outline:pin")}
            className={styles.nodePin}
            error={errors.pinned}
            control={(props) => (
              <input
                {...props}
                type="checkbox"
                name="pinned"
                checked={values.pinned}
                onChange={(event) => update("pinned", event.target.checked)}
              />
            )}
          />
        </div>
        {conflict && (
          <ConflictDialog
            fields={comparison()}
            onClose={() => setConflict(undefined)}
            keepMine={
              conflict === "deleted"
                ? recoverDeleted
                : () => save(true, conflict.revision)
            }
            keepCurrent={
              conflict === "deleted" ? undefined : () => discard(conflict)
            }
          />
        )}
        {picker && !deleted && (
          <OutlinePicker
            project={scope.projectId}
            close={() => setPicker(false)}
            selected={cardSelection(
              values.entity_ids ?? (node.entities ?? []).map(({ id }) => id),
            )}
            change={(cards) => {
              setPickedCards(cards);
              update(
                "entity_ids",
                cards.map(({ id }) => id),
              );
            }}
          />
        )}
      </EditorFrame>
    </div>
  );
}
