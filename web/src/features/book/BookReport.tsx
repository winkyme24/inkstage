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
}: {
  report: Report;
  scenes: ReadonlyMap<string, BookScene>;
  deleted: ReadonlyMap<string, string>;
  projectId: string;
  reveal: (id: string) => void;
}) {
  const { t } = useTranslation();
  const groups = [
    [
      t("book:report.missing", { count: report.not_chosen.length }),
      report.not_chosen,
    ],
    [
      t("book:report.unfinished", { count: report.unfinished.length }),
      report.unfinished,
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
      t("book:report.emptyChapters", { count: report.empty_chapters.length }),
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
  return (
    <section aria-label={t("book:report.title")} className={styles.report}>
      <h2 className={styles.sectionTitle}>{t("book:report.title")}</h2>
      <p>{t("book:report.characters", { count: report.characters })}</p>
      {!groups.some(([, entries]) => entries.length) && (
        <p>{t("book:report.clear")}</p>
      )}
      {groups.map(
        ([label, entries]) =>
          entries.length > 0 && (
            <details key={label}>
              <summary>{label}</summary>
              <ul>
                {[...new Set(entries)].map((id) => {
                  const scene = id ? scenes.get(id) : undefined;
                  return (
                    <li key={id ?? "front"}>
                      {scene && id ? (
                        <QuietAction onClick={() => reveal(id)}>
                          {scene.title}
                        </QuietAction>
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
            </details>
          ),
      )}
      {report.chapters.length > 0 && (
        <details>
          <summary>{t("book:report.chapterLengths")}</summary>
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
