import { useRef } from "react";
import type { KeyboardEvent, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { QuietAction, QuietLink } from "../../shared/Actions";
import type { BookReport, BookScene, Chapter, Mark } from "./book-data";
import styles from "./Book.module.css";

export function BookContents({
  projectId,
  scenes,
  report,
  marks,
  selected,
  select,
  start,
  join,
  include,
  chapterSettings,
}: {
  projectId: string;
  scenes: BookScene[];
  report: BookReport;
  marks: ReadonlyMap<string, Mark>;
  selected?: string;
  select: (id: string) => void;
  start: (scene: BookScene) => void;
  join: (scene: BookScene, preceding: Chapter) => void;
  include: (scene: BookScene, include: boolean) => void;
  chapterSettings: (scene: BookScene) => void;
}) {
  const { t } = useTranslation();
  const buttons = useRef(new Map<string, HTMLButtonElement>());
  const chapters = new Map(
    (report.contents ?? []).flatMap((chapter) =>
      chapter.scenes.map((id) => [id, chapter] as const),
    ),
  );
  const placed = scenes.filter((scene) => scene.narrative_pos !== null);
  const unplaced = scenes.filter((scene) => scene.narrative_pos === null);
  const selectedId =
    selected && scenes.some(({ id }) => id === selected)
      ? selected
      : scenes[0]?.id;
  const readingOrder = [...placed, ...unplaced];
  const unfinished = new Set(report.unfinished);
  const differs = new Set(report.draft_differs);
  let previous: Chapter | undefined;
  let volume: string | null = null;

  function moveFocus(event: KeyboardEvent<HTMLButtonElement>, id: string) {
    const index = readingOrder.findIndex((scene) => scene.id === id);
    const next =
      event.key === "ArrowDown"
        ? index + 1
        : event.key === "ArrowUp"
          ? index - 1
          : event.key === "Home"
            ? 0
            : event.key === "End"
              ? readingOrder.length - 1
              : undefined;
    if (next === undefined) return;
    event.preventDefault();
    const scene = readingOrder[next];
    if (scene) buttons.current.get(scene.id)?.focus();
  }

  function row(
    scene: BookScene,
    index: number,
    preceding?: Chapter,
    headers?: ReactNode,
  ) {
    const mark = marks.get(scene.id);
    const chapter = chapters.get(scene.id);
    const active = selectedId === scene.id;
    const included = !mark?.left_out;
    const placedHere = scene.narrative_pos !== null;
    const rowStarts =
      mark?.start === "chapter" ||
      mark?.start === "volume" ||
      (!mark?.start && scene.id === chapter?.scene_id);
    const flags = [
      !included
        ? t("book:contents.excluded")
        : scene.chosen_version_id
          ? t("book:contents.chosen")
          : t("book:contents.unchosen"),
      included && unfinished.has(scene.id) ? t("book:contents.unfinished") : "",
      included && differs.has(scene.id)
        ? t("book:contents.differentDraft")
        : "",
      included && mark?.start === "continue"
        ? t("book:contents.continued")
        : included && mark?.start === "join"
          ? t("book:contents.joined")
          : "",
    ].filter(Boolean);
    return (
      <li key={scene.id} id={`book-scene-${scene.id}`}>
        {headers}
        <div
          className={styles.sceneRow}
          data-active={active || undefined}
          onMouseEnter={() => {
            if (!document.activeElement?.closest("[data-book-row]"))
              select(scene.id);
          }}
          data-book-row
        >
          <span className={styles.sceneNumber} aria-hidden="true">
            {index + 1}
          </span>
          <button
            className={styles.sceneTitle}
            type="button"
            ref={(button) => {
              if (button) buttons.current.set(scene.id, button);
              else buttons.current.delete(scene.id);
            }}
            aria-current={active || undefined}
            tabIndex={active ? 0 : -1}
            onFocus={() => select(scene.id)}
            onClick={() => select(scene.id)}
            onKeyDown={(event) => moveFocus(event, scene.id)}
          >
            {scene.title}
          </button>
          <span className={styles.sceneFlags}>{flags.join(" · ")}</span>
          {active && (
            <div className={styles.sceneActions}>
              {included && placedHere && (
                <>
                  <QuietAction
                    onClick={() => start(scene)}
                    aria-pressed={rowStarts}
                  >
                    {rowStarts
                      ? t("book:contents.chapterStart")
                      : t("book:contents.startChapter")}
                  </QuietAction>
                  <QuietAction
                    disabled={!preceding || preceding.scene_id === scene.id}
                    aria-pressed={
                      mark?.start === "join" || mark?.start === "continue"
                    }
                    onClick={() => preceding && join(scene, preceding)}
                  >
                    {t("book:contents.joinChapter")}
                  </QuietAction>
                </>
              )}
              <QuietAction onClick={() => include(scene, !included)}>
                {included
                  ? t("book:contents.leaveOut")
                  : t("book:contents.bringBack")}
              </QuietAction>
            </div>
          )}
        </div>
      </li>
    );
  }

  return (
    <section aria-labelledby="book-contents-title" className={styles.contents}>
      <header className={styles.contentsHeader}>
        <h1 id="book-contents-title">{t("book:navigation")}</h1>
        <QuietLink to={`/p/${projectId}/scenes`}>
          {t("book:contents.readingOrder")}
        </QuietLink>
      </header>
      {!scenes.length && (
        <p>
          {t("book:contents.empty")}{" "}
          <QuietLink to={`/p/${projectId}/scenes`}>
            {t("book:contents.openWriting")}
          </QuietLink>
        </p>
      )}
      <ol className={styles.contentsList}>
        {placed.map((scene, index) => {
          const chapter = chapters.get(scene.id);
          const preceding = previous;
          const starts = chapter?.scene_id === scene.id;
          const newVolume = chapter && chapter.volume_id !== volume;
          if (chapter) {
            previous = chapter;
            volume = chapter.volume_id;
          }
          return row(
            scene,
            index,
            preceding,
            starts ? (
              <>
                {newVolume && chapter.volume_heading && (
                  <h2 className={styles.volume}>{chapter.volume_heading}</h2>
                )}
                <div className={styles.chapterHeading}>
                  <h3>{chapter.heading}</h3>
                  <span>
                    {marks.get(scene.id)?.heading
                      ? t("book:contents.ownHeading")
                      : marks.get(scene.id)?.numbered === false
                        ? t("book:contents.unnumbered")
                        : t("book:contents.automaticNumber")}
                  </span>
                  <QuietAction
                    onClick={() => chapterSettings(scene)}
                    aria-label={t("book:contents.settingsNamed", {
                      name: chapter.heading,
                    })}
                  >
                    {t("book:contents.chapterSettings")}
                  </QuietAction>
                </div>
              </>
            ) : undefined,
          );
        })}
      </ol>
      {unplaced.length > 0 && (
        <>
          <h2 className={styles.volume}>{t("book:contents.unplaced")}</h2>
          <ol className={styles.contentsList}>
            {unplaced.map((scene, index) => row(scene, placed.length + index))}
          </ol>
        </>
      )}
    </section>
  );
}
