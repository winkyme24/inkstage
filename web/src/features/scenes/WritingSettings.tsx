import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { fieldErrors } from "../../api/errors";
import { PrimaryAction, QuietAction, QuietLink } from "../../shared/Actions";
import { ConfirmDialog } from "../../shared/Dialog";
import { Field, FormSection, GrowingTextarea } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { ProjectPage } from "../../shared/ScreenLayout";
import { getDraftStore } from "../../shared/draft-store";
import type { DraftStore } from "../../shared/draft-store";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { sceneKeys } from "./keys";
import { scenePath, scopeFor } from "./scene-data";
import { useRevisionForm } from "./useRevisionForm";
import { ReviewFieldsDialog } from "./ReviewFieldsDialog";
import type { ReviewField } from "./ReviewFieldsDialog";
import { WritingAvailability } from "./WritingAvailability";
import {
  loadWriting,
  writeSettings,
  writingFields,
  writingResource,
} from "./writing-data";
import type { Writing } from "./writing-data";
import styles from "./Scenes.module.css";

export function WritingSettings() {
  const { t } = useTranslation();
  const api = useApi();
  const { id } = useProject();
  const [store, setStore] = useState<DraftStore>();
  useEffect(() => {
    void getDraftStore().then(setStore);
  }, []);
  const writing = useQuery({
    queryKey: sceneKeys.writing(id),
    queryFn: ({ signal }) => loadWriting(api, id, signal),
  });
  return (
    <ProjectPage layout="centered">
      <QuietLink to={scenePath(id)}>{t("scenes:back")}</QuietLink>
      {writing.data && store ? (
        <SettingsForm record={writing.data} store={store} />
      ) : writing.error && !writing.data ? (
        <ErrorState
          message={writing.error.message}
          retry={() => void writing.refetch()}
        />
      ) : (
        <LoadingState />
      )}
    </ProjectPage>
  );
}

function SettingsForm({
  record,
  store,
}: {
  record: Writing;
  store: DraftStore;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const project = useProject();
  const { id: account } = useSignedInUser();
  const scope = useMemo(
    () => scopeFor(account, project.id, writingResource, project.id),
    [account, project.id],
  );
  const form = useRevisionForm({
    store,
    scope,
    initial: writingFields(record),
    revision: record.revision,
    title: t("scenes:writingSettings"),
  });
  const {
    style_samples,
    style_notes,
    scene_length,
    scene_budget_usd,
    context_size,
    revealed_before,
  } = form.values;
  const [saved, setSaved] = useState(false);
  const [discard, setDiscard] = useState(false);
  const [discardFailed, setDiscardFailed] = useState(false);
  const [latest, setLatest] = useState<Writing>();
  const errors = form.error
    ? fieldErrors(form.error, i18n, [
        "style_samples",
        "style_notes",
        "scene_length",
        "scene_budget_usd",
        "context_size",
        "revealed_before",
      ])
    : {};
  const sampleLength = style_samples.reduce(
    (sum, sample) => sum + Array.from(sample.text).length,
    0,
  );
  const needsReview =
    form.draft?.retryRequired ||
    form.error?.code === "revision_conflict" ||
    Boolean(form.draft && form.draft.revision !== record.revision);

  function changeSample(index: number, field: "label" | "text", value: string) {
    form.change(
      "style_samples",
      style_samples.map((sample, i) =>
        i === index ? { ...sample, [field]: value } : sample,
      ),
    );
  }

  async function save() {
    if (needsReview || sampleLength > 4000) return;
    await form.save(async (draft) => {
      const confirmed = await writeSettings(api, draft, record);
      cache.setQueryData(sceneKeys.writing(project.id), confirmed);
      void cache.invalidateQueries({ queryKey: sceneKeys.writing(project.id) });
      setSaved(true);
      return confirmed.revision;
    });
  }

  async function checkLatest() {
    try {
      setLatest(
        await cache.fetchQuery({
          queryKey: sceneKeys.writing(project.id),
          queryFn: ({ signal }) => loadWriting(api, project.id, signal),
          staleTime: 0,
        }),
      );
    } catch (error) {
      form.report(error);
    }
  }

  function reviewSettings(latest: Writing): ReviewField[] {
    const saved = writingFields(latest);
    const mine = form.values;
    const rows: ReviewField[] = [];
    const samples = (values: typeof style_samples) =>
      values
        .map(({ label, text }) => [label, text].filter(Boolean).join("\n"))
        .join("\n\n");
    if (form.differsFromSaved("style_samples", saved.style_samples))
      rows.push({
        label: t("scenes:styleSamples"),
        mine: samples(mine.style_samples),
        saved: samples(saved.style_samples),
      });
    if (form.differsFromSaved("style_notes", saved.style_notes))
      rows.push({
        label: t("scenes:styleNotes"),
        mine: mine.style_notes,
        saved: saved.style_notes,
      });
    if (form.differsFromSaved("scene_length", saved.scene_length))
      rows.push({
        label: t("scenes:targetLength"),
        mine: String(mine.scene_length),
        saved: String(saved.scene_length),
      });
    if (form.differsFromSaved("context_size", saved.context_size))
      rows.push({
        label: t("scenes:context"),
        mine: t(`common:codes.Size.${mine.context_size}`),
        saved: t(`common:codes.Size.${saved.context_size}`),
      });
    if (form.differsFromSaved("scene_budget_usd", saved.scene_budget_usd))
      rows.push({
        label: t("scenes:sceneBudget"),
        mine: mine.scene_budget_usd,
        saved: saved.scene_budget_usd,
      });
    if (form.differsFromSaved("revealed_before", saved.revealed_before))
      rows.push({
        label: t("scenes:revealedBefore"),
        mine: mine.revealed_before,
        saved: saved.revealed_before,
      });
    return rows;
  }

  return (
    <>
      <form
        {...form.composition}
        onSubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        <div className={styles.titleLine}>
          <h1>{t("scenes:writingSettings")}</h1>
          <div className={styles.actions}>
            <span role="status">
              {form.busy
                ? t("patterns:saving")
                : form.draft
                  ? t("scenes:unsaved")
                  : saved
                    ? t("patterns:saved")
                    : ""}
            </span>
            {form.draft && (
              <QuietAction
                onClick={() => setDiscard(true)}
                disabled={form.busy}
              >
                {t("scenes:discard")}
              </QuietAction>
            )}
            <PrimaryAction
              type="submit"
              disabled={
                !form.draft || form.busy || needsReview || sampleLength > 4000
              }
            >
              {t("scenes:saveSettings")}
            </PrimaryAction>
          </div>
        </div>
        <WritingAvailability />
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
            {t("scenes:reviewSettings")}
          </Notice>
        )}
        <div className={styles.settingsColumns}>
          <FormSection title={t("scenes:styleSamples")}>
            <p>{t("scenes:styleSamplesHelp")}</p>
            {style_samples.map((sample, index) => (
              <fieldset key={index} className={styles.sample}>
                <legend>
                  {t("scenes:sampleNumber", { number: index + 1 })}
                </legend>
                <Field
                  variant="scene"
                  label={t("scenes:sampleName")}
                  control={(props) => (
                    <input
                      {...props}
                      value={sample.label}
                      lang={project.writing_language}
                      onChange={(event) =>
                        changeSample(index, "label", event.currentTarget.value)
                      }
                    />
                  )}
                />
                <Field
                  variant="scene"
                  label={t("scenes:sampleText")}
                  control={(props) => (
                    <GrowingTextarea
                      {...props}
                      value={sample.text}
                      lang={project.writing_language}
                      onChange={(value) => changeSample(index, "text", value)}
                    />
                  )}
                />
                <QuietAction
                  onClick={() =>
                    form.change(
                      "style_samples",
                      style_samples.filter((_, i) => i !== index),
                    )
                  }
                >
                  {t("scenes:removeSample", { number: index + 1 })}
                </QuietAction>
              </fieldset>
            ))}
            <p className={styles.sampleCount}>
              {t("patterns:characterCount", {
                length: sampleLength,
                limit: 4000,
              })}
            </p>
            {sampleLength > 4000 ? (
              <Notice tone="warning">{t("scenes:sampleLimit")}</Notice>
            ) : null}
            {errors.style_samples && (
              <Notice tone="warning">{errors.style_samples}</Notice>
            )}
            {style_samples.length < 3 && (
              <QuietAction
                onClick={() =>
                  form.change("style_samples", [
                    ...style_samples,
                    { label: "", text: "" },
                  ])
                }
              >
                {t("scenes:addSample")}
              </QuietAction>
            )}
            <Field
              variant="scene"
              label={t("scenes:styleNotes")}
              error={errors.style_notes}
              control={(props) => (
                <GrowingTextarea
                  {...props}
                  lang={project.writing_language}
                  limit={2000}
                  value={style_notes}
                  onChange={(value) => form.change("style_notes", value)}
                />
              )}
            />
          </FormSection>
          <div className={styles.writingDefaults}>
            <FormSection title={t("scenes:writingDefaults")}>
              <Field
                variant="scene"
                label={t("scenes:targetLength")}
                error={errors.scene_length}
                control={(props) => (
                  <input
                    {...props}
                    type="number"
                    min={1}
                    max={8000}
                    required
                    value={scene_length || ""}
                    onChange={(event) =>
                      form.change(
                        "scene_length",
                        event.currentTarget.value
                          ? event.currentTarget.valueAsNumber
                          : 0,
                      )
                    }
                  />
                )}
              />
              <Field
                variant="scene"
                label={t("scenes:context")}
                error={errors.context_size}
                control={(props) => (
                  <select
                    {...props}
                    value={context_size}
                    onChange={(event) =>
                      form.change(
                        "context_size",
                        event.currentTarget.value === "wide"
                          ? "wide"
                          : "standard",
                      )
                    }
                  >
                    <option value="standard">
                      {t("common:codes.Size.standard")}
                    </option>
                    <option value="wide">{t("common:codes.Size.wide")}</option>
                  </select>
                )}
              />
              <Field
                variant="scene"
                label={t("scenes:sceneBudget")}
                hint={t("scenes:sceneBudgetHelp")}
                error={errors.scene_budget_usd}
                control={(props) => (
                  <input
                    {...props}
                    inputMode="decimal"
                    value={scene_budget_usd}
                    required
                    onChange={(event) =>
                      form.change("scene_budget_usd", event.currentTarget.value)
                    }
                  />
                )}
              />
            </FormSection>
            <h2 className={styles.revealedHeading}>
              {t("scenes:revealedBefore")}
            </h2>
            <Field
              variant="compact"
              label={t("scenes:revealedBefore")}
              hint={t("scenes:revealedBeforeHelp")}
              error={errors.revealed_before}
              control={(props) => (
                <GrowingTextarea
                  {...props}
                  lang={project.writing_language}
                  limit={1000}
                  value={revealed_before}
                  onChange={(value) => form.change("revealed_before", value)}
                />
              )}
            />
          </div>
        </div>
      </form>
      {latest && (
        <ReviewFieldsDialog
          title={t("scenes:latestSettings")}
          language={project.writing_language}
          fields={reviewSettings(latest)}
          close={() => setLatest(undefined)}
          keepEdits={() => form.review(writingFields(latest), latest.revision)}
          useSaved={form.discard}
        />
      )}
      {discard && (
        <ConfirmDialog
          open
          destructive
          title={t("scenes:discardTitle")}
          onOpenChange={(open) => {
            if (!open) setDiscard(false);
          }}
          confirmLabel={t("scenes:discard")}
          onConfirm={() => {
            if (!form.discard()) setDiscardFailed(true);
            setDiscard(false);
          }}
        />
      )}
    </>
  );
}
