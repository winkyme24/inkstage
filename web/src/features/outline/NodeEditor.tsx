import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, fieldErrors } from "../../api/errors";
import { QuietAction } from "../../shared/Actions";
import { ConflictDialog } from "../../shared/ConflictDialog";
import { Field, GrowingTextarea } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { EditorFrame } from "../../shared/ScreenLayout";
import { PinToggle, StateSelect } from "../../shared/VisualPieces";
import type { DraftScope, DraftStore } from "../../shared/draft-store";
import { useDraftedRecord } from "../../shared/useDraftedRecord";
import { DraftRecovery } from "../../shared/DraftRecovery";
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
  return { title, body, purpose, state, pinned };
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
}: {
  node: NodeDetail;
  scope: DraftScope;
  store: DraftStore;
  language: string;
  path?: ReactNode;
  editIntent?: EditIntent;
  select: (id: string) => void;
  deleted?: boolean;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const [removedControls, setRemovedControls] = useState(false);
  const form = useRef<HTMLDivElement>(null);
  const nodeKey = outlineKeys.node(scope.projectId, scope.resourceId);
  const editor = useDraftedRecord({
    store,
    scope,
    record: node,
    fields: editable,
    revision: (value) => value.revision,
    title: (values) => values.title || node.title,
    merge: (value, fields, revision) => ({
      ...value,
      ...fields,
      revision: revision ?? value.revision,
    }),
    load: async () => {
      const loaded = await cache.fetchQuery({
        queryKey: nodeKey,
        queryFn: ({ signal }) =>
          loadNode(api, scope.projectId, scope.resourceId, signal),
      });
      if (!loaded) throw new ApiError(0, "unexpected", t("errors:unexpected"));
      return loaded;
    },
    write: async (draft, conflict) => {
      const saved = await patchNode(api, draft, conflict?.revision);
      cache.setQueryData<NodeDetail>(nodeKey, (previous) =>
        previous && previous.revision > saved.revision ? previous : saved,
      );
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
  const { base, values, draft, stored, status, errors, conflict, setConflict } =
    editor;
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
    ].filter((field) => conflict === "deleted" || field.mine !== field.current);
  }

  async function recoverDeleted() {
    let created: NodeDetail | undefined;
    try {
      await editor.save(true, undefined, async () => {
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
      onSave={
        draft
          ? () => (conflict ? setConflict(conflict) : void editor.save())
          : undefined
      }
      actions={
        draft &&
        status.state !== "saving" && (
          <QuietAction
            ref={editor.discardButton}
            onPointerDown={(event) => event.currentTarget.focus()}
            onBlur={editor.resumeAfterDiscardFocus}
            onClick={() => discard()}
          >
            {t("outline:discardDraft")}
          </QuietAction>
        )
      }
    >
      {!draft && (
        <DraftRecovery
          candidates={editor.candidates}
          currentTab={store.tabId}
          owner={editor.owner}
          openDraft={editor.openDraft}
          discardSource={editor.discardSource}
        />
      )}
      {removedControls && <Notice>{t("outline:controlsRemoved")}</Notice>}
      {errors.state && <Notice tone="warning">{errors.state}</Notice>}
      {errors.pinned && <Notice tone="warning">{errors.pinned}</Notice>}
      <div className={styles.fields} ref={form} {...editor.fieldEvents}>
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
      </div>
      {conflict && (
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
          onClose={() => setConflict(undefined)}
          keepMine={async () => {
            if (conflict === "deleted") await recoverDeleted();
            else await editor.save(true, conflict);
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
