import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import type { Api } from "../../api/client";
import { ApiError, fieldErrors } from "../../api/errors";
import { keys } from "../../api/keys";
import type { components } from "../../api/schema";
import { ConfirmDialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import type { Draft } from "../../shared/draft-store";
import { useApi } from "../../shell/api-context";
import { useSignedInUser } from "../../shell/user-context";
import { runKeys } from "./keys";
import { type Item, runPath } from "./queries";
import { useHelpDraft } from "./useHelpDraft";
import styles from "./Help.module.css";

const editableStates = [
  "open",
  "dismissed",
  "ignored",
  "fixed",
  "answered",
] as const;
export const noteResource = "assist-item-note";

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

export async function saveItemNote(api: Api, draft: Draft) {
  const [run, item] = draft.scope.resourceId.split(":");
  if (!run || !item || typeof draft.fields.note !== "string")
    throw new Error("Invalid assist note draft");
  await patchItem(api, draft.scope.projectId, run, item, {
    note: draft.fields.note,
  });
}

function failureText(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback;
}

export function ItemControls({
  item,
  projectId,
  title,
}: {
  item: Item;
  projectId: string;
  title: string;
}) {
  const { t, i18n } = useTranslation();
  const user = useSignedInUser();
  const api = useApi();
  const cache = useQueryClient();
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [idea, setIdea] = useState(false);
  const [discarding, setDiscarding] = useState(false);
  const pending = useRef(false);
  const draft = useHelpDraft<{ note: string }>(
    {
      accountId: user.id,
      projectId,
      resource: noteResource,
      resourceId: item.run_id + ":" + item.id,
    },
    title,
  );
  const refresh = () =>
    cache.invalidateQueries({
      queryKey: runKeys.detail(projectId, item.run_id),
    });
  const noteError =
    error instanceof ApiError
      ? fieldErrors(error, i18n, ["note"]).note
      : undefined;

  async function write(task: () => Promise<void>) {
    if (pending.current) return;
    pending.current = true;
    setBusy(true);
    setError(undefined);
    try {
      await task();
    } catch (failure) {
      if (!(failure instanceof DOMException && failure.name === "AbortError"))
        setError(failure);
    } finally {
      await refresh();
      pending.current = false;
      setBusy(false);
    }
  }
  return (
    <section className={styles.noteForm} aria-label={t("assist:itemRecord")}>
      <h3 className={styles.section}>{t("assist:itemRecord")}</h3>
      {item.state === "picked" || item.adoption_id ? (
        <p>{t("common:codes.ItemState.picked")}</p>
      ) : (
        <Field
          label={t("assist:itemState")}
          control={({ id, ...props }) => (
            <select
              {...props}
              id={id}
              disabled={busy}
              value={item.state}
              onChange={(event) => {
                const state = editableStates.find(
                  (value) => value === event.target.value,
                );
                if (state)
                  void write(async () => {
                    await patchItem(api, projectId, item.run_id, item.id, {
                      state,
                    });
                  });
              }}
            >
              {editableStates.map((state) => (
                <option key={state} value={state}>
                  {t(`common:codes.ItemState.${state}`)}
                </option>
              ))}
            </select>
          )}
        />
      )}
      <Field
        label={t("assist:itemNote")}
        error={noteError}
        control={(props) => (
          <textarea
            {...props}
            rows={3}
            maxLength={500}
            value={draft.fields.note ?? item.note ?? ""}
            disabled={busy || !draft.ready}
            onChange={(event) => {
              draft.change({ note: event.target.value });
              setError(undefined);
            }}
          />
        )}
      />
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
      {error !== undefined && !noteError && (
        <Notice tone="warning">
          {failureText(error, t("errors:writeOutcomeUnknown"))}
        </Notice>
      )}
      <div className={styles.links}>
        <button
          type="button"
          className={styles.quiet}
          disabled={busy || !draft.changed}
          onClick={() =>
            void write(() =>
              draft.save(async ({ note }) => {
                await patchItem(api, projectId, item.run_id, item.id, { note });
              }),
            )
          }
        >
          {t("assist:saveNote")}
        </button>
        {draft.changed && (
          <button
            type="button"
            className={styles.quiet}
            disabled={busy}
            onClick={() => setDiscarding(true)}
          >
            {t("assist:discard")}
          </button>
        )}
        {item.kind === "option" && (
          <button
            type="button"
            className={styles.quiet}
            disabled={busy}
            onClick={() => setIdea(true)}
          >
            {t("assist:sendIdea")}
          </button>
        )}
      </div>
      {discarding && (
        <ConfirmDialog
          open
          title={t("assist:discard")}
          description={t("assist:discardHelp")}
          onOpenChange={(open) => {
            if (!open) setDiscarding(false);
          }}
          confirmLabel={t("assist:discard")}
          destructive
          onConfirm={() => {
            draft.discard();
            setDiscarding(false);
          }}
        />
      )}
      {idea && (
        <SendIdea
          projectId={projectId}
          item={item}
          title={title}
          close={() => setIdea(false)}
        />
      )}
    </section>
  );
}

function SendIdea({
  projectId,
  item,
  title,
  close,
}: {
  projectId: string;
  item: Item;
  title: string;
  close: () => void;
}) {
  const { t, i18n } = useTranslation();
  const user = useSignedInUser();
  const api = useApi();
  const cache = useQueryClient();
  const [error, setError] = useState<unknown>();
  const [missing, setMissing] = useState(false);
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
  const suggested = proposal.length <= 4000 ? proposal : title;
  const text = draft.fields.text ?? suggested;
  const textError =
    error instanceof ApiError
      ? fieldErrors(error, i18n, ["text"]).text
      : undefined;
  const unknown =
    draft.retryRequired ||
    (error instanceof ApiError &&
      ["network", "unexpected"].includes(error.code));

  async function send() {
    if (!draft.ready) return false;
    if (!text.trim()) {
      setMissing(true);
      return false;
    }
    setError(undefined);
    try {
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
      });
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
      description={t("assist:sendIdeaHelp")}
      confirmLabel={t("assist:sendIdea")}
      onOpenChange={(open) => {
        if (!open) close();
      }}
      onConfirm={send}
    >
      <Field
        label={t("assist:ideaText")}
        error={textError ?? (missing ? t("assist:required") : undefined)}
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
    </ConfirmDialog>
  );
}
