import { useLayoutEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { ConfirmDialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { ProjectPage } from "../../shared/ScreenLayout";
import { Chapters } from "./Chapters";
import {
  ImportHistory,
  PlanTable,
  ReceiptTable,
  RemovalNotice,
} from "./ImportSummary";
import { ImportReport } from "./ImportReport";
import { ReceiptTrash } from "./ReceiptTrash";
import { encodings, hasDifference } from "./api";
import type { Encoding, Preview, Selection } from "./api";
import { useManuscriptImport } from "./useManuscriptImport";
import styles from "./ManuscriptImport.module.css";

type SceneRow = { id: string; title: string; narrative_pos: number | null };
type Props = {
  project: string;
  writingLanguage: string;
  scenes: readonly SceneRow[];
  scenesLoading: boolean;
  refreshScenes(): Promise<void>;
  onClose(): void;
  openScene(id: string): void;
};

const sizeLimit = 20 * 1024 * 1024;

export function ManuscriptImport({
  project,
  writingLanguage,
  scenes,
  scenesLoading,
  refreshScenes,
  onClose,
  openScene,
}: Props) {
  const { t, i18n } = useTranslation();
  const flow = useManuscriptImport(project, refreshScenes);
  const {
    selection,
    fileChanged,
    choose,
    preview,
    previewSelection,
    current,
    receipt,
    removal: latestRemoval,
    history,
    differentPending,
    pendingAlreadySaved,
    pendingMatches,
    busy,
    uncertain,
    writeError,
  } = flow;
  const [earlierFiles, setEarlierFiles] = useState<Selection[]>([]);
  const [step, setStep] = useState(0);
  const [chapterPage, setChapterPage] = useState(0);
  const [fileError, setFileError] = useState<string>();
  const [accepted, setAccepted] = useState<Preview>();
  const [closing, setClosing] = useState(false);
  const [removing, setRemoving] = useState<string>();
  const removedDuringDialog = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const number = new Intl.NumberFormat(i18n.language).format;
  const placed = scenes.filter(({ narrative_pos }) => narrative_pos !== null);
  const titles = new Map(scenes.map((scene) => [scene.id, scene.title]));
  const after = placed.find(({ id }) => id === selection?.after);
  const mismatch = Boolean(current && hasDifference(current.report));
  const importStep = receipt ? 5 : fileChanged ? 0 : step;
  const removal =
    latestRemoval?.importId === receipt?.import_id ? latestRemoval : undefined;
  const remainingReceiptIds = new Set(receipt?.remaining_scene_ids);
  const liveReceiptIds =
    receipt?.scene_ids.filter(
      (id) => remainingReceiptIds.has(id) && titles.has(id),
    ) ?? [];
  const missingReceipts =
    (receipt?.scene_ids.length ?? 0) - liveReceiptIds.length;
  const closedDraft = Boolean(selection && !receipt);
  const steps = [
    t("manuscript-import:stepFile"),
    t("manuscript-import:stepSample"),
    t("manuscript-import:stepChapters"),
    t("manuscript-import:stepReport"),
    t("manuscript-import:stepPosition"),
    t("manuscript-import:stepDone"),
  ];
  const headings = [
    t("manuscript-import:chooseFile"),
    t("manuscript-import:sampleTitle"),
    t("manuscript-import:chaptersTitle"),
    t("manuscript-import:reportTitle"),
    t("manuscript-import:positionTitle"),
    removal
      ? t("manuscript-import:removalResult")
      : missingReceipts
        ? t("manuscript-import:remainingResult", {
            count: liveReceiptIds.length,
          })
        : receipt && !receipt.scene_ids.length
          ? t("manuscript-import:frontImported")
          : t("manuscript-import:created", { count: liveReceiptIds.length }),
  ];
  useLayoutEffect(() => {
    heading.current?.focus();
    heading.current?.scrollIntoView?.({ block: "nearest" });
  }, [importStep]);
  useLayoutEffect(() => {
    if (fileChanged) setStep(0);
  }, [fileChanged]);

  function requestClose() {
    if (busy) return;
    if (closedDraft) setClosing(true);
    else onClose();
  }

  function selectFile(file: File) {
    setFileError(undefined);
    if (!/\.(docx|txt|md)$/iu.test(file.name)) {
      setFileError(
        /\.(doc|wps)$/iu.test(file.name)
          ? t("manuscript-import:legacyFile")
          : t("manuscript-import:formats"),
      );
      return;
    }
    if (file.size > sizeLimit) {
      setFileError(
        t("manuscript-import:tooLarge", {
          size: new Intl.NumberFormat(i18n.language, {
            maximumFractionDigits: 2,
          }).format(file.size / 1024 / 1024),
        }),
      );
      return;
    }
    if (selection) setEarlierFiles((files) => [selection, ...files]);
    setChapterPage(0);
    choose(
      {
        file,
        rules: {
          marker: null,
          one_chapter: false,
          sections_as_chapters: false,
        },
        entriesBySplit: {},
        after: "",
      },
      true,
    );
    setAccepted(undefined);
  }

  function retryPreview() {
    setAccepted(undefined);
    flow.retryPreview();
  }

  const changeStructure = Boolean(
    selection &&
    previewSelection &&
    (selection.file !== previewSelection.file ||
      selection.encoding !== previewSelection.encoding ||
      selection.headingsByEncoding !== previewSelection.headingsByEncoding ||
      selection.rules !== previewSelection.rules),
  );
  const earlierRemoval = history.data?.find(
    ({ import_id }) => import_id === removing,
  );
  const earlierSame = Boolean(
    current &&
    history.data?.some(
      ({ import_id, removed }) => import_id === current.import_id && !removed,
    ),
  );
  const canRecover = earlierSame || pendingMatches;
  const emptyPlan =
    current && current.scenes.length === 0 && current.front_matter.length === 0;
  const historicalImports =
    (importStep === 0 || importStep === 4) &&
    (history.isPending ? (
      <LoadingState />
    ) : history.isError ? (
      <ErrorState
        heading="h2"
        message={history.error.message}
        retry={() => void history.refetch()}
      />
    ) : (
      <ImportHistory
        imports={history.data}
        remove={setRemoving}
        disabled={busy || Boolean(uncertain)}
      />
    ));
  const progressText = [
    t("manuscript-import:seeSample"),
    t("manuscript-import:seeChapters"),
    t("manuscript-import:seeReport"),
    t("manuscript-import:choosePosition"),
    canRecover
      ? earlierSame
        ? t("manuscript-import:recoverReceipt")
        : t("manuscript-import:recoverOrConfirm")
      : t("manuscript-import:confirm"),
  ];
  function confirmImport() {
    void flow.confirm(() => {
      setAccepted(undefined);
      setStep(3);
    });
  }

  return (
    <ProjectPage layout="scenes">
      <article className={styles.wizard} lang={i18n.resolvedLanguage}>
        <header className={styles.header}>
          <p className={styles.featureTitle}>{t("manuscript-import:title")}</p>
          <nav aria-label={t("manuscript-import:steps")}>
            <ol className={styles.steps}>
              {steps.map((label, index) => (
                <li
                  key={label}
                  aria-current={index === importStep ? "step" : undefined}
                >
                  <span aria-hidden="true">
                    {index < importStep ? "✓" : index + 1}
                  </span>{" "}
                  {label}
                </li>
              ))}
            </ol>
          </nav>
          <QuietAction disabled={busy} onClick={requestClose}>
            {t("manuscript-import:backToScenes")}
          </QuietAction>
        </header>
        <section className={importStep === 0 ? styles.pick : styles.stepBody}>
          {importStep !== 3 && (
            <div className={styles.titleRow}>
              <h1 ref={heading} tabIndex={-1}>
                {headings[importStep]}
              </h1>
              {receipt && !removal && !uncertain && (
                <QuietAction
                  destructive
                  onClick={() => setRemoving(receipt.import_id)}
                >
                  {t("manuscript-import:removeImport")}
                </QuietAction>
              )}
            </div>
          )}
          {historicalImports}
          {fileChanged && (
            <Notice tone="warning">{t("manuscript-import:fileChanged")}</Notice>
          )}
          {!receipt && latestRemoval && (
            <>
              <RemovalNotice removal={latestRemoval} titles={titles} />
              {latestRemoval.removed_scene_ids.length > 0 && (
                <ReceiptTrash
                  project={project}
                  ids={latestRemoval.removed_scene_ids}
                  onRestore={flow.refresh}
                />
              )}
            </>
          )}
          {!receipt && uncertain === "remove" && (
            <Notice
              tone="warning"
              action={
                <QuietAction onClick={flow.refresh}>
                  {t("manuscript-import:refreshScenes")}
                </QuietAction>
              }
            >
              {t("manuscript-import:removeUnknown")}
            </Notice>
          )}
          {importStep === 0 && (
            <>
              <div className={styles.intro}>
                <p>{t("manuscript-import:chooseHelp")}</p>
                <p>{t("manuscript-import:confirmOnly")}</p>
              </div>
              <Field
                label={t("manuscript-import:formats")}
                className={styles.fileField}
                hint={t("manuscript-import:limits")}
                error={fileError}
                control={(props) => (
                  <input
                    {...props}
                    type="file"
                    accept=".docx,.txt,.md"
                    onChange={(event) => {
                      const file = event.target.files?.[0];
                      if (file) selectFile(file);
                      event.target.value = "";
                    }}
                  />
                )}
              />
              {selection && (
                <p>
                  {t("manuscript-import:selectedFile", {
                    name: selection.file.name,
                  })}
                </p>
              )}
              {earlierFiles.map((previous, index) => (
                <QuietAction
                  key={index}
                  onClick={() => {
                    setChapterPage(0);
                    choose(previous, true);
                    setEarlierFiles((files) => [
                      ...(selection ? [selection] : []),
                      ...files.filter((file) => file !== previous),
                    ]);
                    setFileError(undefined);
                  }}
                >
                  {t("manuscript-import:restoreFile", {
                    name: previous.file.name,
                  })}
                </QuietAction>
              ))}
              <Notice>{t("manuscript-import:temporaryUpload")}</Notice>
            </>
          )}
          {!flow.optionsStored && (
            <Notice tone="warning">
              {t("manuscript-import:tabStorageFailed")}
            </Notice>
          )}
          {importStep > 0 && importStep < 5 && flow.checkError && (
            <ErrorState
              heading="h2"
              message={flow.checkError.message}
              retry={retryPreview}
            >
              <QuietAction onClick={() => setStep(0)}>
                {t("manuscript-import:changeFile")}
              </QuietAction>
            </ErrorState>
          )}
          {importStep > 0 && importStep < 5 && !preview && flow.checking && (
            <LoadingState />
          )}
          {importStep > 0 &&
            importStep < 5 &&
            importStep !== 2 &&
            preview &&
            !current &&
            !(importStep < 3 && flow.reportPending) && (
              <Notice>{t("manuscript-import:stalePreview")}</Notice>
            )}
          {importStep === 1 &&
            selection &&
            (preview ||
              flow.checkError?.code === "import.encoding_invalid") && (
              <div className={styles.sampleGrid}>
                <section
                  aria-label={t("manuscript-import:sampleTitle")}
                  lang={writingLanguage}
                >
                  {preview && (
                    <>
                      <h2>{t("manuscript-import:sampleStart")}</h2>
                      <pre className={styles.sample}>{preview.sample[0]}</pre>
                      <h2>{t("manuscript-import:sampleMiddle")}</h2>
                      <pre className={styles.sample}>{preview.sample[1]}</pre>
                    </>
                  )}
                </section>
                <div className={styles.encoding}>
                  {preview?.kind === "word" ? (
                    <p>{t("manuscript-import:wordEncoding")}</p>
                  ) : (
                    <Field
                      label={t("manuscript-import:encoding")}
                      hint={t("manuscript-import:encodingHelp")}
                      control={(props) => (
                        <select
                          {...props}
                          value={selection.encoding ?? ""}
                          onChange={(event) => {
                            setChapterPage(0);
                            choose({
                              ...selection,
                              encoding: (event.target.value || undefined) as
                                Encoding | undefined,
                            });
                          }}
                        >
                          <option value="">
                            {preview?.encoding && !previewSelection?.encoding
                              ? t("manuscript-import:detected", {
                                  encoding: t(
                                    `common:codes.ManuscriptEncoding.${preview.encoding}`,
                                  ),
                                })
                              : t("manuscript-import:autoEncoding")}
                          </option>
                          {encodings.map((encoding) => (
                            <option key={encoding} value={encoding}>
                              {t(`common:codes.ManuscriptEncoding.${encoding}`)}
                            </option>
                          ))}
                        </select>
                      )}
                    />
                  )}
                </div>
              </div>
            )}
          {importStep === 2 && preview && selection && previewSelection && (
            <Chapters
              preview={preview}
              selection={selection}
              change={choose}
              headingDraft={flow.headingDraft}
              stageHeadings={flow.stageHeadings}
              applyHeadings={flow.applyHeadings}
              rowSelection={
                changeStructure
                  ? (flow.previousChapterSelection ?? previewSelection)
                  : selection
              }
              recalculating={!flow.chapterReady && !flow.checkError}
              unmatchedChoices={flow.unmatchedChoices}
              refreshingSplit={changeStructure}
              page={chapterPage}
              setPage={setChapterPage}
            />
          )}
          {importStep === 3 && writeError && (
            <Notice tone="warning">{writeError.message}</Notice>
          )}
          {importStep === 3 && preview && (
            <ImportReport
              report={preview.report}
              headingRef={heading}
              stale={!current}
            />
          )}
          {importStep === 4 && selection && (
            <>
              <Field
                label={t("manuscript-import:insertAt")}
                control={(props) => (
                  <select
                    {...props}
                    value={selection.after}
                    disabled={busy || uncertain === "remove"}
                    onChange={(event) =>
                      choose({ ...selection, after: event.target.value })
                    }
                  >
                    <option value="">
                      {t("manuscript-import:endOfOrder")}
                    </option>
                    {selection.after && !after && (
                      <option value={selection.after} disabled>
                        {t("manuscript-import:anchorMissing")}
                      </option>
                    )}
                    {placed.map((scene, index) => (
                      <option key={scene.id} value={scene.id}>
                        {t("manuscript-import:afterScene", {
                          title: scene.title,
                          number: number(index + 1),
                        })}
                      </option>
                    ))}
                  </select>
                )}
              />
              <p>{t("manuscript-import:positionHelp")}</p>
              {preview && (
                <PlanTable
                  preview={preview}
                  language={writingLanguage}
                  recovering={canRecover}
                />
              )}
              {emptyPlan && (
                <Notice tone="warning">
                  {t("manuscript-import:emptyPlan")}
                </Notice>
              )}
              {differentPending && (
                <Notice tone="warning">
                  {pendingAlreadySaved
                    ? t("manuscript-import:pendingAlreadySaved")
                    : t("manuscript-import:pendingChanged")}
                </Notice>
              )}
              {canRecover && !uncertain && (
                <Notice>{t("manuscript-import:recoverHelp")}</Notice>
              )}
              {mismatch && current && !canRecover && (
                <Notice tone="warning">
                  <label>
                    <input
                      type="checkbox"
                      checked={accepted === current}
                      disabled={busy || Boolean(uncertain)}
                      onChange={(event) =>
                        setAccepted(event.target.checked ? current : undefined)
                      }
                    />{" "}
                    {t("manuscript-import:acceptDifference", {
                      number: number(current.report.figures.difference),
                    })}
                  </label>
                </Notice>
              )}
              {writeError && uncertain !== "confirm" && (
                <Notice tone="warning">{writeError.message}</Notice>
              )}
              {uncertain === "confirm" && (
                <Notice
                  tone="warning"
                  density="compact"
                  action={
                    <PrimaryAction
                      disabled={busy || !pendingMatches}
                      onClick={confirmImport}
                    >
                      {busy
                        ? t("manuscript-import:confirming")
                        : t("manuscript-import:recoverOrConfirm")}
                    </PrimaryAction>
                  }
                >
                  {t("manuscript-import:confirmUnknown")}
                </Notice>
              )}
            </>
          )}
          {receipt && (
            <>
              {missingReceipts > 0 && !removal && (
                <>
                  <Notice tone="warning">
                    {t("manuscript-import:missingReceipts", {
                      count: missingReceipts,
                    })}
                  </Notice>
                  <ReceiptTrash
                    project={project}
                    ids={receipt.scene_ids}
                    onRestore={flow.refreshReceipt}
                  />
                </>
              )}
              {!removal &&
                missingReceipts === 0 &&
                receipt.scene_ids.length > 0 && (
                  <Notice tone="success">
                    {after
                      ? t("manuscript-import:insertedAfter", {
                          title: after.title,
                        })
                      : selection?.after
                        ? ""
                        : t("manuscript-import:insertedAtEnd")}{" "}
                    {t("manuscript-import:createdChosen")}
                  </Notice>
                )}
              <ImportReport report={receipt.report} compact />
              {uncertain === "remove" && (
                <Notice
                  tone="warning"
                  action={
                    <QuietAction onClick={flow.refresh}>
                      {t("manuscript-import:refreshScenes")}
                    </QuietAction>
                  }
                >
                  {t("manuscript-import:removeUnknown")}
                </Notice>
              )}
              {removal ? (
                <>
                  <RemovalNotice removal={removal} titles={titles} />
                  {removal.removed_scene_ids.length > 0 && (
                    <ReceiptTrash
                      project={project}
                      ids={removal.removed_scene_ids}
                      onRestore={flow.refresh}
                    />
                  )}
                </>
              ) : (
                <>
                  {scenesLoading && <LoadingState />}
                  <ReceiptTable
                    ids={liveReceiptIds}
                    titles={titles}
                    openScene={openScene}
                    language={writingLanguage}
                  />
                </>
              )}
            </>
          )}
          <footer className={styles.footer}>
            {importStep < 5 && (
              <QuietAction
                disabled={busy || uncertain === "remove"}
                onClick={() => {
                  if (step === 0) requestClose();
                  else {
                    flow.reviewPending();
                    setStep(step - 1);
                  }
                }}
              >
                {step === 0
                  ? t("patterns:cancel")
                  : t("manuscript-import:back")}
              </QuietAction>
            )}
            {importStep === 5 ? (
              <PrimaryAction onClick={onClose}>
                {t("manuscript-import:backToScenes")}
              </PrimaryAction>
            ) : uncertain !== "confirm" ? (
              <PrimaryAction
                disabled={
                  busy ||
                  Boolean(uncertain) ||
                  (step === 0
                    ? !selection
                    : (!current && !(step < 3 && flow.chapterReady)) ||
                      (step === 2 && Boolean(flow.headingDraft)) ||
                      (step === 4 &&
                        (pendingAlreadySaved ||
                          (!history.isSuccess && !pendingMatches) ||
                          (!canRecover &&
                            (emptyPlan ||
                              (mismatch && accepted !== current) ||
                              Boolean(selection?.after && !after))))))
                }
                onClick={() => {
                  if (step === 0) {
                    setFileError(undefined);
                    retryPreview();
                  }
                  if (step === 2 && flow.reportPending) retryPreview();
                  if (step === 4) confirmImport();
                  else setStep(step + 1);
                }}
              >
                {busy ? t("manuscript-import:confirming") : progressText[step]}
              </PrimaryAction>
            ) : null}
          </footer>
        </section>
      </article>
      <ConfirmDialog
        open={closing}
        onOpenChange={setClosing}
        title={t("manuscript-import:leaveTitle")}
        description={
          !flow.optionsStored
            ? t("manuscript-import:leaveStorageFailed")
            : uncertain === "confirm"
              ? t("manuscript-import:leaveUnknown")
              : uncertain === "remove"
                ? t("manuscript-import:removeUnknown")
                : t("manuscript-import:leaveHelp")
        }
        confirmLabel={t("manuscript-import:leave")}
        onConfirm={onClose}
      />
      <ConfirmDialog
        open={Boolean(removing)}
        onOpenChange={(open) => {
          if (!open) setRemoving(undefined);
        }}
        title={t("manuscript-import:removeImport")}
        description={
          earlierRemoval
            ? t("manuscript-import:removeEarlierHelp", {
                date: new Intl.DateTimeFormat(i18n.language, {
                  dateStyle: "medium",
                  timeStyle: "short",
                }).format(new Date(earlierRemoval.created_at)),
                count: earlierRemoval.remaining_scene_count,
              }) +
              " " +
              t("manuscript-import:removeHelp")
            : t("manuscript-import:removeHelp")
        }
        confirmLabel={t("manuscript-import:remove")}
        destructive
        confirmDisabled={Boolean(uncertain)}
        restoreFocus={() => {
          if (!removedDuringDialog.current) return null;
          removedDuringDialog.current = false;
          return heading.current;
        }}
        onConfirm={async () => {
          if (!removing || !(await flow.remove(removing))) return false;
          removedDuringDialog.current = true;
          setRemoving(undefined);
        }}
      >
        {writeError && <Notice tone="warning">{writeError.message}</Notice>}
        {uncertain === "remove" && (
          <Notice tone="warning">{t("manuscript-import:removeUnknown")}</Notice>
        )}
      </ConfirmDialog>
    </ProjectPage>
  );
}
