import {
  cacheVersionedRecord,
  keepNewestRevision,
} from "../../shared/record-cache";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, fieldErrors } from "../../api/errors";
import type { CardPickerSelection } from "../../shared/CardPicker";
import { OutlinePicker } from "./OutlinePicker";
import { QuietAction } from "../../shared/Actions";
import { ConflictDialog } from "../../shared/ConflictDialog";
import { Field, GrowingTextarea } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { EditorFrame } from "../../shared/ScreenLayout";
import { PinToggle, StateSelect } from "../../shared/VisualPieces";
import type { DraftScope, DraftStore } from "../../shared/draft-store";
import { useDraftedRecord } from "../../shared/useDraftedRecord";
import type { DraftSaveResult } from "../../shared/useDraftedRecord";
import { DraftRecovery } from "../../shared/DraftRecovery";
import { ConfirmDialog } from "../../shared/Dialog";
import { useActionFocus } from "../../shared/useActionFocus";
import { useApi } from "../../shell/api-context";
import {
  addNode,
  cleanText,
  editableFields,
  loadNode,
  patchNode,
} from "./outline-data";
import type { Editable, NodeDetail } from "./outline-data";
import type { EditTarget } from "./OutlineTree";
import { outlineKeys } from "./keys";
import styles from "./NodeEditor.module.css";

type EditIntent = { target: EditTarget };
const editableImmediate = ["state", "pinned"] as const;

function editable(node: NodeDetail): Editable {
  const { title, body, purpose, state, pinned } = node;
  return {
    title,
    body,
    purpose,
    state,
    pinned,
    entity_ids: (node.entities ?? []).map(({ id }) => id),
  };
}

export function NodeEditor({
  node,
  scope,
  store,
  language,
  path,
  editIntent,
  select,
  deleted = false,
  actions,
}: {
  node: NodeDetail;
  scope: DraftScope;
  store: DraftStore;
  language: string;
  path?: ReactNode;
  editIntent?: EditIntent;
  select: (id: string) => void;
  deleted?: boolean;
  actions?: (
    flushDraft: () => Promise<DraftSaveResult<NodeDetail>>,
  ) => ReactNode;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const [removedControls, setRemovedControls] = useState(false);
  const [picker, setPicker] = useState(false);
  const [pickedCards, setPickedCards] = useState<CardPickerSelection[]>([]);
  const form = useRef<HTMLDivElement>(null);
  const lastField = useRef<keyof Editable>(undefined);
  const focus = useActionFocus();
  const nodeKey = outlineKeys.node(scope.projectId, scope.resourceId);
  const editor = useDraftedRecord({
    store,
    scope,
    record: node,
    fields: editable,
    revision: (value) => value.revision,
    title: (values) => values.title || node.title,
    merge: (value, { entity_ids, ...fields }, revision) => ({
      ...value,
      ...fields,
      entities: entity_ids ? cardSelection(entity_ids) : value.entities,
      revision: revision ?? value.revision,
    }),
    load: async () => {
      const loaded = await cache.fetchQuery({
        queryKey: nodeKey,
        structuralSharing: keepNewestRevision,
        queryFn: ({ signal }) =>
          loadNode(api, scope.projectId, scope.resourceId, signal),
      });
      if (!loaded) throw new ApiError(0, "unexpected", t("errors:unexpected"));
      return loaded;
    },
    write: async (draft, conflict) => {
      const saved = await patchNode(api, draft, conflict?.revision);
      cacheVersionedRecord(cache, nodeKey, saved);
      return saved;
    },
    onSaved: () => {
      void cache.invalidateQueries({ queryKey: nodeKey, exact: true });
      void cache.invalidateQueries({
        queryKey: outlineKeys.tree(scope.projectId),
        exact: true,
      });
    },
    immediate: editableImmediate,
    deleted,
    describeError: (error, draft) =>
      draft.fields.title?.trim() === "" &&
      error instanceof ApiError &&
      error.status === 422
        ? t("outline:titleRequired")
        : undefined,
    errorFields: (error, draft) =>
      error instanceof ApiError
        ? {
            ...fieldErrors(error, i18n, editableFields),
            ...(draft.fields.title?.trim() === ""
              ? { title: t("outline:titleRequired") }
              : {}),
          }
        : {},
  });
  const { base, values, draft, stored, status, errors } = editor;
  const conflict = editor.conflict.current;
  useEffect(() => {
    if (editIntent) {
      form.current
        ?.querySelector<HTMLElement>(`[name="${editIntent.target}"]`)
        ?.focus();
    }
  }, [editIntent]);

  function update<Field extends keyof Editable>(
    field: Field,
    value: Editable[Field],
  ) {
    const clean = typeof value === "string" ? cleanText(value) : value;
    if (clean !== value) setRemovedControls(true);
    lastField.current = field;
    editor.update(field, clean as Editable[Field]);
  }

  function discard(next = node) {
    if (!editor.discard(next)) return false;
    setRemovedControls(false);
    return true;
  }

  function comparison() {
    const server = conflict && conflict !== "deleted" ? conflict : base;
    const describeState = (state: Editable["state"]) =>
      t(`common:codes.State.${state}`);
    const pin = (value: boolean) =>
      value ? t("outline:pinned") : t("outline:unpinned");
    return [
      {
        field: "title",
        label: t("outline:title"),
        mine: values.title,
        current: server.title,
      },
      {
        field: "body",
        label: t("outline:body"),
        mine: values.body ?? "",
        current: server.body ?? "",
      },
      {
        field: "purpose",
        label: t("outline:purpose"),
        mine: values.purpose ?? "",
        current: server.purpose ?? "",
      },
      {
        field: "state",
        label: t("outline:state"),
        mine: describeState(values.state),
        current: describeState(server.state),
      },
      {
        field: "pinned",
        label: t("outline:pin"),
        mine: pin(values.pinned),
        current: pin(server.pinned),
      },
      ...(values.entity_ids
        ? [
            {
              field: "entity_ids",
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
    ].filter(
      ({ field, mine, current }) =>
        conflict === "deleted" ||
        (draft && Object.hasOwn(draft.fields, field) && mine !== current),
    );
  }

  function cardSelection(ids: string[]): CardPickerSelection[] {
    const known = new Map(
      [...(node.entities ?? []), ...pickedCards].map((card) => [card.id, card]),
    );
    return ids.map((id) => known.get(id) ?? { id, missing: true });
  }

  async function recoverDeleted() {
    let created: NodeDetail | undefined;
    try {
      await editor.conflict.resolve(async () => {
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
      await cache.invalidateQueries({
        queryKey: outlineKeys.tree(scope.projectId),
        exact: true,
      });
      select(created.id);
    }
  }

  return (
    <EditorFrame
      title={values.title.trim() || base.title}
      metadata={{
        path,
        state: (
          <StateSelect
            state={values.state}
            onChange={(state) => update("state", state)}
          />
        ),
        pin: (
          <PinToggle
            pinned={values.pinned}
            onChange={(pinned) => update("pinned", pinned)}
          />
        ),
      }}
      status={
        stored
          ? status.state === "idle"
            ? { state: "saved" }
            : status
          : { state: "failed", reason: t("outline:storageFailed") }
      }
      onSave={draft ? () => void editor.save() : undefined}
      actions={
        <>
          {actions?.(editor.flushDraft)}
          {!deleted && (
            <QuietAction
              data-outline-editor-action
              onClick={() => setPicker(true)}
            >
              {t("outline:editCards")}
            </QuietAction>
          )}
        </>
      }
    >
      {!draft && <DraftRecovery {...editor.recovery} />}
      {removedControls && <Notice>{t("outline:controlsRemoved")}</Notice>}
      {errors.state && <Notice tone="warning">{errors.state}</Notice>}
      {errors.pinned && <Notice tone="warning">{errors.pinned}</Notice>}
      <div
        className={styles.fields}
        ref={form}
        {...editor.fieldEvents}
        onBlur={(event) => {
          const target = event.relatedTarget;
          // Let header actions receive their click before saving changes the layout.
          if (
            !event.currentTarget.contains(target) &&
            !target?.closest("[data-outline-editor-action]")
          )
            editor.fieldEvents.onBlur(event);
        }}
      >
        <Field
          label={t("outline:title")}
          variant="compact"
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
            <GrowingTextarea
              {...props}
              variant="title"
              name="title"
              lang={language}
              value={values.title}
              onChange={(value) =>
                update("title", value.replace(/[\r\n]+/gu, " "))
              }
            />
          )}
        />
        <Field
          label={t("outline:body")}
          variant="ruled"
          error={errors.body}
          control={(props) => (
            <GrowingTextarea
              {...props}
              variant="ruled"
              rows={4}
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
          variant="ruled"
          error={errors.purpose}
          control={(props) => (
            <GrowingTextarea
              {...props}
              variant="ruled"
              rows={3}
              name="purpose"
              lang={language}
              limit={1000}
              value={values.purpose ?? ""}
              onChange={(value) => update("purpose", value)}
            />
          )}
        />
        {draft && status.state !== "saving" && (
          <QuietAction
            ref={editor.discardButton}
            onPointerDown={(event) => event.currentTarget.focus()}
            onBlur={editor.resumeAfterDiscardFocus}
            onClick={editor.cancel.request}
          >
            {t("outline:discardDraft")}
          </QuietAction>
        )}
      </div>
      {editor.cancel.open && (
        <ConfirmDialog
          open
          destructive
          title={t("drafts:discardChangesTitle")}
          confirmLabel={t("outline:discardDraft")}
          restoreFocus={focus.restoreFocus}
          onOpenChange={(open) => {
            if (!open) editor.cancel.close();
          }}
          onConfirm={() => {
            if (!editor.cancel.discard()) return false;
            setRemovedControls(false);
            focus.afterDialog(
              () =>
                form.current?.querySelector<HTMLElement>(
                  `[name="${lastField.current ?? "title"}"]`,
                ) ?? form.current?.querySelector<HTMLElement>('[name="title"]'),
            );
          }}
        />
      )}
      {picker && !deleted && (
        <OutlinePicker
          project={scope.projectId}
          close={() => setPicker(false)}
          selected={cardSelection(
            values.entity_ids ?? (base.entities ?? []).map(({ id }) => id),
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
      {conflict && editor.conflict.open && (
        <ConflictDialog
          title={
            conflict === "deleted"
              ? undefined
              : t("outline:conflictTitle", { title: values.title })
          }
          fields={comparison()}
          lang={language}
          note={
            conflict === "deleted" ? undefined : t("outline:onlyChangedFields")
          }
          deleted={
            conflict === "deleted"
              ? {
                  title: t("outline:deletedDraft"),
                  description: t("outline:deletedDraftHelp"),
                  restoreLabel: t("outline:saveUnplaced"),
                }
              : undefined
          }
          onClose={editor.conflict.close}
          keepMine={async () => {
            if (conflict === "deleted") await recoverDeleted();
            else await editor.conflict.resolve();
          }}
          keepCurrent={
            conflict === "deleted"
              ? undefined
              : () => {
                  if (!discard(conflict))
                    throw new ApiError(
                      0,
                      "draft_discard_failed",
                      t("drafts:actionFailed"),
                    );
                }
          }
        />
      )}
    </EditorFrame>
  );
}
