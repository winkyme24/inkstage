import { useLayoutEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { QuietAction } from "../../shared/Actions";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import {
  changeEntries,
  changeHeadings,
  entryChoices,
  headingChoices,
  headingLocation,
  originalEntry,
} from "./api";
import type {
  DoubtfulHeadings,
  Entry,
  EntryChoice,
  HeadingCandidate,
  Preview,
  Selection,
  SourcePlace,
} from "./api";
import styles from "./ManuscriptImport.module.css";

const pageSize = 25;

export function useImportLabels() {
  const { t, i18n } = useTranslation();
  const number = new Intl.NumberFormat(i18n.language).format;
  function heading(entry: Entry) {
    const title = entry.heading || entry.volume_heading;
    if (title) return title;
    if (entry.kind === "front") return t("manuscript-import:front");
    if (entry.kind === "volume_head") return t("manuscript-import:volumeHead");
    return t("manuscript-import:chapterNumber", { number: number(entry.id) });
  }
  function place({ line, paragraph, end, part, column }: SourcePlace) {
    const name =
      part === "word/document.xml" || part === "document"
        ? t("manuscript-import:mainDocument")
        : part === "word/footnotes.xml"
          ? t("manuscript-import:footnotePart")
          : part === "word/endnotes.xml"
            ? t("manuscript-import:endnotePart")
            : part === "word/comments.xml"
              ? t("manuscript-import:commentPart")
              : part === "text"
                ? t("manuscript-import:textPart")
                : part.startsWith("word/header")
                  ? t("manuscript-import:headerPart")
                  : part.startsWith("word/footer")
                    ? t("manuscript-import:footerPart")
                    : part.startsWith("word/media/")
                      ? t("manuscript-import:picture")
                      : t("manuscript-import:otherWordPart");
    const coordinates =
      line != null
        ? end != null && end !== line
          ? t("manuscript-import:lineRange", {
              start: number(line),
              end: number(end),
            })
          : t("manuscript-import:line", { number: number(line) })
        : paragraph == null
          ? name
          : end != null && end !== paragraph
            ? t("manuscript-import:paragraphRange", {
                part: name,
                start: number(paragraph),
                end: number(end),
              })
            : t("manuscript-import:paragraph", {
                part: name,
                number: number(paragraph),
              });
    return column == null
      ? coordinates
      : t("manuscript-import:withColumn", {
          place: coordinates,
          number: number(column),
        });
  }
  return { number, heading, place };
}

export function PagePicker({
  page,
  count,
  setPage,
  label,
}: {
  page: number;
  count: number;
  setPage(page: number): void;
  label?: string;
}) {
  const { t } = useTranslation();
  if (count <= 1) return null;
  return (
    <nav
      className={styles.actions}
      aria-label={label ?? t("manuscript-import:pages")}
    >
      <QuietAction disabled={page <= 0} onClick={() => setPage(page - 1)}>
        {t("manuscript-import:previousPage")}
      </QuietAction>
      <label>
        {t("manuscript-import:page")}{" "}
        <select
          value={page}
          onChange={(event) => setPage(Number(event.target.value))}
        >
          {Array.from({ length: count }, (_, i) => (
            <option key={i} value={i}>
              {i + 1}
            </option>
          ))}
        </select>
      </label>
      <QuietAction
        disabled={page >= count - 1}
        onClick={() => setPage(page + 1)}
      >
        {t("manuscript-import:nextPage")}
      </QuietAction>
    </nav>
  );
}

export function Chapters({
  preview,
  selection,
  change,
  headingDraft,
  stageHeadings,
  applyHeadings,
  previewSelection,
  unmatchedChoices,
  refreshingSplit,
  page,
  setPage,
}: {
  preview: Preview;
  selection: Selection;
  change(selection: Selection): void;
  headingDraft: Selection["headingDraft"];
  stageHeadings(selection: Selection): void;
  applyHeadings(): void;
  previewSelection: Selection;
  unmatchedChoices: readonly { entry: Entry; choice: EntryChoice }[];
  refreshingSplit: boolean;
  page: number;
  setPage(page: number): void;
}) {
  const { t } = useTranslation();
  const { heading, place, number } = useImportLabels();
  const [target, setTarget] = useState<number>();
  const [lineAnchor, setLineAnchor] = useState<number>();
  const targetRow = useRef<HTMLLIElement>(null);
  const toolbar = useRef<HTMLDivElement>(null);
  const decidedLine = useRef<{ key: string; top: number }>(undefined);
  const lastDecision = useRef<{ key: string; top: number }>(undefined);
  const lineControl = useRef<HTMLSelectElement>(null);
  useLayoutEffect(() => {
    if (target === undefined || refreshingSplit) return;
    targetRow.current?.focus({ preventScroll: true });
    targetRow.current?.scrollIntoView?.({ block: "center" });
  }, [target, refreshingSplit]);
  const [choosingMarker, setChoosingMarker] = useState(
    Boolean(selection.rules.marker),
  );
  const [marker, setMarker] = useState(selection.rules.marker ?? "");
  const [rulesOpen, setRulesOpen] = useState(false);
  const [expanded, setExpanded] = useState<number>();
  const count = Math.ceil(preview.entries.length / pageSize);
  const currentPage = Math.min(page, Math.max(0, count - 1));
  const retainingRows =
    refreshingSplit &&
    previewSelection.file === selection.file &&
    previewSelection.encoding === selection.encoding &&
    previewSelection.rules.marker === selection.rules.marker &&
    previewSelection.rules.one_chapter === selection.rules.one_chapter &&
    previewSelection.rules.sections_as_chapters ===
      selection.rules.sections_as_chapters;
  const choices = new Map(
    entryChoices(retainingRows ? previewSelection : selection).map((choice) => [
      choice.id,
      choice,
    ]),
  );
  const max = Math.max(
    1,
    ...preview.entries.map(({ figures }) => figures.source),
  );
  const contents = new Set<number>();
  const doubtful = new Map<number, SourcePlace>();
  const findingEntries = new Map<string, number>();
  for (const finding of preview.report.findings) {
    if (finding.entry_id == null) continue;
    if (finding.kind === "contents") contents.add(finding.entry_id);
    if (finding.kind === "doubtful_heading")
      findingEntries.set(headingLocation(finding.place), finding.entry_id);
  }
  const lineChoices = headingDraft?.headings ?? headingChoices(selection);
  const headingMode =
    headingDraft?.mode ?? selection.rules.doubtful_headings ?? "auto";
  const overrides = new Map(
    lineChoices.map((choice) => [headingLocation(choice), choice.heading]),
  );
  const candidates = new Map<number, HeadingCandidate[]>();
  let undecided = 0;
  for (const candidate of preview.heading_candidates) {
    const key = headingLocation(candidate.place);
    if (
      candidate.status !== "doubtful" &&
      !overrides.has(key) &&
      !findingEntries.has(key) &&
      decidedLine.current?.key !== key
    )
      continue;
    const position = candidate.place.line ?? candidate.place.paragraph ?? 0;
    const entryId =
      findingEntries.get(key) ??
      preview.entries
        .filter(
          ({ place: source }) =>
            source.part === candidate.place.part &&
            (source.line ?? source.paragraph ?? 0) <= position,
        )
        .at(-1)?.id;
    if (entryId === undefined) continue;
    if (
      candidate.status === "doubtful" &&
      !overrides.has(key) &&
      headingMode === "auto"
    ) {
      undecided++;
      if (!doubtful.has(entryId)) doubtful.set(entryId, candidate.place);
    }
    const items = candidates.get(entryId) ?? [];
    items.push(candidate);
    candidates.set(entryId, items);
  }
  const lineEntry =
    decidedLine.current &&
    [...candidates].find(([, items]) =>
      items.some(
        (candidate) =>
          headingLocation(candidate.place) === decidedLine.current?.key,
      ),
    )?.[0];
  const lineIndex =
    lineEntry === undefined
      ? -1
      : preview.entries.findIndex(({ id }) => id === lineEntry);
  const linePage = lineIndex < 0 ? undefined : Math.floor(lineIndex / pageSize);
  useLayoutEffect(() => {
    const saved = decidedLine.current;
    if (!saved || refreshingSplit) return;
    if (linePage !== undefined && linePage !== currentPage) {
      setPage(linePage);
      return;
    }
    const control = lineControl.current;
    decidedLine.current = undefined;
    if (!control) return;
    setLineAnchor(lineIndex);
    control.focus({ preventScroll: true });
    if (!control.getClientRects().length) return;
    control.scrollIntoView({ block: "nearest" });
    const toolbarBottom = toolbar.current?.getBoundingClientRect().bottom ?? 0;
    const top = Math.min(
      window.innerHeight - control.offsetHeight - 8,
      Math.max(saved.top, toolbarBottom + 8),
    );
    const delta = control.getBoundingClientRect().top - top;
    if (Math.abs(delta) <= 1) return;
    let scroller: HTMLElement | null = null;
    for (
      let parent = control.parentElement;
      parent;
      parent = parent.parentElement
    ) {
      if (
        parent.scrollHeight <= parent.clientHeight ||
        !/auto|scroll/u.test(getComputedStyle(parent).overflowY)
      )
        continue;
      scroller = parent;
      break;
    }
    if (scroller) scroller.scrollTop += delta;
    else window.scrollBy(0, delta);
    const rect = control.getBoundingClientRect();
    if (rect.bottom <= 0 || rect.top >= window.innerHeight)
      control.scrollIntoView({ block: "center" });
  }, [refreshingSplit, lineIndex, linePage, currentPage, setPage]);
  const review = preview.entries.flatMap(({ id }, index) =>
    doubtful.has(id) || contents.has(id) ? [index] : [],
  );
  const total = preview.entries.length;
  const start = currentPage * pageSize;
  const end = Math.min(start + pageSize, total);
  const anchor = target ?? lineAnchor;
  const previous = review.filter((index) => index < (anchor ?? start)).at(-1);
  const next = review.find(
    (index) => index >= (anchor === undefined ? start : anchor + 1),
  );
  const omittedCount = preview.entries.filter(
    ({ id }) => choices.get(id)?.placement === "omit",
  ).length;
  const continuing = new Set(
    preview.scenes
      .filter(({ parts }) => parts > 1)
      .map(({ entry_id }) => entry_id),
  );
  const visibleStart = target === start ? Math.max(0, start - 1) : start;
  const visibleEnd = target === end - 1 ? Math.min(total, end + 1) : end;

  function choosePage(value: number) {
    setTarget(undefined);
    setLineAnchor(undefined);
    decidedLine.current = undefined;
    setPage(value);
  }

  function jumpTo(index: number | undefined) {
    if (index === undefined) return;
    setPage(Math.floor(index / pageSize));
    setTarget(index);
  }
  const entryRules = selection.rules;
  function changeRules(rules: Partial<Selection["rules"]>) {
    if (refreshingSplit || headingDraft) return;
    change({ ...selection, rules: { ...selection.rules, ...rules } });
    choosePage(0);
    setExpanded(undefined);
  }
  function setHeading(candidate: HeadingCandidate, control: HTMLSelectElement) {
    if (refreshingSplit) return;
    const value = control.value as DoubtfulHeadings;
    const { part, line, paragraph } = candidate.place;
    if (part !== "text" && part !== "word/document.xml") return;
    const key = headingLocation(candidate.place);
    const next = lineChoices.filter(
      (choice) => headingLocation(choice) !== key,
    );
    if (value !== "auto")
      next.push({ part, line, paragraph, heading: value === "heading" });
    lastDecision.current = { key, top: control.getBoundingClientRect().top };
    stageHeadings(
      changeHeadings(
        {
          ...selection,
          rules: { ...selection.rules, doubtful_headings: headingMode },
        },
        next,
      ),
    );
  }
  function edit(id: number, changes: Partial<EntryChoice>) {
    if (refreshingSplit) return;
    const entry = preview.entries.find((item) => item.id === id);
    if (!entry) return;
    const original = originalEntry(
      entry,
      preview.choices.entries?.find((choice) => choice.id === id),
      preview.report.findings,
    );
    if (changes.heading === original.heading)
      changes = { ...changes, heading: null };
    if (changes.volume_heading === original.volume_heading)
      changes = { ...changes, volume_heading: null };
    choices.set(id, {
      id,
      merge: false,
      placement: "scene",
      ...choices.get(id),
      ...changes,
    });
    // A merge must always have an earlier entry that becomes a scene.
    let preceding = false;
    for (const entry of preview.entries) {
      const choice = choices.get(entry.id);
      if (!choice?.placement || choice.placement === "scene") {
        if (choice?.merge && !preceding)
          choices.set(entry.id, { ...choice, merge: false });
        preceding = true;
      }
    }
    change(
      changeEntries(
        selection,
        [...choices.values()].sort((a, b) => a.id - b.id),
      ),
    );
  }
  const firstPlaced = preview.entries.find((entry) => {
    const placement = choices.get(entry.id)?.placement;
    return placement == null || placement === "scene";
  })?.id;
  return (
    <>
      <div className={styles.reviewToolbar} ref={toolbar}>
        <div className={styles.titleRow}>
          <p aria-live="polite">
            {t("manuscript-import:chapterOverview", {
              total: number(total),
              review: number(undecided + contents.size),
              omitted: number(omittedCount),
            })}
          </p>
          <QuietAction
            aria-expanded={rulesOpen}
            onClick={() => setRulesOpen(!rulesOpen)}
          >
            {t("manuscript-import:splitRules")}
          </QuietAction>
        </div>
        <div className={styles.actions}>
          <QuietAction
            disabled={refreshingSplit || previous === undefined}
            onClick={() => jumpTo(previous)}
          >
            {t("manuscript-import:previousFinding")}
          </QuietAction>
          <QuietAction
            disabled={refreshingSplit || next === undefined}
            onClick={() => jumpTo(next)}
          >
            {t("manuscript-import:nextFinding")}
          </QuietAction>
          {headingDraft && (
            <QuietAction
              disabled={refreshingSplit}
              onClick={() => {
                setTarget(undefined);
                setExpanded(undefined);
                decidedLine.current = lastDecision.current;
                lastDecision.current = undefined;
                applyHeadings();
              }}
            >
              {t("manuscript-import:applyHeadingDecisions")}
            </QuietAction>
          )}
        </div>
        {unmatchedChoices.length > 0 && (
          <Notice tone="warning" density="compact">
            <details>
              <summary>{t("manuscript-import:entryChoicesLost")}</summary>
              <ul className={styles.unmatchedChoices}>
                {unmatchedChoices.map(({ entry, choice }) => (
                  <li key={entry.id}>
                    {heading(entry)} · {place(entry.place)} ·{" "}
                    {[
                      choice.heading != null &&
                        t("manuscript-import:editHeading"),
                      choice.volume_heading != null &&
                        t("manuscript-import:volumeHeading"),
                      choice.merge && t("manuscript-import:merge"),
                      choice.placement === "omit" &&
                        t("manuscript-import:omitted"),
                      choice.placement === "front_matter" &&
                        t("manuscript-import:frontMatter"),
                      choice.placement === "prepend" &&
                        t("manuscript-import:prepend"),
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </li>
                ))}
              </ul>
            </details>
          </Notice>
        )}
      </div>
      {(candidates.size > 0 || headingMode !== "auto") && (
        <Field
          label={t("manuscript-import:allDoubtfulHeadings")}
          control={(props) => (
            <select
              {...props}
              value={headingMode}
              aria-disabled={refreshingSplit || undefined}
              onChange={(event) => {
                if (refreshingSplit) return;
                stageHeadings(
                  changeHeadings(
                    {
                      ...selection,
                      rules: {
                        ...selection.rules,
                        doubtful_headings: event.target
                          .value as DoubtfulHeadings,
                      },
                    },
                    lineChoices,
                  ),
                );
              }}
            >
              <option value="auto">
                {t("manuscript-import:headingAutomatic")}
              </option>
              <option value="heading">
                {t("manuscript-import:useAsHeading")}
              </option>
              <option value="text">{t("manuscript-import:keepAsText")}</option>
            </select>
          )}
        />
      )}
      {preview.report.sections_inside_chapters > 0 && (
        <p>
          {t("manuscript-import:sectionCount", {
            count: preview.report.sections_inside_chapters,
          })}
        </p>
      )}
      {rulesOpen && (
        <div className={styles.rules}>
          <Field
            label={t("manuscript-import:splitRules")}
            control={(props) => (
              <select
                {...props}
                value={
                  choosingMarker
                    ? "marker"
                    : entryRules.one_chapter
                      ? "whole"
                      : entryRules.sections_as_chapters
                        ? "sections"
                        : "headings"
                }
                onChange={(event) => {
                  const mode = event.target.value;
                  if (mode === "marker") {
                    setChoosingMarker(true);
                  } else {
                    setChoosingMarker(false);
                    changeRules({
                      marker: null,
                      one_chapter: mode === "whole",
                      sections_as_chapters: mode === "sections",
                    });
                  }
                }}
              >
                <option value="headings">
                  {t("manuscript-import:originalHeadings")}
                </option>
                <option value="sections">
                  {t("manuscript-import:splitSections")}
                </option>
                <option value="whole">
                  {t("manuscript-import:wholeFile")}
                </option>
                <option value="marker">
                  {t("manuscript-import:markerMode")}
                </option>
              </select>
            )}
          />
          {choosingMarker && (
            <>
              <label htmlFor="import-marker">
                {t("manuscript-import:marker")}
              </label>
              <div className={styles.actions}>
                <input
                  id="import-marker"
                  value={marker}
                  maxLength={200}
                  onChange={(event) => setMarker(event.target.value)}
                />
                <QuietAction
                  disabled={!marker.trim()}
                  onClick={() =>
                    changeRules({
                      marker,
                      one_chapter: false,
                      sections_as_chapters: false,
                    })
                  }
                >
                  {t("manuscript-import:applyMarker")}
                </QuietAction>
              </div>
            </>
          )}
        </div>
      )}
      {(!refreshingSplit || retainingRows) && (
        <>
          {preview.entries.length === 0 && (
            <p>{t("manuscript-import:noChapters")}</p>
          )}
          {total > 0 && (
            <div className={styles.titleRow}>
              <p>
                {t("manuscript-import:chapterRange", {
                  start: number(start + 1),
                  end: number(end),
                  total: number(total),
                })}
              </p>
              <PagePicker
                page={currentPage}
                count={count}
                setPage={choosePage}
              />
            </div>
          )}
          <ol className={styles.chapters} start={visibleStart + 1}>
            {preview.entries
              .slice(visibleStart, visibleEnd)
              .map((entry, offset) => {
                const choice = choices.get(entry.id);
                const omitted = choice?.placement === "omit";
                const title = choice?.heading ?? heading(entry);
                const mergeAllowed =
                  firstPlaced != null && entry.id > firstPlaced;
                const current = visibleStart + offset === target;
                const doubtfulPlace = doubtful.get(entry.id);
                return (
                  <li
                    key={entry.id}
                    ref={current ? targetRow : undefined}
                    tabIndex={current ? -1 : undefined}
                    data-review-target={current || undefined}
                  >
                    <div className={styles.chapter}>
                      <input
                        type="checkbox"
                        disabled={refreshingSplit}
                        checked={!omitted}
                        aria-label={t("manuscript-import:includeChapter", {
                          title,
                        })}
                        onChange={(event) =>
                          edit(entry.id, {
                            placement: event.target.checked ? "scene" : "omit",
                            merge: false,
                          })
                        }
                      />
                      <div>
                        <strong className={styles.chapterTitle}>{title}</strong>
                        <p className={styles.firstLine}>{entry.first_line}</p>
                      </div>
                      <div>
                        <div>
                          {t("manuscript-import:characters", {
                            count: entry.figures.source,
                          })}
                        </div>
                        <progress
                          className={styles.lengthBar}
                          aria-hidden="true"
                          data-nonempty={entry.figures.source > 0 || undefined}
                          max={max}
                          value={entry.figures.source}
                        />
                        {omitted && (
                          <p className={styles.caution}>
                            {t("manuscript-import:omitted")}
                          </p>
                        )}
                        {contents.has(entry.id) && (
                          <p className={styles.caution}>
                            {t("manuscript-import:looksLikeContents")}
                          </p>
                        )}
                        {doubtfulPlace && (
                          <p className={styles.caution}>
                            {t("manuscript-import:doubtfulHeading")} ·{" "}
                            {place(doubtfulPlace)}
                          </p>
                        )}
                        {entry.kind === "volume_head" && (
                          <p className={styles.caution}>
                            {t("manuscript-import:volumeHead")}
                          </p>
                        )}
                        {!omitted &&
                          (continuing.has(entry.id) ||
                            (!choice?.merge &&
                              entry.figures.kept > 30_000)) && (
                            <p className={styles.caution}>
                              {t("manuscript-import:longChapter")}
                            </p>
                          )}
                        {choice?.merge && (
                          <p>{t("manuscript-import:merging")}</p>
                        )}
                      </div>
                      <div className={styles.chapterActions}>
                        <QuietAction
                          disabled={refreshingSplit}
                          aria-expanded={expanded === entry.id}
                          onClick={() =>
                            setExpanded(
                              expanded === entry.id ? undefined : entry.id,
                            )
                          }
                        >
                          {entry.kind === "chapter"
                            ? t("manuscript-import:editHeading")
                            : t("manuscript-import:reviewPlacement")}
                        </QuietAction>
                        {mergeAllowed && entry.kind === "chapter" && (
                          <QuietAction
                            aria-pressed={Boolean(choice?.merge)}
                            disabled={omitted || refreshingSplit}
                            onClick={() =>
                              edit(entry.id, {
                                merge: !choice?.merge,
                                placement: "scene",
                              })
                            }
                          >
                            {choice?.merge
                              ? t("manuscript-import:unmerge")
                              : t("manuscript-import:merge")}
                          </QuietAction>
                        )}
                      </div>
                    </div>
                    {candidates.get(entry.id)?.map((candidate) => {
                      const key = headingLocation(candidate.place);
                      const explicit = overrides.get(key);
                      return (
                        <div className={styles.entryEditor} key={key}>
                          <p>{candidate.text}</p>
                          <Field
                            label={t("manuscript-import:headingAt", {
                              place: place(candidate.place),
                            })}
                            control={(props) => (
                              <select
                                {...props}
                                ref={
                                  decidedLine.current?.key === key
                                    ? lineControl
                                    : undefined
                                }
                                aria-disabled={refreshingSplit || undefined}
                                value={
                                  explicit === undefined
                                    ? "auto"
                                    : explicit
                                      ? "heading"
                                      : "text"
                                }
                                onChange={(event) =>
                                  setHeading(candidate, event.currentTarget)
                                }
                              >
                                <option value="auto">
                                  {t("manuscript-import:headingAutomatic")}
                                </option>
                                <option value="heading">
                                  {t("manuscript-import:useAsHeading")}
                                </option>
                                <option value="text">
                                  {t("manuscript-import:keepAsText")}
                                </option>
                              </select>
                            )}
                          />
                        </div>
                      );
                    })}
                    {expanded === entry.id && (
                      <div className={styles.entryEditor}>
                        <p>{place(entry.place)}</p>
                        {entry.kind === "chapter" ? (
                          <Field
                            label={t("manuscript-import:heading")}
                            control={(props) => (
                              <input
                                {...props}
                                value={choice?.heading ?? entry.heading ?? ""}
                                onChange={(event) =>
                                  edit(entry.id, {
                                    heading: event.target.value,
                                  })
                                }
                              />
                            )}
                          />
                        ) : (
                          <Field
                            label={t("manuscript-import:whereEntry")}
                            control={(props) => (
                              <select
                                {...props}
                                value={choice?.placement ?? "scene"}
                                onChange={(event) =>
                                  edit(entry.id, {
                                    placement: event.target
                                      .value as EntryChoice["placement"],
                                    merge: false,
                                  })
                                }
                              >
                                <option value="scene">
                                  {t("manuscript-import:ownScene")}
                                </option>
                                {entry.kind === "front" ? (
                                  <option value="front_matter">
                                    {t("manuscript-import:frontMatter")}
                                  </option>
                                ) : (
                                  <option value="prepend">
                                    {t("manuscript-import:prepend")}
                                  </option>
                                )}
                                <option value="omit">
                                  {t("manuscript-import:omitted")}
                                </option>
                              </select>
                            )}
                          />
                        )}
                        {entry.volume_heading !== null && (
                          <Field
                            label={t("manuscript-import:volumeHeading")}
                            control={(props) => (
                              <input
                                {...props}
                                value={
                                  choice?.volume_heading ??
                                  entry.volume_heading ??
                                  ""
                                }
                                onChange={(event) =>
                                  edit(entry.id, {
                                    volume_heading: event.target.value,
                                  })
                                }
                              />
                            )}
                          />
                        )}
                      </div>
                    )}
                  </li>
                );
              })}
          </ol>
          <PagePicker
            page={currentPage}
            count={count}
            setPage={choosePage}
            label={t("manuscript-import:chapterPagesBottom")}
          />
        </>
      )}
    </>
  );
}
