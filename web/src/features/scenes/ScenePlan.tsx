import { useQueries, useQueryClient } from "@tanstack/react-query";
import { useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { fieldErrors } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import type { CardPickerSelection } from "../../shared/CardPicker";
import { SelectionList } from "../../shared/Collection";
import { ConfirmDialog, Dialog } from "../../shared/Dialog";
import { Field, GrowingTextarea } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { CardStamp, CoverSwitch } from "../../shared/VisualPieces";
import type { DraftStore } from "../../shared/draft-store";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { SceneCardPicker } from "./SceneCardPicker";
import { sceneKeys } from "./keys";
import {
  loadScene,
  planFields,
  sceneResource,
  scopeFor,
  writeSceneDraft,
} from "./scene-data";
import type { Card, loadOutline, Scene } from "./scene-data";
import { useRevisionForm } from "./useRevisionForm";
import styles from "./Scenes.module.css";

type Picker = "cast" | "place" | "pov" | "extra" | "nodes";

function hasHiddenSide(card: Card) {
  const hidden = card.data.true_self;
  return (
    card.secret ||
    (card.kind === "character" &&
      hidden !== null &&
      typeof hidden === "object" &&
      Object.values(hidden).some(
        (value) => typeof value === "string" && value.trim(),
      ))
  );
}

export function ScenePlan({
  scene,
  nodes,
  store,
  onSaved,
  onRename,
  onWrite,
  onDelete,
}: {
  scene: Scene;
  nodes: Awaited<ReturnType<typeof loadOutline>>;
  store: DraftStore;
  onSaved: (saved: Scene) => void;
  onRename: () => void;
  onWrite: () => void;
  onDelete: () => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const project = useProject();
  const { id: account } = useSignedInUser();
  const cache = useQueryClient();
  const scope = useMemo(
    () => scopeFor(account, project.id, sceneResource, scene.id),
    [account, project.id, scene.id],
  );
  const form = useRevisionForm({
    store,
    scope,
    initial: planFields(scene),
    revision: scene.revision,
    title: scene.title,
  });
  const {
    notes,
    reveals,
    pov_id,
    target_length,
    extra_card_ids,
    cast,
    place_id,
    outline_node_ids,
  } = form.values;
  const [picker, setPicker] = useState<Picker>();
  const [review, setReview] = useState<Scene>();
  const [discard, setDiscard] = useState(false);
  const [discardFailed, setDiscardFailed] = useState(false);
  const [saved, setSaved] = useState(false);
  const [showCover, setShowCover] = useState(true);
  const [involvedOpen, setInvolvedOpen] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const involvedTrigger = useRef<HTMLButtonElement>(null);
  const ids = Array.from(
    new Set([
      ...cast.map(({ character_id }) => character_id),
      ...(place_id ? [place_id] : []),
      ...(pov_id ? [pov_id] : []),
      ...extra_card_ids,
    ]),
  );
  const cards = useQueries({
    queries: ids.map((id) => ({
      queryKey: sceneKeys.card(project.id, id),
      queryFn: async ({ signal }) =>
        (
          await api.GET("/api/projects/{project_id}/entities/{entity_id}", {
            params: { path: { project_id: project.id, entity_id: id } },
            signal,
          })
        ).data! as Card,
    })),
  });
  const byId = new Map(
    cards.flatMap(({ data }) => (data ? [[data.id, data] as const] : [])),
  );
  const selectionOf = (items: string[]): CardPickerSelection[] =>
    items.map((id) => byId.get(id) ?? { id, missing: true });
  const revealVisible = Boolean(
    reveals || cards.some(({ data }) => data && hasHiddenSide(data)),
  );
  const labels = {
    cast: t("scenes:cast"),
    place: t("scenes:place"),
    pov: t("scenes:pov"),
    extra: t("scenes:extra"),
    nodes: t("scenes:nodes"),
  };
  const errors = form.error
    ? fieldErrors(form.error, i18n, [
        "brief.notes",
        "brief.reveals",
        "brief.target_length",
        "brief.pov_id",
        "place_id",
        "cast",
      ])
    : {};
  const needsReview =
    form.draft?.retryRequired ||
    form.error?.code === "revision_conflict" ||
    Boolean(form.draft && form.draft.revision !== scene.revision);
  function cardNames(values: string[], missing?: boolean) {
    const names = values.map(
      (id) => byId.get(id)?.name ?? t("scenes:cardUnavailable"),
    );
    if (missing) names.push(t("scenes:cardUnavailable"));
    return names.join(t("scenes:listSeparator")) || t("scenes:none");
  }

  async function save() {
    if (needsReview) return;
    await form.save(async (draft) => {
      const result = await writeSceneDraft(api, draft, scene);
      onSaved(result);
      setSaved(true);
      return result.revision;
    });
  }

  async function checkLatest() {
    try {
      const latest = await cache.fetchQuery({
        queryKey: sceneKeys.detail(project.id, scene.id),
        staleTime: 0,
        queryFn: ({ signal }) => loadScene(api, project.id, scene.id, signal),
      });
      setReview(latest);
    } catch (error) {
      form.report(error);
    }
  }

  const pickerIds =
    picker === "place"
      ? place_id
        ? [place_id]
        : []
      : picker === "pov"
        ? pov_id
          ? [pov_id]
          : []
        : picker === "extra"
          ? extra_card_ids
          : cast.map((member) => member.character_id);

  function involvedCards() {
    return (
      <div className={styles.involvedCards}>
        {showCover && (
          <img
            className={styles.cover}
            src="/assets/lighthouse.svg"
            alt=""
            width={340}
            height={218}
          />
        )}
        <div className={styles.titleLine}>
          <strong lang={project.writing_language}>{project.name}</strong>
          <CoverSwitch visible={showCover} onChange={setShowCover} />
        </div>
        {ids.length === 0 ? (
          <p>{t("scenes:none")}</p>
        ) : (
          <section>
            <h3>{t("scenes:linkedCards")}</h3>
            <ul className={styles.cards}>
              {ids.map((id) => (
                <li key={id}>
                  {byId.has(id) && (
                    <CardStamp>{Array.from(byId.get(id)!.name)[0]}</CardStamp>
                  )}
                  <div>
                    <strong lang={project.writing_language}>
                      {byId.get(id)?.name ?? t("scenes:cardUnavailable")}
                    </strong>
                    {byId.has(id) && (
                      <span className={styles.cardKind}>
                        {t(`common:codes.EntityKind.${byId.get(id)!.kind}`)}
                      </span>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </section>
        )}
        {cards.some(({ isError }) => isError) && (
          <QuietAction
            onClick={() => {
              cards
                .filter(({ isError }) => isError)
                .forEach(({ refetch }) => void refetch());
            }}
          >
            {t("scenes:retry")}
          </QuietAction>
        )}
      </div>
    );
  }

  return (
    <div className={styles.planColumns} data-expanded={expanded || undefined}>
      <section className={styles.plan} aria-labelledby="scene-title">
        <div className={styles.titleLine}>
          <h1 id="scene-title" lang={project.writing_language}>
            {scene.title}
          </h1>
          <div className={styles.actions}>
            {scene.chosen_version_id && <span>{t("scenes:chosen")}</span>}
            {scene.chosen_unfinished && <span>{t("scenes:unfinished")}</span>}
            <QuietAction onClick={onRename}>{t("scenes:rename")}</QuietAction>
            <QuietAction
              destructive
              disabled={Boolean(form.draft)}
              onClick={onDelete}
            >
              {t("scenes:delete")}
            </QuietAction>
            <span className={styles.planReceipt} role="status">
              {form.busy
                ? t("patterns:saving")
                : form.draft
                  ? t("scenes:unsaved")
                  : saved
                    ? t("patterns:saved")
                    : ""}
            </span>
            <QuietAction
              ref={involvedTrigger}
              className={styles.involvedToggle}
              aria-expanded={involvedOpen}
              aria-haspopup="dialog"
              onClick={() => setInvolvedOpen(true)}
            >
              {t("scenes:involved")}
            </QuietAction>
          </div>
        </div>
        <div className={styles.planTabs}>
          <h2 className={styles.planHeading}>{t("scenes:plan")}</h2>
          <QuietAction onClick={onWrite}>{t("scenes:editDraft")}</QuietAction>
        </div>
        {scene.draft_differs && <Notice>{t("scenes:draftDiffersHelp")}</Notice>}
        <form
          className={styles.planForm}
          {...form.composition}
          onSubmit={(event) => {
            event.preventDefault();
            void save();
          }}
        >
          <Field
            className={styles.notes}
            variant="ruled"
            label={t("scenes:notes")}
            error={errors["brief.notes"]}
            control={(props) => (
              <GrowingTextarea
                {...props}
                variant="ruled"
                rows={5}
                limit={4000}
                lang={project.writing_language}
                value={notes}
                onChange={(value) => form.change("notes", value)}
              />
            )}
          />
          {form.error && <Notice tone="warning">{form.error.message}</Notice>}
          {!form.stored && (
            <Notice tone="warning">{t("scenes:storageFailure")}</Notice>
          )}
          {discardFailed && (
            <Notice tone="warning">{t("scenes:discardFailure")}</Notice>
          )}
          {needsReview && (
            <Notice
              tone="warning"
              action={
                <QuietAction onClick={() => void checkLatest()}>
                  {t("scenes:checkLatest")}
                </QuietAction>
              }
            >
              {t("scenes:reviewRequired")}
            </Notice>
          )}
          <details
            className={styles.details}
            onToggle={(event) => setExpanded(event.currentTarget.open)}
          >
            <summary>{t("scenes:more")}</summary>
            <Field
              variant="scene"
              label={labels.nodes}
              control={(props) => (
                <div>
                  <ul className={styles.links}>
                    {nodes
                      .filter(({ id }) => outline_node_ids.includes(id))
                      .map((node) => (
                        <li key={node.id}>
                          <Link
                            to={{
                              pathname: `/p/${project.id}`,
                              search: new URLSearchParams({
                                node: node.id,
                              }).toString(),
                            }}
                            lang={project.writing_language}
                          >
                            {node.title}
                          </Link>
                        </li>
                      ))}
                  </ul>
                  <QuietAction {...props} onClick={() => setPicker("nodes")}>
                    {t("scenes:editNodes")}
                  </QuietAction>
                </div>
              )}
            />
            <div className={styles.fieldsGrid}>
              <Field
                variant="scene"
                label={labels.cast}
                error={errors.cast}
                control={(props) => (
                  <QuietAction {...props} onClick={() => setPicker("cast")}>
                    {cardNames(
                      cast.map(({ character_id }) => character_id),
                      Boolean(scene.missing_cards.cast.length),
                    )}
                  </QuietAction>
                )}
              />
              <Field
                variant="scene"
                label={labels.place}
                error={errors.place_id}
                control={(props) => (
                  <QuietAction {...props} onClick={() => setPicker("place")}>
                    {cardNames(
                      place_id ? [place_id] : [],
                      Boolean(scene.missing_cards.place_id),
                    )}
                  </QuietAction>
                )}
              />
              <Field
                variant="scene"
                label={labels.pov}
                error={errors["brief.pov_id"]}
                control={(props) => (
                  <QuietAction {...props} onClick={() => setPicker("pov")}>
                    {cardNames(
                      pov_id ? [pov_id] : [],
                      Boolean(scene.missing_cards.pov_id),
                    )}
                  </QuietAction>
                )}
              />
              <Field
                variant="scene"
                label={t("scenes:targetLength")}
                error={errors["brief.target_length"]}
                control={(props) => (
                  <input
                    {...props}
                    type="number"
                    min={1}
                    max={8000}
                    value={target_length ?? ""}
                    placeholder={t("scenes:projectDefault")}
                    onChange={(event) =>
                      form.change(
                        "target_length",
                        event.currentTarget.value
                          ? event.currentTarget.valueAsNumber
                          : null,
                      )
                    }
                  />
                )}
              />
            </div>
            {revealVisible && (
              <Field
                variant="scene"
                label={t("scenes:reveals")}
                hint={t("scenes:revealsHelp")}
                error={errors["brief.reveals"]}
                control={(props) => (
                  <textarea
                    {...props}
                    lang={project.writing_language}
                    maxLength={500}
                    rows={2}
                    value={reveals}
                    onChange={(event) =>
                      form.change("reveals", event.currentTarget.value)
                    }
                  />
                )}
              />
            )}
            <details className={styles.details}>
              <summary>{labels.extra}</summary>
              <QuietAction onClick={() => setPicker("extra")}>
                {cardNames(
                  extra_card_ids,
                  Boolean(scene.missing_cards.extra_card_ids.length),
                )}
              </QuietAction>
            </details>
          </details>
          <div className={styles.planActions}>
            <PrimaryAction
              type="submit"
              disabled={!form.draft || form.busy || needsReview}
            >
              {t("patterns:save")}
            </PrimaryAction>
            {form.draft && (
              <QuietAction
                disabled={form.busy}
                onClick={() => setDiscard(true)}
              >
                {t("scenes:discard")}
              </QuietAction>
            )}
          </div>
        </form>
      </section>
      <aside className={styles.involved} aria-label={t("scenes:involved")}>
        <h2>{t("scenes:involved")}</h2>
        {involvedCards()}
      </aside>
      <Dialog
        open={involvedOpen}
        onOpenChange={setInvolvedOpen}
        title={t("scenes:involved")}
        restoreFocus={() => involvedTrigger.current}
      >
        {involvedCards()}
      </Dialog>
      {picker && picker !== "nodes" && (
        <SceneCardPicker
          project={project.id}
          title={labels[picker]}
          initial={selectionOf(pickerIds)}
          kind={
            picker === "place"
              ? "place"
              : picker === "extra"
                ? undefined
                : "character"
          }
          max={
            picker === "place" || picker === "pov"
              ? 1
              : Math.max(20, pickerIds.length)
          }
          close={() => setPicker(undefined)}
          change={(selection) => {
            const ids = selection.map(({ id }) => id);
            if (picker === "place") form.change("place_id", ids[0] ?? null);
            else if (picker === "pov") form.change("pov_id", ids[0] ?? null);
            else if (picker === "extra") form.change("extra_card_ids", ids);
            else
              form.change(
                "cast",
                ids.map(
                  (id) =>
                    cast.find(({ character_id }) => character_id === id) ?? {
                      character_id: id,
                    },
                ),
              );
          }}
        />
      )}
      {picker === "nodes" && (
        <NodePicker
          nodes={nodes}
          selected={outline_node_ids}
          close={() => setPicker(undefined)}
          change={(ids) => form.change("outline_node_ids", ids)}
        />
      )}
      {review && (
        <ConfirmDialog
          open
          title={t("scenes:latestPlan")}
          description={t("scenes:reviewDescription")}
          confirmLabel={t("scenes:keepEdits")}
          onOpenChange={(open) => {
            if (!open) setReview(undefined);
          }}
          onConfirm={() => {
            if (!form.review(planFields(review), review.revision)) {
              setDiscardFailed(true);
              return false;
            }
            setReview(undefined);
          }}
        >
          {review.brief.notes && (
            <p lang={project.writing_language}>{review.brief.notes}</p>
          )}
          {review.brief.reveals && (
            <p lang={project.writing_language}>{review.brief.reveals}</p>
          )}
        </ConfirmDialog>
      )}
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
            if (!form.discard()) setDiscardFailed(true);
            setDiscard(false);
          }}
        />
      )}
    </div>
  );
}

function NodePicker({
  nodes,
  selected,
  close,
  change,
}: {
  nodes: Awaited<ReturnType<typeof loadOutline>>;
  selected: string[];
  close: () => void;
  change: (ids: string[]) => void;
}) {
  const { t } = useTranslation();
  const [ids, setIds] = useState(selected);
  return (
    <Dialog
      open
      title={t("scenes:nodes")}
      onOpenChange={(open) => {
        if (!open) close();
      }}
      actions={
        <>
          <QuietAction onClick={close}>{t("patterns:cancel")}</QuietAction>
          <PrimaryAction
            onClick={() => {
              change(ids);
              close();
            }}
          >
            {t("scenes:useNodes")}
          </PrimaryAction>
        </>
      }
    >
      <SelectionList
        layout="outline"
        density="compact"
        label={t("scenes:nodes")}
        rows={nodes.map((node) => ({
          ...node,
          actions: (
            <input
              type="checkbox"
              aria-label={node.title}
              checked={ids.includes(node.id)}
              onChange={(event) => {
                const checked = event.currentTarget.checked;
                setIds((previous) =>
                  checked
                    ? [...previous, node.id]
                    : previous.filter((id) => id !== node.id),
                );
              }}
            />
          ),
        }))}
        empty={<p>{t("scenes:noOutline")}</p>}
      />
    </Dialog>
  );
}
