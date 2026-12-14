import { describeLayoutMark } from "./layout-description";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";
import { ApiError } from "../../api/errors";
import { QuietAction } from "../../shared/Actions";
import { ConflictDialog } from "../../shared/ConflictDialog";
import { ConfirmDialog } from "../../shared/Dialog";
import { DraftRecovery } from "../../shared/DraftRecovery";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { ProjectPage } from "../../shared/ScreenLayout";
import { isSaveKey } from "../../shared/save-shortcut";
import { useActionFocus } from "../../shared/useActionFocus";
import { getDraftStore } from "../../shared/draft-store";
import type { DraftStore, DraftValue } from "../../shared/draft-store";
import { useDraftedRecord } from "../../shared/useDraftedRecord";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { BookContents } from "./BookContents";
import { BookReport } from "./BookReport";
import { BookSettings } from "./BookSettings";
import { GroupingNotice } from "./GroupingNotice";
import { bookKeys } from "./keys";
import {
  downloadBook,
  editLayout,
  knownValue,
  layoutResource,
  loadBookReport,
  loadBookScenes,
  loadLayout,
  markKey,
  previewContents,
  settingKey,
  trackLayout,
  writeLayout,
} from "./book-data";
import type {
  BookReport as Report,
  BookScene,
  Chapter,
  ExportRange,
  Layout,
  Mark,
  OutputFormat,
} from "./book-data";
import styles from "./Book.module.css";

type Selection =
  | { scene: BookScene; kind: "start" | "settings" }
  | { scene: BookScene; kind: "join"; preceding: Chapter };
const revision = (layout: Layout) => layout.revision;

export function Book() {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const [store, setStore] = useState<DraftStore>();
  useEffect(() => {
    void getDraftStore().then(setStore);
  }, []);
  const layout = useQuery({
    queryKey: bookKeys.layout(project.id),
    queryFn: ({ signal }) => loadLayout(api, project.id, signal),
  });
  const reading = useQuery({
    queryKey: bookKeys.scenes(project.id),
    queryFn: ({ signal }) => loadBookScenes(api, project.id, false, signal),
  });
  const formats = useQuery({
    queryKey: bookKeys.formats,
    queryFn: async ({ signal }) =>
      (await api.GET("/api/outputs", { signal })).data ?? [],
  });
  const novel = formats.data?.find(({ id }) => id === "novel");
  const defaultFormat = novel?.formats[0];
  const report = useQuery({
    queryKey: bookKeys.exportReport(project.id, {}, defaultFormat),
    enabled: !formats.isPending,
    queryFn: ({ signal }) =>
      loadBookReport(api, project.id, signal, { format: defaultFormat }),
  });
  const deleted = useQuery({
    queryKey: bookKeys.scenes(project.id, true),
    enabled: Boolean(report.data?.stranded_marks.length),
    queryFn: ({ signal }) => loadBookScenes(api, project.id, true, signal),
  });
  const problem = [layout, reading, report].find(
    (query) => query.isError && !query.data,
  );
  const data = layout.data;
  const scenes = reading.data;
  const checked = report.data;
  return (
    <ProjectPage layout="book">
      {problem ? (
        <ErrorState
          message={
            problem.error instanceof ApiError
              ? problem.error.message
              : t("errors:unexpected")
          }
          retry={() => void problem.refetch()}
        />
      ) : data && scenes && checked && store ? (
        <BookEditor
          key={project.id}
          record={data}
          scenes={scenes}
          deleted={deleted.data ?? []}
          report={checked}
          store={store}
          formats={novel?.formats ?? []}
          refreshReport={() => report.refetch({ throwOnError: true })}
          reportError={report.error}
          formatError={formats.error}
          refreshFormats={() => void formats.refetch()}
        />
      ) : (
        <LoadingState />
      )}
    </ProjectPage>
  );
}

function BookEditor({
  record,
  scenes,
  deleted,
  report,
  store,
  formats,
  refreshReport,
  reportError,
  formatError,
  refreshFormats,
}: {
  record: Layout;
  scenes: BookScene[];
  deleted: BookScene[];
  report: Report;
  store: DraftStore;
  formats: OutputFormat[];
  refreshReport: () => Promise<{ data?: Report }>;
  reportError: Error | null;
  formatError: Error | null;
  refreshFormats: () => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const account = useSignedInUser();
  const project = useProject();
  const cache = useQueryClient();
  const [params, setParams] = useSearchParams();
  const subject = params.get("scene");
  const [selected, select] = useState(subject ?? undefined);
  const subjectAvailable = scenes.some(({ id }) => id === subject);
  useEffect(() => {
    if (!subject || !subjectAvailable) return;
    select(subject);
    document
      .getElementById(`book-scene-${subject}`)
      ?.scrollIntoView?.({ block: "nearest" });
  }, [subject, subjectAvailable]);
  const [selection, choose] = useState<Selection>();
  const [markDraft, setMarkDraft] = useState<Mark>();
  const [format, setFormat] = useState<OutputFormat>();
  const [rangeOpen, setRangeOpen] = useState(false);
  const [range, setRange] = useState({ first: "", last: "" });
  const [rangeDraft, setRangeDraft] = useState(range);
  const [rangeNeedsReview, setRangeNeedsReview] = useState(false);
  const [split, setSplit] = useState(false);
  const [savingLayout, setSavingLayout] = useState(false);
  const actionFocus = useActionFocus();
  const [exportFailure, setExportFailure] = useState("");
  const [checking, setChecking] = useState(false);
  const [review, setReview] = useState<Report>();
  const reviewDestination = useRef<string>(undefined);
  const [returnedStart, setReturnedStart] = useState(false);
  const [headingOffer, setHeadingOffer] = useState<string>();
  const index = new Map(scenes.map((scene) => [scene.id, scene]));
  const deletedNames = new Map(deleted.map(({ id, title }) => [id, title]));
  const { id: projectId } = project;
  const editor = useDraftedRecord({
    store,
    scope: {
      accountId: account.id,
      projectId,
      resource: layoutResource,
      resourceId: "novel",
    },
    record,
    fields: trackLayout,
    revision,
    title: (fields) => knownValue(fields[settingKey("title")]) || project.name,
    merge: editLayout,
    automatic: false,
    missingIsDeleted: false,
    load: () => loadLayout(api, projectId),
    async write(draft, conflict) {
      const saved = await writeLayout(api, projectId, draft, conflict);
      cache.setQueryData(bookKeys.layout(projectId), saved);
      await cache.invalidateQueries({ queryKey: bookKeys.report(projectId) });
      return saved;
    },
  });
  const layout = editLayout(editor.base, editor.values);
  const settings = layout.settings;
  const marks = new Map(layout.marks.map((mark) => [mark.scene_id, mark]));
  const changes = editor.base.layout_changes ?? [];
  const chapters = report.contents ?? [];
  const editedMarks = new Set(
    Object.keys(editor.draft?.fields ?? {}).flatMap((key) =>
      key.startsWith("mark:") ? [key.slice(5)] : [],
    ),
  );
  const availableChanges = changes.filter(
    (change) => !change.original_mark || !editedMarks.has(change.scene_id),
  );
  const requestedHeading =
    headingOffer ?? (params.has("restoreHeading") ? subject : null);
  const offeredHeading = availableChanges.find(
    ({ scene_id, original_mark }) =>
      scene_id === requestedHeading && original_mark,
  )?.original_mark;
  const draftContents = previewContents(chapters, scenes, marks, editedMarks);
  const offeredScene = offeredHeading && index.get(offeredHeading.scene_id);
  const offeredTitle =
    offeredHeading &&
    [
      offeredHeading.volume_heading ?? offeredHeading.volume_title,
      offeredHeading.heading ?? offeredHeading.title,
    ]
      .filter(Boolean)
      .join(" · ");
  const followingScenes = offeredHeading
    ? previewContents(
        chapters,
        scenes,
        new Map(marks).set(offeredHeading.scene_id, offeredHeading),
        new Set(editedMarks).add(offeredHeading.scene_id),
      )
        .filter((chapter) =>
          offeredHeading.start === "volume"
            ? chapter.volume_id === offeredHeading.scene_id
            : chapter.scene_id === offeredHeading.scene_id,
        )
        .flatMap(({ scenes: ids }) =>
          ids.filter((id) => id !== offeredHeading.scene_id),
        )
    : [];
  const numberingChanged = (
    ["numerals", "starting_number", "chapter_word", "volume_word"] as const
  ).some((field) => editor.draft?.fields[settingKey(field)] !== undefined);
  const conflict = editor.conflict.current;
  const number = settings.starting_number;
  const valid =
    typeof number === "number" &&
    Number.isInteger(number) &&
    number >= 1 &&
    number <= 9999;
  const { first, last } = range;
  const chapterIndex = new Map(
    chapters.map(({ scene_id }, i) => [scene_id, i]),
  );
  function isValidRange({ first, last }: typeof range) {
    if (!first && !last) return true;
    const from = chapterIndex.get(first);
    const to = chapterIndex.get(last);
    return from !== undefined && to !== undefined && from <= to;
  }
  const rangeValid = isValidRange(range);
  const ranged = Boolean(first && last);
  const exportRange: ExportRange = ranged
    ? { first_scene: first, last_scene: last }
    : {};
  const rightFormat = formats[0];
  const scopedReport = useQuery({
    queryKey: bookKeys.exportReport(projectId, exportRange, rightFormat),
    enabled: rangeValid && ranged && Boolean(rightFormat),
    queryFn: ({ signal }) =>
      loadBookReport(api, projectId, signal, {
        ...exportRange,
        format: rightFormat,
      }),
  });
  const rangeChanged =
    !rangeValid ||
    (scopedReport.error instanceof ApiError &&
      scopedReport.error.code === "export.range_changed");
  const sideReport = !rangeChanged
    ? (scopedReport.data ?? (!ranged ? report : undefined))
    : undefined;
  function rangeLabel(checked?: Report) {
    if (!ranged) return t("book:export.whole");
    if (rangeChanged) return t("book:export.chooseAgain");
    const firstHeading =
      checked?.contents[0]?.heading ??
      chapters[chapterIndex.get(first)!]?.heading;
    const lastHeading =
      checked?.contents.at(-1)?.heading ??
      chapters[chapterIndex.get(last)!]?.heading;
    return first === last
      ? firstHeading
      : t("book:export.selectedRange", {
          first: firstHeading,
          last: lastHeading,
        });
  }
  const rangeName = rangeLabel(sideReport);
  const needsReview = sideReport
    ? new Set([
        ...sideReport.not_chosen,
        ...sideReport.unfinished,
        ...sideReport.draft_differs,
        ...sideReport.unplaced,
      ]).size
    : undefined;
  const characters = (count?: number) =>
    count === undefined
      ? t("book:export.checking")
      : t("book:report.characters", { count });
  const pendingDraft = Boolean(editor.draft);
  const formatName = (entry: OutputFormat) => {
    switch (entry) {
      case "txt":
        return t("book:export.txt");
      case "markdown":
        return t("book:export.markdown");
      case "docx":
        return t("book:export.docx");
      case "epub":
        return t("book:export.epub");
    }
  };
  const blankHeading = Boolean(
    markDraft &&
    selection?.kind !== "join" &&
    ((markDraft.heading != null && !markDraft.heading.trim()) ||
      (markDraft.start === "volume" &&
        markDraft.volume_heading != null &&
        !markDraft.volume_heading.trim())),
  );
  const markFor = (sceneId: string): Mark =>
    marks.get(sceneId) ?? { scene_id: sceneId, left_out: false };

  function reveal(id: string) {
    select(id);
    const row = document.getElementById(`book-scene-${id}`);
    row?.querySelector<HTMLButtonElement>("[data-book-row] button")?.focus();
    row?.scrollIntoView?.({ block: "nearest" });
  }

  function open(next: Selection) {
    const mark = markFor(next.scene.id);
    const start =
      next.kind === "join"
        ? "join"
        : mark.start === "volume"
          ? "volume"
          : "chapter";
    choose(next);
    setMarkDraft({ ...mark, start });
  }

  function saveMark() {
    if (!markDraft || !selection) return false;
    const value =
      selection.kind === "join"
        ? {
            scene_id: markDraft.scene_id,
            start: markDraft.start,
            left_out: false,
          }
        : markDraft;
    editor.stage({ [markKey(markDraft.scene_id)]: value });
    choose(undefined);
  }

  function reviewStart() {
    const scene = params.get("scene");
    const leader = params.get("giveStart");
    if (!scene || !leader) return false;
    const previous = markFor(leader);
    const source = markFor(scene);
    editor.stage({
      [markKey(scene)]: {
        ...source,
        start: previous.start === "volume" ? "volume" : "chapter",
        heading: previous.heading ?? null,
        title: previous.title ?? null,
        numbered: previous.numbered ?? null,
        volume_heading: previous.volume_heading ?? null,
        volume_title: previous.volume_title ?? null,
        volume_numbered: previous.volume_numbered ?? null,
      },
      [markKey(leader)]: {
        scene_id: leader,
        start: "join",
        left_out: previous.left_out,
      },
    });
    const next = new URLSearchParams(params);
    next.delete("giveStart");
    setParams(next, { preventScrollReset: true });
    setReturnedStart(false);
  }

  function closeHeadingOffer() {
    setHeadingOffer(undefined);
    if (params.has("restoreHeading")) {
      const next = new URLSearchParams(params);
      next.delete("restoreHeading");
      setParams(next, { replace: true, preventScrollReset: true });
    }
  }

  async function openExport(entry: OutputFormat) {
    setExportFailure("");
    setFormat(entry);
    setReview(undefined);
    reviewDestination.current = undefined;
    setChecking(true);
    try {
      setReview(
        await cache.fetchQuery({
          queryKey: bookKeys.exportReport(projectId, exportRange, entry),
          staleTime: 0,
          queryFn: ({ signal }) =>
            loadBookReport(api, projectId, signal, {
              ...exportRange,
              format: entry,
            }),
        }),
      );
    } catch (error) {
      exportError(error);
    } finally {
      setChecking(false);
    }
  }

  function exportError(error: unknown) {
    if (error instanceof ApiError && error.code === "export.range_changed") {
      setFormat(undefined);
      chooseRange(true);
      void cache.invalidateQueries({ queryKey: bookKeys.report(projectId) });
      return;
    }
    setExportFailure(
      error instanceof ApiError ? error.message : t("errors:unexpected"),
    );
  }

  function chooseRange(changed: boolean) {
    setRangeDraft(changed ? { first: "", last: "" } : range);
    setRangeNeedsReview(changed);
    setRangeOpen(true);
  }

  async function saveLayout(button?: HTMLButtonElement) {
    setSavingLayout(true);
    try {
      if (await editor.save()) {
        if (
          button &&
          (document.activeElement === button ||
            document.activeElement === document.body)
        )
          document
            .getElementById("book-contents-title")
            ?.focus({ preventScroll: true });
      }
    } finally {
      setSavingLayout(false);
    }
  }

  const saveFromKeyboard = useEffectEvent((event: KeyboardEvent) => {
    if (event.defaultPrevented || !isSaveKey(event)) return;
    if (!selection && document.querySelector('[aria-modal="true"]')) return;
    event.preventDefault();
    if (event.repeat || !valid || savingLayout || conflict) return;
    if (selection) {
      if (!blankHeading && saveMark() !== false) void saveLayout();
    } else if (pendingDraft) void saveLayout();
  });
  useEffect(() => {
    document.addEventListener("keydown", saveFromKeyboard);
    return () => document.removeEventListener("keydown", saveFromKeyboard);
  }, []);

  async function exportBook() {
    if (!format || pendingDraft || !review || rangeChanged) return false;
    try {
      await downloadBook(api, projectId, format, {
        ...exportRange,
        ...(format === "txt" ? { split } : {}),
      });
      setFormat(undefined);
    } catch (error) {
      exportError(error);
      return false;
    }
  }

  const startSubject = params.get("scene");
  const startLeader = params.get("giveStart");
  const startSubjectName = startSubject && index.get(startSubject)?.title;
  const startLeaderName = startLeader && index.get(startLeader)?.title;
  const labels = new Map(scenes.map(({ id, title }) => [id, title]));
  const settingLabels: Readonly<Record<string, string>> = {
    title: t("book:settings.bookTitle"),
    author: t("book:settings.author"),
    synopsis: t("book:settings.synopsis"),
    note: t("book:settings.note"),
    numerals: t("book:settings.numerals"),
    starting_number: t("book:settings.startingNumber"),
    missing_text: t("book:settings.missingText"),
    text_encoding: t("book:settings.encoding"),
    chapter_word: t("book:settings.chapterWord"),
    volume_word: t("book:settings.volumeWord"),
    scene_break: t("book:settings.sceneBreak"),
    paragraph_indent: t("book:settings.indent"),
    empty_line_between_paragraphs: t("book:settings.paragraphLines"),
    word_chapter_page_break: t("book:settings.pageBreak"),
  };
  const description = (key: string, value: DraftValue | undefined) => {
    if (key.startsWith("mark:"))
      return describeLayoutMark(t, value as Mark | undefined);
    if (typeof value === "boolean")
      return value ? t("book:editor.on") : t("book:editor.off");
    return knownValue(value) || t("book:editor.blank");
  };
  const conflictFields =
    conflict && conflict !== "deleted" ? trackLayout(conflict) : {};

  return (
    <div className={styles.book}>
      <a className={styles.reviewJump} href="#book-reading-tools">
        {needsReview === undefined
          ? t("book:export.review")
          : t("book:export.reviewCount", { count: needsReview })}
      </a>
      <div className={styles.contentsColumn}>
        <BookContents
          projectId={projectId}
          scenes={scenes}
          report={report}
          contents={draftContents}
          marks={marks}
          selected={selected}
          select={select}
          start={(scene) => open({ scene, kind: "start" })}
          join={(scene, preceding) => open({ scene, kind: "join", preceding })}
          include={(scene, include) =>
            editor.stage({
              [markKey(scene.id)]: { ...markFor(scene.id), left_out: !include },
            })
          }
          chapterSettings={(scene) => open({ scene, kind: "settings" })}
        />
      </div>
      <aside
        className={styles.readingTools}
        id="book-reading-tools"
        aria-label={t("book:export.review")}
        tabIndex={-1}
      >
        {(pendingDraft || editor.status.state === "saved") && (
          <div
            className={styles.draftActions}
            data-pending={pendingDraft || undefined}
          >
            {pendingDraft && (
              <>
                <button
                  type="button"
                  className={styles.saveLayout}
                  disabled={
                    savingLayout ||
                    !valid ||
                    editor.status.state === "saving" ||
                    Boolean(conflict)
                  }
                  onClick={(event) => void saveLayout(event.currentTarget)}
                >
                  {t("book:editor.save")}
                </button>
                <QuietAction onClick={editor.cancel.request}>
                  {t("drafts:discardChanges")}
                </QuietAction>
                {(editedMarks.size > 0 || numberingChanged) && (
                  <span>{t("book:editor.pendingHeadings")}</span>
                )}
              </>
            )}
            {editor.status.state === "saved" && (
              <span role="status">{t("book:editor.saved")}</span>
            )}
          </div>
        )}
        {sideReport && (
          <BookReport
            report={
              editor.draft?.fields[settingKey("missing_text")] === undefined
                ? sideReport
                : { ...sideReport, missing_text: settings.missing_text }
            }
            scenes={index}
            deleted={deletedNames}
            projectId={projectId}
            reveal={reveal}
            writingLanguage={project.writing_language}
          />
        )}
        {ranged && !rangeChanged && scopedReport.isPending && <LoadingState />}
        {ranged && !rangeChanged && scopedReport.isError && (
          <ErrorState
            message={scopedReport.error.message}
            retry={() => void scopedReport.refetch()}
          />
        )}
        {reportError && (
          <ErrorState
            message={reportError.message}
            retry={() => void refreshReport().catch(() => undefined)}
          />
        )}
        <section className={styles.export}>
          <h2 className={styles.sectionTitle}>{t("book:export.title")}</h2>
          <div className={styles.exportOptions}>
            <QuietAction onClick={() => chooseRange(rangeChanged)}>
              {rangeChanged
                ? t("book:export.chooseAgain")
                : t("book:export.rangeButton", {
                    range: rangeName,
                    characters: characters(sideReport?.characters),
                  })}
            </QuietAction>
            {rangeChanged && (
              <Notice tone="warning">{t("book:export.rangeChanged")}</Notice>
            )}
          </div>
          <BookSettings
            settings={settings}
            heading={draftContents[0]?.heading}
            projectName={project.name}
            onChange={(key, value) =>
              editor.stage({ [settingKey(key)]: value })
            }
          />
          <div className={styles.formats}>
            {formats.map((entry) => (
              <button
                className={styles.format}
                type="button"
                key={entry}
                disabled={pendingDraft || rangeChanged || !sideReport}
                onClick={() => void openExport(entry)}
              >
                <strong>{formatName(entry)}</strong>
                <span>{entry === "markdown" ? ".md" : `.${entry}`}</span>
                <span className={styles.formatScope}>
                  {rangeName}
                  {!rangeChanged && ` · ${characters(sideReport?.characters)}`}
                </span>
              </button>
            ))}
          </div>
          {formatError && (
            <ErrorState message={formatError.message} retry={refreshFormats} />
          )}
          {pendingDraft && <p>{t("book:export.saveFirst")}</p>}
        </section>
        {!valid && (
          <Notice tone="warning">{t("book:settings.numberRequired")}</Notice>
        )}
        {!editor.stored && (
          <Notice tone="warning">{t("book:editor.storageFailed")}</Notice>
        )}
        {editor.status.state === "failed" && (
          <Notice tone="warning">
            {editor.status.reason === t("drafts:actionFailed")
              ? t("book:editor.resumeSave")
              : editor.status.reason}
          </Notice>
        )}
        {!editor.draft && <DraftRecovery {...editor.recovery} />}
        {conflict && !editor.conflict.open && (
          <QuietAction onClick={() => void editor.save()}>
            {t("book:editor.reviewConflict")}
          </QuietAction>
        )}
        <GroupingNotice
          projectId={projectId}
          changes={availableChanges}
          names={labels}
          onRestoreHeading={(mark) => setHeadingOffer(mark.scene_id)}
        />
        {startSubjectName && startLeaderName && (
          <Notice
            tone="warning"
            action={
              <QuietAction onClick={() => setReturnedStart(true)}>
                {t("book:notice.giveStart")}
              </QuietAction>
            }
          >
            {t("book:editor.giveStart", {
              scene: startSubjectName,
              leader: startLeaderName,
            })}
          </Notice>
        )}
      </aside>
      {offeredHeading && offeredScene && (
        <ConfirmDialog
          open
          title={t("book:notice.restoreImportHeading")}
          description={
            offeredTitle
              ? t("book:editor.restoreImportHeading", {
                  scene: offeredScene.title,
                  heading: offeredTitle,
                })
              : t("book:editor.restoreImportUnheaded", {
                  scene: offeredScene.title,
                })
          }
          confirmLabel={t("book:editor.apply")}
          onOpenChange={(open) => {
            if (!open) closeHeadingOffer();
          }}
          onConfirm={() => {
            editor.stage({
              [markKey(offeredHeading.scene_id)]: offeredHeading,
            });
            closeHeadingOffer();
          }}
        >
          {followingScenes.length ? (
            <>
              <p>{t("book:editor.restoreImportFollowing")}</p>
              <ul>
                {followingScenes.map((id) => (
                  <li key={id}>
                    {index.get(id)?.title ?? t("book:notice.scene")}
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p>{t("book:editor.restoreImportOnlyScene")}</p>
          )}
          <p>{t("book:editor.restoreImportSave")}</p>
        </ConfirmDialog>
      )}
      {selection && markDraft && (
        <ConfirmDialog
          open
          title={
            selection.kind === "join"
              ? t("book:contents.joinChapter")
              : t("book:contents.chapterSettings")
          }
          confirmLabel={t("book:editor.apply")}
          confirmDisabled={blankHeading}
          onOpenChange={(open) => {
            if (!open) choose(undefined);
          }}
          onConfirm={saveMark}
        >
          {selection.kind === "join" ? (
            <>
              <p>
                {t("book:editor.join", {
                  scene: selection.scene.title,
                  chapter: selection.preceding.heading,
                })}
              </p>
              <label>
                <input
                  type="checkbox"
                  checked={markDraft.start === "continue"}
                  onChange={(event) =>
                    setMarkDraft({
                      ...markDraft,
                      start: event.target.checked ? "continue" : "join",
                    })
                  }
                />{" "}
                {t("book:editor.continue")}
              </label>
            </>
          ) : (
            <>
              <p>
                {selection.kind === "settings"
                  ? t("book:editor.settingsFor", {
                      scene: selection.scene.title,
                    })
                  : t("book:editor.start", { scene: selection.scene.title })}
              </p>
              <div
                onKeyDown={(event) => {
                  if (
                    event.key === "Enter" &&
                    !event.nativeEvent.isComposing &&
                    event.keyCode !== 229 &&
                    event.target instanceof HTMLInputElement &&
                    event.target.type === "text"
                  ) {
                    event.preventDefault();
                    if (!blankHeading) saveMark();
                  }
                }}
              >
                <MarkFields mark={markDraft} change={setMarkDraft} />
              </div>
              {blankHeading && <p>{t("book:editor.requiredHeading")}</p>}
            </>
          )}
        </ConfirmDialog>
      )}
      {rangeOpen && (
        <ConfirmDialog
          open
          title={t("book:export.range")}
          confirmLabel={t("book:editor.apply")}
          confirmDisabled={!isValidRange(rangeDraft)}
          onOpenChange={setRangeOpen}
          onConfirm={() => {
            setRange(rangeDraft);
            setRangeOpen(false);
          }}
        >
          {rangeNeedsReview && (
            <Notice tone="warning">{t("book:export.rangeChanged")}</Notice>
          )}
          <Field
            label={t("book:export.first")}
            control={(props) => (
              <select
                {...props}
                value={rangeDraft.first}
                onChange={(event) => {
                  const first = event.target.value;
                  setRangeDraft({ first, last: first ? rangeDraft.last : "" });
                }}
              >
                <option value="">{t("book:export.whole")}</option>
                {chapters.map(({ heading, scene_id }) => (
                  <option key={scene_id} value={scene_id}>
                    {heading}
                  </option>
                ))}
              </select>
            )}
          />
          <Field
            label={t("book:export.last")}
            control={(props) => (
              <select
                {...props}
                value={rangeDraft.last}
                onChange={(event) => {
                  const last = event.target.value;
                  setRangeDraft({ last, first: last ? rangeDraft.first : "" });
                }}
              >
                <option value="">{t("book:export.whole")}</option>
                {chapters.map(({ heading, scene_id }) => (
                  <option key={scene_id} value={scene_id}>
                    {heading}
                  </option>
                ))}
              </select>
            )}
          />
          {!isValidRange(rangeDraft) && <p>{t("book:export.invalidRange")}</p>}
        </ConfirmDialog>
      )}
      {format && (
        <ConfirmDialog
          open
          wide
          title={t("book:export.heading", {
            format: formatName(format),
            range: rangeLabel(review ?? sideReport),
            characters: characters(
              review?.characters ?? sideReport?.characters,
            ),
          })}
          scrollBody
          restoreFocus={() =>
            reviewDestination.current
              ? document
                  .getElementById(`book-scene-${reviewDestination.current}`)
                  ?.querySelector<HTMLButtonElement>("[data-book-row] button")
              : undefined
          }
          busy={checking}
          confirmDisabled={!review || pendingDraft || rangeChanged}
          confirmLabel={t("book:export.download")}
          onConfirm={exportBook}
          onOpenChange={(open) => {
            if (!open) setFormat(undefined);
          }}
        >
          {review && (
            <BookReport
              report={review}
              scenes={index}
              deleted={deletedNames}
              projectId={projectId}
              reveal={(id) => {
                reviewDestination.current = id;
                setFormat(undefined);
                reveal(id);
              }}
              writingLanguage={project.writing_language}
              expanded
            />
          )}
          {rangeChanged && (
            <Notice
              tone="warning"
              action={
                <QuietAction
                  onClick={() => {
                    setFormat(undefined);
                    chooseRange(true);
                  }}
                >
                  {t("book:export.chooseAgain")}
                </QuietAction>
              }
            >
              {t("book:export.rangeChanged")}
            </Notice>
          )}
          {format === "txt" && (
            <label>
              <input
                type="checkbox"
                checked={split}
                onChange={(event) => setSplit(event.target.checked)}
              />{" "}
              {t("book:export.split")}
            </label>
          )}
          {exportFailure && <Notice tone="warning">{exportFailure}</Notice>}
        </ConfirmDialog>
      )}
      {returnedStart && (
        <ConfirmDialog
          open
          title={t("book:notice.giveStart")}
          description={t("book:editor.giveStart", {
            scene: startSubjectName,
            leader: startLeaderName,
          })}
          confirmLabel={t("book:editor.apply")}
          onOpenChange={setReturnedStart}
          onConfirm={reviewStart}
        />
      )}
      {editor.cancel.open && (
        <ConfirmDialog
          open
          destructive
          title={t("drafts:discardChangesTitle")}
          confirmLabel={t("drafts:discardChanges")}
          restoreFocus={actionFocus.restoreFocus}
          onOpenChange={(open) => {
            if (!open) editor.cancel.close();
          }}
          onConfirm={() => {
            if (!editor.cancel.discard()) return false;
            actionFocus.afterDialog(() =>
              document.getElementById("book-contents-title"),
            );
          }}
        />
      )}
      {conflict && conflict !== "deleted" && editor.conflict.open && (
        <ConflictDialog
          variant="settings"
          title={t("book:editor.conflict")}
          note={t("book:editor.conflictHelp")}
          fields={Object.entries(editor.draft?.fields ?? {}).map(
            ([key, value]) => ({
              label: key.startsWith("mark:")
                ? (labels.get(key.slice(5)) ?? t("book:report.deleted"))
                : (settingLabels[key.slice(8)] ??
                  t("book:editor.layoutSetting")),
              mine: description(key, value),
              current: description(key, conflictFields[key]),
            }),
          )}
          lang={project.writing_language}
          onClose={editor.conflict.close}
          keepMine={async () => {
            if (!(await editor.conflict.resolve()))
              throw new Error(t("errors:unexpected"));
          }}
          keepCurrent={() => {
            if (!editor.discard(conflict))
              throw new Error(t("errors:unexpected"));
          }}
        />
      )}
    </div>
  );
}

function MarkFields({
  mark,
  change,
}: {
  mark: Mark;
  change: (mark: Mark) => void;
}) {
  const { t } = useTranslation();
  function heading(volume: boolean) {
    const original = volume ? "volume_heading" : "heading";
    const named = volume ? "volume_title" : "title";
    const numbered = volume ? "volume_numbered" : "numbered";
    const mode =
      mark[original] != null
        ? "original"
        : mark[numbered] === false
          ? "none"
          : "automatic";
    const field = mode === "original" ? original : named;
    return (
      <section className={styles.settingsFields}>
        <Field
          label={
            volume
              ? t("book:editor.volumeNumbering")
              : t("book:editor.chapterNumbering")
          }
          control={(props) => (
            <select
              {...props}
              value={mode}
              onChange={(event) => {
                const mode = event.target.value;
                change({
                  ...mark,
                  [original]:
                    mode === "original"
                      ? (mark[original] ?? mark[named] ?? "")
                      : null,
                  [numbered]: mode === "none" ? false : null,
                });
              }}
            >
              <option value="automatic">
                {t("book:contents.automaticNumber")}
              </option>
              <option value="original">{t("book:contents.ownHeading")}</option>
              <option value="none">{t("book:contents.unnumbered")}</option>
            </select>
          )}
        />
        <Field
          label={
            volume
              ? t("book:editor.volumeHeading")
              : t("book:editor.chapterHeading")
          }
          control={(props) => (
            <input
              {...props}
              maxLength={500}
              value={mark[field] ?? ""}
              onChange={(event) =>
                change({
                  ...mark,
                  [field]:
                    mode === "original"
                      ? event.target.value
                      : event.target.value || null,
                })
              }
            />
          )}
        />
      </section>
    );
  }
  return (
    <>
      {heading(false)}
      <label>
        <input
          type="checkbox"
          checked={mark.start === "volume"}
          onChange={(event) =>
            change({
              ...mark,
              start: event.target.checked ? "volume" : "chapter",
            })
          }
        />{" "}
        {t("book:editor.startVolume")}
      </label>
      {mark.start === "volume" && heading(true)}
    </>
  );
}
