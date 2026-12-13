import { useQueries, useQueryClient } from "@tanstack/react-query";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { fieldErrors } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import type { CardPickerSelection } from "../../shared/CardPicker";
import { SelectionList } from "../../shared/Collection";
import { ConfirmDialog, Dialog } from "../../shared/Dialog";
import { useActionFocus } from "../../shared/useActionFocus";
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
import type { Card, loadOutline, PlanFields, Scene } from "./scene-data";
import { ReviewFieldsDialog } from "./ReviewFieldsDialog";
import type { ReviewField } from "./ReviewFieldsDialog";
import { SceneRuns } from "./SceneRuns";
import { useRevisionForm } from "./useRevisionForm";
import styles from "./Scenes.module.css";

type Picker = "cast" | "place" | "pov" | "extra" | "nodes";
const planInputs = [
  "brief.notes",
  "brief.reveals",
  "brief.target_length",
  "brief.pov_id",
  "brief.extra_card_ids",
  "place_id",
  "cast",
  "outline_node_ids",
] as const;
type PlanInput = (typeof planInputs)[number];
const referenceFields = [
  "cast",
  "place_id",
  "pov_id",
  "extra_card_ids",
] as const;

function cardReferences(fields: PlanFields) {
  return [
    ...fields.cast.map(({ character_id }) => character_id),
    ...(fields.place_id ? [fields.place_id] : []),
    ...(fields.pov_id ? [fields.pov_id] : []),
    ...fields.extra_card_ids,
  ];
}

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
  onCompare,
  onDelete,
}: {
  scene: Scene;
  nodes: Awaited<ReturnType<typeof loadOutline>>;
  store: DraftStore;
  onSaved: (saved: Scene) => void;
  onRename: () => void;
  onWrite: () => void;
  onCompare: () => void;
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
  const discardFocus = useActionFocus();
  const [discardFailed, setDiscardFailed] = useState(false);
  const [saved, setSaved] = useState(false);
  const [showCover, setShowCover] = useState(true);
  const [involvedOpen, setInvolvedOpen] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [checked, setChecked] = useState(false);
  const [focusError, setFocusError] = useState<{ name: PlanInput }>();
  const involvedTrigger = useRef<HTMLButtonElement>(null);
  const details = useRef<HTMLDetailsElement>(null);
  const extraDetails = useRef<HTMLDetailsElement>(null);
  const formElement = useRef<HTMLFormElement>(null);
  const ids = Array.from(new Set(cardReferences(form.values)));
  const savedPlan = review ? planFields(review) : undefined;
  const differingCardIds = savedPlan
    ? new Set(
        referenceFields.flatMap((key) => {
          const mine = form.values[key];
          const saved = savedPlan[key];
          if (!form.differsFromSaved(key, saved)) return [];
          if (key === "cast")
            return [...form.values.cast, ...savedPlan.cast].map(
              ({ character_id }) => character_id,
            );
          return [mine, saved]
            .flat()
            .filter((id): id is string => typeof id === "string");
        }),
      )
    : new Set<string>();
  const queriedIds = Array.from(new Set([...ids, ...differingCardIds]));
  const cards = useQueries({
    queries: queriedIds.map((id) => ({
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
  const reviewCards = cards.filter((_, index) =>
    differingCardIds.has(queriedIds[index]!),
  );
  const selectionOf = (items: string[]): CardPickerSelection[] =>
    items.map((id) => byId.get(id) ?? { id, missing: true });
  const revealVisible = Boolean(
    reveals ||
    ids.some((id) => {
      const card = byId.get(id);
      return card && hasHiddenSide(card);
    }),
  );
  const labels = {
    cast: t("scenes:cast"),
    place: t("scenes:place"),
    pov: t("scenes:pov"),
    extra: t("scenes:extra"),
    nodes: t("scenes:nodes"),
  };
  const serverErrors = useMemo(
    () => (form.error ? fieldErrors(form.error, i18n, [...planInputs]) : {}),
    [form.error, i18n],
  );
  const invalidTarget =
    target_length !== null &&
    (!Number.isInteger(target_length) ||
      target_length < 1 ||
      target_length > 8000);
  const invalidReveal = /[\r\n\u2028\u2029]/u.test(reveals);
  const invalidField = invalidTarget
    ? "brief.target_length"
    : invalidReveal
      ? "brief.reveals"
      : undefined;
  const errors: Partial<Record<PlanInput, string>> = {
    ...serverErrors,
    ...(checked && invalidTarget
      ? { "brief.target_length": t("scenes:targetInvalid") }
      : {}),
    ...(checked && invalidReveal
      ? { "brief.reveals": t("scenes:revealOneLine") }
      : {}),
  };
  useLayoutEffect(() => {
    const field =
      focusError?.name ?? planInputs.find((name) => serverErrors[name]);
    if (!field) return;
    if (field !== "brief.notes" && details.current) details.current.open = true;
    if (field === "brief.extra_card_ids" && extraDetails.current)
      extraDetails.current.open = true;
    formElement.current
      ?.querySelector<HTMLElement>(`[data-scene-field="${field}"]`)
      ?.focus();
  }, [focusError, serverErrors]);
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

  function reviewFields(saved: PlanFields) {
    const fields: ReviewField[] = [];
    function compare<Key extends keyof PlanFields>(
      key: Key,
      label: string,
      format: (value: PlanFields[Key]) => string,
    ) {
      if (form.differsFromSaved(key, saved[key]))
        fields.push({
          label,
          mine: format(form.values[key]),
          saved: format(saved[key]),
        });
    }
    compare("notes", t("scenes:notes"), (value) => value);
    compare("reveals", t("scenes:reveals"), (value) => value);
    compare("target_length", t("scenes:targetLength"), (value) =>
      value === null ? t("scenes:projectDefault") : String(value),
    );
    compare("cast", labels.cast, (members) =>
      members
        .map(({ character_id, note }) =>
          note
            ? cardNames([character_id]) + "\n" + note
            : cardNames([character_id]),
        )
        .join("\n"),
    );
    compare("place_id", labels.place, (id) => cardNames(id ? [id] : []));
    compare("pov_id", labels.pov, (id) => cardNames(id ? [id] : []));
    compare("extra_card_ids", labels.extra, (cards) => cardNames(cards));
    compare("outline_node_ids", labels.nodes, (ids) =>
      ids
        .map(
          (id) =>
            nodes.find((node) => node.id === id)?.title ??
            t("scenes:nodeUnavailable"),
        )
        .join("\n"),
    );
    return fields;
  }

  async function save() {
    if (needsReview) return;
    setChecked(true);
    if (invalidField) {
      setFocusError({ name: invalidField });
      return;
    }
    setFocusError(undefined);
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
          <h1
            id="scene-title"
            data-scene-plan-title={scene.id}
            lang={project.writing_language}
            tabIndex={-1}
          >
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
          ref={formElement}
          noValidate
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
                data-scene-field="brief.notes"
                variant="ruled"
                rows={5}
                limit={30000}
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
          <SceneRuns
            scene={scene}
            planDirty={Boolean(form.draft || needsReview)}
            onCompare={onCompare}
          />
          <details
            className={styles.details}
            ref={details}
            onToggle={(event) => setExpanded(event.currentTarget.open)}
          >
            <summary>{t("scenes:more")}</summary>
            <Field
              variant="scene"
              label={labels.nodes}
              error={errors.outline_node_ids}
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
                  <QuietAction
                    {...props}
                    data-scene-field="outline_node_ids"
                    onClick={() => setPicker("nodes")}
                  >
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
                  <QuietAction
                    {...props}
                    data-scene-field="cast"
                    onClick={() => setPicker("cast")}
                  >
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
                  <QuietAction
                    {...props}
                    data-scene-field="place_id"
                    onClick={() => setPicker("place")}
                  >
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
                  <QuietAction
                    {...props}
                    data-scene-field="brief.pov_id"
                    onClick={() => setPicker("pov")}
                  >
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
                hint={t("scenes:targetLimit")}
                error={errors["brief.target_length"]}
                control={(props) => (
                  <input
                    {...props}
                    data-scene-field="brief.target_length"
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
                    data-scene-field="brief.reveals"
                    lang={project.writing_language}
                    maxLength={500}
                    rows={2}
                    onKeyDown={(event) => {
                      if (
                        event.key === "Enter" &&
                        !event.nativeEvent.isComposing &&
                        event.keyCode !== 229
                      )
                        event.preventDefault();
                    }}
                    value={reveals}
                    onChange={(event) =>
                      form.change("reveals", event.currentTarget.value)
                    }
                  />
                )}
              />
            )}
            <details className={styles.details} ref={extraDetails}>
              <summary>{labels.extra}</summary>
              <QuietAction
                data-scene-field="brief.extra_card_ids"
                onClick={() => setPicker("extra")}
              >
                {cardNames(
                  extra_card_ids,
                  Boolean(scene.missing_cards.extra_card_ids.length),
                )}
              </QuietAction>
              {errors["brief.extra_card_ids"] && (
                <Notice tone="warning">{errors["brief.extra_card_ids"]}</Notice>
              )}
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
      {review && savedPlan && (
        <ReviewFieldsDialog
          title={t("scenes:latestPlan")}
          language={project.writing_language}
          fields={reviewFields(savedPlan)}
          loading={reviewCards.some(({ isPending }) => isPending)}
          failedLookup={reviewCards.some(({ error }) => Boolean(error))}
          retryLookup={() =>
            reviewCards
              .filter(({ isError }) => isError)
              .forEach(({ refetch }) => void refetch())
          }
          close={() => setReview(undefined)}
          keepEdits={() => form.review(savedPlan, review.revision)}
          useSaved={form.discard}
        />
      )}
      {discard && (
        <ConfirmDialog
          open
          destructive
          title={t("scenes:discardTitle")}
          confirmLabel={t("scenes:discard")}
          restoreFocus={discardFocus.restoreFocus}
          onOpenChange={(open) => {
            if (!open) setDiscard(false);
          }}
          onConfirm={() => {
            const field = Object.keys(form.draft?.fields ?? {}).at(-1);
            if (!form.discard()) {
              setDiscardFailed(true);
              return false;
            }
            discardFocus.afterDialog(
              () =>
                formElement.current?.querySelector<HTMLElement>(
                  `[data-scene-field="brief.${field}"]`,
                ) ?? document.getElementById("scene-title"),
            );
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
