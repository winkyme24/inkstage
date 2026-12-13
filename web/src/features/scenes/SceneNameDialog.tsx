import { useQueryClient } from "@tanstack/react-query";
import { useId, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { fieldErrors } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { ConfirmDialog, Dialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import type { DraftStore } from "../../shared/draft-store";
import { useApi } from "../../shell/api-context";
import { useSignedInUser } from "../../shell/user-context";
import { sceneKeys } from "./keys";
import {
  changeSceneRevision,
  loadScene,
  patchScene,
  scopeFor,
} from "./scene-data";
import type { loadOutline, Scene, SceneSummary } from "./scene-data";
import { useRevisionForm } from "./useRevisionForm";
import styles from "./Scenes.module.css";

const unplaced = "$unplaced";

export function SceneNameDialog({
  project,
  existing,
  placed,
  nodes,
  store,
  close,
  saved,
  inspect,
}: {
  project: string;
  existing?: SceneSummary;
  placed: SceneSummary[];
  nodes: Awaited<ReturnType<typeof loadOutline>>;
  store: DraftStore;
  close: () => void;
  saved: (scene: Scene) => void;
  inspect: () => Promise<readonly SceneSummary[]>;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const { id: accountId } = useSignedInUser();
  const scope = useMemo(
    () => scopeFor(accountId, project, "scene-name", existing?.id ?? "new"),
    [accountId, project, existing?.id],
  );
  const form = useRevisionForm({
    store,
    scope,
    initial: { title: existing?.title ?? "", position: unplaced, node: "" },
    revision: existing?.revision ?? 0,
    title: existing?.title ?? t("scenes:newScene"),
  });
  const fields = form.error ? fieldErrors(form.error, i18n, ["title"]) : {};
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const composing = useRef(false);
  const [discard, setDiscard] = useState(false);
  const [discardFailed, setDiscardFailed] = useState(false);
  const [latest, setLatest] = useState<SceneSummary>();
  const [matching, setMatching] = useState<boolean>();
  function requestClose() {
    if (form.draft) setDiscard(true);
    else close();
  }

  async function submit() {
    if (composing.current || !form.values.title.trim()) return;
    let result: Scene | undefined;
    if (
      (await form.save(async ({ revision }) => {
        const title = form.values.title.trim();
        const { position, node } = form.values;
        result = existing
          ? await changeSceneRevision(
              store,
              accountId,
              project,
              existing.id,
              revision,
              () => patchScene(api, project, existing.id, { title, revision }),
            )
          : (
              await api.POST("/api/projects/{project_id}/scenes", {
                params: { path: { project_id: project } },
                body: {
                  title,
                  placement: {
                    placed: position !== unplaced,
                    before_id:
                      position && position !== unplaced ? position : null,
                  },
                  outline_node_ids: node ? [node] : [],
                },
              })
            ).data!;
        return result.revision;
      })) &&
      result
    )
      saved(result);
  }

  async function checkScene() {
    try {
      if (!existing) {
        const scenes = await inspect();
        setMatching(
          scenes.some(({ title }) => title === form.values.title.trim()),
        );
        return;
      }
      setLatest(
        await cache.fetchQuery({
          queryKey: sceneKeys.detail(project, existing.id),
          staleTime: 0,
          queryFn: ({ signal }) => loadScene(api, project, existing.id, signal),
        }),
      );
    } catch (error) {
      form.report(error);
    }
  }

  return (
    <>
      <Dialog
        open
        title={existing ? t("scenes:rename") : t("scenes:newScene")}
        initialFocus={input}
        busy={form.busy}
        onOpenChange={(open) => {
          if (!open) requestClose();
        }}
        actions={
          <>
            <QuietAction disabled={form.busy} onClick={requestClose}>
              {t("patterns:cancel")}
            </QuietAction>
            <PrimaryAction
              type="submit"
              form={id}
              disabled={
                !form.draft ||
                form.draft.retryRequired ||
                form.busy ||
                form.error?.code === "revision_conflict" ||
                !form.values.title.trim()
              }
            >
              {form.busy
                ? t("patterns:saving")
                : existing
                  ? t("patterns:save")
                  : t("scenes:create")}
            </PrimaryAction>
          </>
        }
      >
        <form
          id={id}
          className={styles.nameForm}
          {...form.composition}
          onCompositionStart={(event) => {
            composing.current = true;
            form.composition.onCompositionStart();
            event.stopPropagation();
          }}
          onCompositionEnd={() => {
            composing.current = false;
            form.composition.onCompositionEnd();
          }}
          onKeyDown={(event) => {
            form.composition.onKeyDown(event);
            if (
              event.key === "Enter" &&
              (composing.current ||
                event.nativeEvent.isComposing ||
                event.keyCode === 229)
            )
              event.preventDefault();
          }}
          onSubmit={(event) => {
            event.preventDefault();
            void submit();
          }}
        >
          <Field
            variant="scene"
            label={t("scenes:sceneName")}
            error={fields.title}
            control={(props) => (
              <input
                {...props}
                ref={input}
                value={form.values.title}
                required
                maxLength={200}
                readOnly={form.busy}
                onChange={(event) =>
                  form.change("title", event.currentTarget.value)
                }
              />
            )}
          />
          {!existing && (
            <>
              <Field
                variant="scene"
                label={t("scenes:position")}
                control={(props) => (
                  <select
                    {...props}
                    value={form.values.position}
                    disabled={form.busy}
                    onChange={(event) =>
                      form.change("position", event.currentTarget.value)
                    }
                  >
                    <option value={unplaced}>{t("scenes:unplaced")}</option>
                    <option value="">{t("scenes:atEnd")}</option>
                    {placed.map((scene) => (
                      <option key={scene.id} value={scene.id}>
                        {t("scenes:before", { title: scene.title })}
                      </option>
                    ))}
                  </select>
                )}
              />
              <Field
                variant="scene"
                label={t("scenes:nodes")}
                hint={t("scenes:createHint")}
                control={(props) => (
                  <select
                    {...props}
                    value={form.values.node}
                    disabled={form.busy}
                    onChange={(event) =>
                      form.change("node", event.currentTarget.value)
                    }
                  >
                    <option value="">{t("scenes:noNode")}</option>
                    {nodes.map((node) => (
                      <option key={node.id} value={node.id}>
                        {node.title}
                      </option>
                    ))}
                  </select>
                )}
              />
            </>
          )}
          {form.error && !fields.title && (
            <Notice tone="warning">{form.error.message}</Notice>
          )}
          {!form.stored && (
            <Notice tone="warning">{t("scenes:storageFailure")}</Notice>
          )}
          {discardFailed && (
            <Notice tone="warning">{t("scenes:discardFailure")}</Notice>
          )}
          {(form.error?.code === "revision_conflict" ||
            form.draft?.retryRequired) && (
            <QuietAction onClick={() => void checkScene()}>
              {existing ? t("scenes:checkLatest") : t("scenes:checkList")}
            </QuietAction>
          )}
          {latest && (
            <>
              <p>{t("scenes:latestTitle", { title: latest.title })}</p>
              <QuietAction
                onClick={() => {
                  form.review(
                    { ...form.values, title: latest.title },
                    latest.revision,
                  );
                  setLatest(undefined);
                }}
              >
                {t("scenes:keepEdits")}
              </QuietAction>
            </>
          )}
          {matching !== undefined && form.draft?.retryRequired && (
            <>
              <p>
                {matching
                  ? t("scenes:matchingScene")
                  : t("scenes:noMatchingScene")}
              </p>
              <QuietAction
                onClick={() => {
                  if (
                    !form.review({ title: "", position: unplaced, node: "" }, 0)
                  )
                    setDiscardFailed(true);
                  setMatching(undefined);
                }}
              >
                {t("scenes:enableCreate")}
              </QuietAction>
            </>
          )}
        </form>
      </Dialog>
      {discard && (
        <ConfirmDialog
          open
          destructive
          title={t("scenes:discardTitle")}
          confirmLabel={t("scenes:discard")}
          onOpenChange={(open) => {
            if (!open) setDiscard(false);
          }}
          onConfirm={() => {
            if (form.discard()) close();
            else {
              setDiscard(false);
              setDiscardFailed(true);
            }
          }}
        />
      )}
    </>
  );
}
