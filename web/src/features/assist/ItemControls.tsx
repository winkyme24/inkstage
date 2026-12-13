import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import type { Api } from "../../api/client";
import { ApiError, fieldErrors } from "../../api/errors";
import { keys } from "../../api/keys";
import type { components } from "../../api/schema";
import { ConfirmDialog } from "../../shared/Dialog";
import { Field, GrowingTextarea } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { useSignedInUser } from "../../shell/user-context";
import { runKeys } from "./keys";
import { type Item, type Run, runPath } from "./queries";
import { useHelpDraft } from "./useHelpDraft";
import styles from "./Help.module.css";

type EditableState = Exclude<Item["state"], "picked">;
type NoteDraft = { note: string; state: EditableState };

// The state a tool produces is not necessarily available as an author action.
const editableStates = {
  answer: ["open", "dismissed"],
  option: ["open", "dismissed"],
  proposal: ["open", "dismissed"],
  finding: ["open", "ignored", "fixed"],
  question: ["open", "answered"],
  verdict: ["open"],
} as const satisfies Record<Item["kind"], readonly EditableState[]>;
export const noteResource = "assist-item-note";

function recalledIdea(key: string) {
  try {
    return localStorage.getItem(key) ?? undefined;
  } catch {
    return undefined;
  }
}

export async function patchItem(
  api: Api,
  project: string,
  run: string,
  item: string,
  body: components["schemas"]["ItemPatch"],
) {
  const { data } = await api.PATCH(
    "/api/projects/{project_id}/assist/runs/{run_id}/items/{item_id}",
    {
      params: { path: { ...runPath(project, run), item_id: item } },
      body,
    },
  );
  if (!data || data.id !== item)
    throw new Error("Missing confirmed item update");
  return data;
}

function failureText(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback;
}

function stateLabel(
  t: ReturnType<typeof useTranslation>["t"],
  kind: Item["kind"],
  state: EditableState,
) {
  if (kind === "finding" && state === "open") return t("assist:findingOpen");
  if (kind === "finding" && state === "fixed") return t("assist:findingFixed");
  if (kind === "question" && state === "open") return t("assist:questionOpen");
  return t(`common:codes.ItemState.${state}`);
}

export function ItemControls({
  item,
  projectId,
  title,
  trailing,
  ideaText,
}: {
  item: Item;
  projectId: string;
  title: string;
  trailing?: ReactNode;
  ideaText?: string;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const user = useSignedInUser();
  const ideaKey = `inkstage:assist-idea:${user.id}:${projectId}:${item.id}`;
  const [savedIdea, setSavedIdea] = useState(() => recalledIdea(ideaKey));
  const noteDraft = useHelpDraft<NoteDraft>(
    {
      accountId: user.id,
      projectId,
      resource: noteResource,
      resourceId: item.run_id + ":" + item.id,
    },
    title,
  );
  const [recording, setRecording] = useState(false);
  const [idea, setIdea] = useState(false);
  const [dismissing, setDismissing] = useState(false);
  const [error, setError] = useState<unknown>();
  const adopted = Boolean(item.adoption_id);
  const proposal = item.kind === "option" || item.kind === "proposal";
  const refresh = () =>
    cache.invalidateQueries({
      queryKey: runKeys.detail(projectId, item.run_id),
    });

  async function dismiss() {
    setDismissing(true);
    setError(undefined);
    try {
      await patchItem(api, projectId, item.run_id, item.id, {
        state: "dismissed",
      });
    } catch (failure) {
      if (!(failure instanceof DOMException && failure.name === "AbortError"))
        setError(failure);
    } finally {
      await refresh();
      setDismissing(false);
    }
  }

  return (
    <div className={styles.resultActions} data-kind={item.kind}>
      {(proposal || item.kind === "finding") && (
        <div className={styles.links}>
          {proposal && !adopted && item.state !== "dismissed" && (
            <button
              type="button"
              className={styles.quiet}
              disabled={dismissing}
              onClick={() => void dismiss()}
            >
              {t("assist:dismiss")}
            </button>
          )}
          {savedIdea ? (
            <Link
              className={styles.quiet}
              to={`/p/${projectId}/ideas/${savedIdea}`}
            >
              {t("assist:ideaSaved")}
            </Link>
          ) : (
            item.state !== "dismissed" && (
              <button
                type="button"
                className={styles.ideaButton}
                onClick={() => setIdea(true)}
              >
                {t("assist:sendIdea")}
              </button>
            )
          )}
        </div>
      )}
      <div className={styles.recordActions}>
        <button
          type="button"
          className={styles.quiet}
          disabled={dismissing}
          onClick={() => setRecording(true)}
        >
          {t("assist:record")}
        </button>
        {(noteDraft.changed || noteDraft.other) && (
          <span className={styles.metadata}>{t("assist:noteDraftKept")}</span>
        )}
        {(adopted ||
          (item.state !== "picked" &&
            (item.kind !== "finding" || item.state !== "open"))) && (
          <span className={styles.metadata}>
            {adopted
              ? t("assist:adopted")
              : stateLabel(t, item.kind, item.state as EditableState)}
          </span>
        )}
        {trailing}
      </div>
      {error !== undefined && (
        <Notice tone="warning">
          {failureText(error, t("errors:writeOutcomeUnknown"))}
        </Notice>
      )}
      {recording && (
        <RecordItem
          projectId={projectId}
          item={item}
          draft={noteDraft}
          close={() => setRecording(false)}
        />
      )}
      {idea && (
        <SendIdea
          projectId={projectId}
          item={item}
          title={title}
          ideaKey={ideaKey}
          ideaText={ideaText}
          sent={setSavedIdea}
          close={() => setIdea(false)}
        />
      )}
    </div>
  );
}

function RecordItem({
  item,
  projectId,
  draft,
  close,
}: {
  item: Item;
  projectId: string;
  draft: ReturnType<typeof useHelpDraft<NoteDraft>>;
  close: () => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [tooLong, setTooLong] = useState(false);
  const states: readonly EditableState[] = editableStates[item.kind];
  const editable = !item.adoption_id && states.length > 1;
  const state =
    states.find((choice) => choice === (draft.fields.state ?? item.state)) ??
    "open";
  const note = draft.fields.note ?? item.note ?? "";
  const errors =
    error instanceof ApiError
      ? fieldErrors(error, i18n, ["state", "note"])
      : {};

  async function save() {
    if (!draft.ready) return false;
    if (Array.from(note).length > 500) {
      setTooLong(true);
      return false;
    }
    setError(undefined);
    setBusy(true);
    try {
      let saved: Item | undefined;
      await draft.save(async () => {
        saved = await patchItem(
          api,
          projectId,
          item.run_id,
          item.id,
          editable ? { state, note } : { note },
        );
      });
      if (saved) {
        const updated = saved;
        cache.setQueryData<Run>(
          runKeys.detail(projectId, item.run_id),
          (run) =>
            run && "items" in run
              ? {
                  ...run,
                  items: run.items.map((row) =>
                    row.id === updated.id ? updated : row,
                  ),
                }
              : run,
        );
      }
      close();
    } catch (failure) {
      if (!(failure instanceof DOMException && failure.name === "AbortError"))
        setError(failure);
      return false;
    } finally {
      setBusy(false);
      void cache.invalidateQueries({
        queryKey: runKeys.detail(projectId, item.run_id),
      });
    }
  }

  return (
    <ConfirmDialog
      open
      title={
        item.kind === "finding"
          ? t("assist:recordFinding")
          : t("assist:recordOption")
      }
      onOpenChange={(open) => {
        if (!open) close();
      }}
      confirmLabel={t("assist:saveNote")}
      onConfirm={save}
    >
      <div className={styles.recordFields}>
        {item.adoption_id && <p>{t("assist:adopted")}</p>}
        {editable && (
          <Field
            label={t("assist:itemState")}
            error={errors.state}
            control={(props) => (
              <select
                {...props}
                disabled={busy || !draft.ready}
                value={state}
                onChange={(event) => {
                  const value = states.find(
                    (choice) => choice === event.target.value,
                  );
                  if (value) draft.change({ state: value });
                  setError(undefined);
                }}
              >
                {states.map((choice) => (
                  <option key={choice} value={choice}>
                    {stateLabel(t, item.kind, choice)}
                  </option>
                ))}
              </select>
            )}
          />
        )}
        <Field
          label={t("assist:itemNote")}
          error={errors.note ?? (tooLong ? t("assist:noteTooLong") : undefined)}
          control={(props) => (
            <GrowingTextarea
              {...props}
              variant="compact"
              value={note}
              limit={500}
              disabled={busy || !draft.ready}
              onChange={(value) => {
                draft.change({ note: value });
                setError(undefined);
                setTooLong(false);
              }}
            />
          )}
        />
      </div>
      {!draft.stored && (
        <Notice tone="warning">{t("assist:storageFailed")}</Notice>
      )}
      {draft.retryRequired && (
        <Notice tone="warning">{t("assist:noteRetry")}</Notice>
      )}
      {draft.other && (
        <p>
          {t("assist:otherDraft")}{" "}
          <button
            type="button"
            className={styles.quiet}
            onClick={draft.recover}
          >
            {t("assist:recover")}
          </button>
        </p>
      )}
      {draft.changed && (
        <button
          type="button"
          className={styles.quiet}
          disabled={busy}
          onClick={() => {
            draft.discard();
            setError(undefined);
          }}
        >
          {t("assist:discard")}
        </button>
      )}
      {error !== undefined && !errors.note && !errors.state && (
        <Notice tone="warning">
          {failureText(error, t("errors:writeOutcomeUnknown"))}
        </Notice>
      )}
    </ConfirmDialog>
  );
}
function SendIdea({
  projectId,
  item,
  title,
  ideaKey,
  ideaText,
  sent,
  close,
}: {
  projectId: string;
  item: Item;
  title: string;
  ideaKey: string;
  ideaText?: string;
  sent: (id: string) => void;
  close: () => void;
}) {
  const { t, i18n } = useTranslation();
  const user = useSignedInUser();
  const api = useApi();
  const cache = useQueryClient();
  const [error, setError] = useState<unknown>();
  const [missing, setMissing] = useState(false);
  const [dismissFailed, setDismissFailed] = useState(false);
  const draft = useHelpDraft<{ text: string }>(
    {
      accountId: user.id,
      projectId,
      resource: "assist-send-idea",
      resourceId: item.run_id + ":" + item.id,
    },
    title,
  );
  const summary =
    typeof item.content.holds_because === "string"
      ? item.content.holds_because
      : "";
  const proposal = [title, summary].filter(Boolean).join("\n\n");
  const suggested = ideaText ?? (proposal.length <= 4000 ? proposal : title);
  const text = draft.fields.text ?? suggested;
  const tooLong = Array.from(text).length > 4000;
  const textError =
    error instanceof ApiError
      ? fieldErrors(error, i18n, ["text"]).text
      : undefined;
  const unknown =
    draft.retryRequired ||
    (error instanceof ApiError &&
      ["network", "unexpected"].includes(error.code));

  async function send() {
    if (!draft.ready || unknown || dismissFailed || tooLong) return false;
    const existing = recalledIdea(ideaKey);
    if (existing) {
      sent(existing);
      close();
      return;
    }
    if (!text.trim()) {
      setMissing(true);
      return false;
    }
    setError(undefined);
    try {
      draft.change({ text });
      let ideaId: string | undefined;
      await draft.save(async () => {
        const { data } = await api.POST("/api/projects/{project_id}/ideas", {
          params: { path: { project_id: projectId } },
          body: { text },
        });
        if (!data?.id)
          throw new ApiError(
            201,
            "unexpected",
            t("errors:writeOutcomeUnknown"),
          );
        ideaId = data.id;
      });
      if (!ideaId) return false;
      sent(ideaId);
      try {
        localStorage.setItem(ideaKey, ideaId);
      } catch {
        // The receipt stays in the current view if storage is unavailable.
      }
      if (
        item.kind !== "finding" &&
        !item.adoption_id &&
        item.state !== "dismissed"
      ) {
        try {
          await patchItem(api, projectId, item.run_id, item.id, {
            state: "dismissed",
          });
        } catch {
          setDismissFailed(true);
          return false;
        } finally {
          void cache.invalidateQueries({
            queryKey: runKeys.detail(projectId, item.run_id),
          });
        }
      }
      close();
    } catch (failure) {
      if (!(failure instanceof DOMException && failure.name === "AbortError"))
        setError(failure);
      return false;
    } finally {
      void cache.invalidateQueries({
        queryKey: keys.projectData(projectId, "ideas"),
      });
    }
  }

  return (
    <ConfirmDialog
      open
      title={t("assist:sendIdea")}
      description={
        item.kind === "finding"
          ? t("assist:sendFindingIdeaHelp")
          : t("assist:sendIdeaHelp")
      }
      confirmLabel={t("assist:sendIdea")}
      confirmDisabled={unknown || dismissFailed || tooLong}
      onOpenChange={(open) => {
        if (!open) close();
      }}
      onConfirm={send}
    >
      <Field
        label={t("assist:ideaText")}
        error={
          textError ??
          (tooLong
            ? t("assist:ideaDraftTooLong")
            : missing
              ? t("assist:required")
              : undefined)
        }
        control={(props) => (
          <textarea
            {...props}
            rows={5}
            maxLength={4000}
            disabled={!draft.ready}
            value={text}
            onChange={(event) => {
              draft.change({ text: event.target.value });
              setMissing(false);
            }}
          />
        )}
      />
      {!draft.stored && (
        <Notice tone="warning">{t("assist:storageFailed")}</Notice>
      )}
      {draft.other && (
        <p>
          {t("assist:otherDraft")}{" "}
          <button
            type="button"
            className={styles.quiet}
            onClick={draft.recover}
          >
            {t("assist:recover")}
          </button>
        </p>
      )}
      {error !== undefined && !textError && (
        <Notice tone="warning">
          {failureText(error, t("errors:writeOutcomeUnknown"))}
        </Notice>
      )}
      {unknown && <Notice tone="warning">{t("assist:checkIdeas")}</Notice>}
      {dismissFailed && (
        <Notice tone="warning">{t("assist:ideaDismissFailed")}</Notice>
      )}
    </ConfirmDialog>
  );
}
