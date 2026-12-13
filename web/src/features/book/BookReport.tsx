import { useTranslation } from "react-i18next";
import { QuietAction, QuietLink } from "../../shared/Actions";
import type { BookReport as Report, BookScene } from "./book-data";
import styles from "./Book.module.css";

export function BookReport({
  report,
  scenes,
  deleted,
  projectId,
  reveal,
  writingLanguage,
  expanded = false,
  screenplay = false,
}: {
  report: Report;
  scenes: ReadonlyMap<string, BookScene>;
  deleted: ReadonlyMap<string, string>;
  projectId: string;
  reveal: (id: string) => void;
  writingLanguage: string;
  expanded?: boolean;
  screenplay?: boolean;
}) {
  const { t } = useTranslation();
  const chapterFor = new Map(
    report.contents.flatMap((chapter) =>
      chapter.scenes.map((id) => [id, chapter] as const),
    ),
  );
  const missing = screenplay
    ? []
    : report.not_chosen.filter((id) => chapterFor.has(id));
  const missingOutside = screenplay
    ? []
    : report.not_chosen.filter((id) => !chapterFor.has(id));
  const placeholder = report.missing_text === "placeholder";
  const placeholderLanguage = writingLanguage.toLowerCase().startsWith("zh")
    ? "zh-CN"
    : "en";
  const groups = [
    [
      t("script:reportMissing", { count: report.not_adapted.length }),
      screenplay ? report.not_adapted : [],
    ],
    [
      t("script:reportChanged", { count: report.prose_changed.length }),
      screenplay ? report.prose_changed : [],
    ],
    [
      placeholder
        ? t("book:report.missingPlaceholder", { count: missing.length })
        : t("book:report.missingOmit", { count: missing.length }),
      missing,
      "missing",
    ],
    [
      t("book:report.unplacedMissing", { count: missingOutside.length }),
      missingOutside,
      "unplacedMissing",
    ],
    [
      t("book:report.unfinished", { count: report.unfinished.length }),
      report.unfinished,
      "unfinished",
    ],
    [
      t("book:report.different", { count: report.draft_differs.length }),
      report.draft_differs,
    ],
    [
      t("book:report.unplaced", { count: report.unplaced.length }),
      report.unplaced,
    ],
    [
      t("book:report.excluded", { count: report.left_out.length }),
      report.left_out,
      "excluded",
    ],
    [
      t("book:report.stranded", { count: report.stranded_marks.length }),
      report.stranded_marks,
    ],
    [
      t("book:report.emptyVolumes", { count: report.empty_volumes.length }),
      report.empty_volumes,
    ],
    [
      screenplay
        ? t("script:reportEmptyEpisodes", {
            count: report.empty_chapters.length,
          })
        : t("book:report.emptyChapters", {
            count: report.empty_chapters.length,
          }),
      report.empty_chapters,
    ],
    [
      t("book:report.numbering", { count: report.heading_numbers.length }),
      report.heading_numbers.map((row) => row.scene_id),
    ],
    [
      t("book:report.punctuation", { count: report.punctuation.length }),
      report.punctuation.map((row) => row.scene_id),
    ],
    [
      t("book:report.removed", {
        count: report.removed_characters.reduce(
          (sum, row) => sum + row.count,
          0,
        ),
      }),
      report.removed_characters.map((row) => row.scene_id ?? null),
    ],
  ] as const;
  const chapterHeadings = new Map(
    (report.contents ?? []).map(({ scene_id, heading }) => [scene_id, heading]),
  );

  function entries(ids: readonly (string | null)[], kind?: string) {
    return (
      <ul className={expanded ? styles.reportItems : undefined}>
        {[...new Set(ids)].map((id) => {
          const scene = id ? scenes.get(id) : undefined;
          const chapter = id ? chapterFor.get(id) : undefined;
          return (
            <li key={id ?? "front"}>
              {scene && id ? (
                expanded ? (
                  <>
                    <span>
                      {[chapter?.volume_heading, chapter?.heading, scene.title]
                        .filter(Boolean)
                        .join(" · ")}
                      {kind === "missing" && (
                        <>
                          {" · "}
                          <strong>
                            {placeholder
                              ? t("book:report.placeholderText", {
                                  title: scene.title,
                                  lng: placeholderLanguage,
                                })
                              : t("book:report.omittedText")}
                          </strong>
                        </>
                      )}
                    </span>
                    <QuietAction
                      aria-label={t("book:report.viewScene", {
                        title: scene.title,
                      })}
                      onClick={() => reveal(id)}
                    >
                      {t("book:report.view")}
                    </QuietAction>
                  </>
                ) : (
                  <QuietAction onClick={() => reveal(id)}>
                    {scene.title}
                  </QuietAction>
                )
              ) : id ? (
                <QuietLink to={`/p/${projectId}/scenes?view=deleted`}>
                  {deleted.get(id) ?? t("book:report.deleted")}
                </QuietLink>
              ) : (
                t("book:report.frontMatter")
              )}
            </li>
          );
        })}
      </ul>
    );
  }

  const title = screenplay ? t("script:reportTitle") : t("book:report.title");
  return (
    <section aria-label={title} className={styles.report}>
      {!expanded && <h2 className={styles.sectionTitle}>{title}</h2>}
      {!groups.some(([, entries]) => entries.length) &&
        !(screenplay && report.doubtful_lines.length) && (
          <p>{t("book:report.clear")}</p>
        )}
      {groups.map(
        ([label, ids, kind]) =>
          ids.length > 0 &&
          (expanded && kind ? (
            <section className={styles.reportGroup} data-kind={kind} key={kind}>
              <h3>{label}</h3>
              {entries(ids, kind)}
            </section>
          ) : (
            <details data-kind={kind} key={kind ?? label}>
              <summary>{label}</summary>
              {entries(ids, kind)}
            </details>
          )),
      )}
      {report.chapters.length > 0 && (
        <details>
          <summary>
            {screenplay
              ? t("script:reportEpisodeLengths")
              : t("book:report.chapterLengths")}
          </summary>
          <ul>
            {report.chapters.map(({ scene_id, characters }) => (
              <li key={scene_id}>
                <QuietAction onClick={() => reveal(scene_id)}>
                  {chapterHeadings.get(scene_id) ?? scenes.get(scene_id)?.title}
                </QuietAction>{" "}
                {t("book:report.characters", { count: characters })}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
