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
      {writing.error ? (
        <ErrorState
          message={writing.error.message}
          retry={() => void writing.refetch()}
        />
      ) : writing.data && store ? (
        <SettingsForm record={writing.data} store={store} />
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
        <ConfirmDialog
          open
          title={t("scenes:latestSettings")}
          description={t("scenes:settingsConflict")}
          onOpenChange={(open) => {
            if (!open) setLatest(undefined);
          }}
          confirmLabel={t("scenes:keepEdits")}
          onConfirm={() => {
            if (!form.review(writingFields(latest), latest.revision)) {
              setDiscardFailed(true);
              return false;
            }
            setLatest(undefined);
          }}
        >
          {latest.style_notes && (
            <p lang={project.writing_language}>{latest.style_notes}</p>
          )}
          {latest.revealed_before && (
            <p lang={project.writing_language}>{latest.revealed_before}</p>
          )}
        </ConfirmDialog>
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
