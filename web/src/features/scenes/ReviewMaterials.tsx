import { useTranslation } from "react-i18next";
import type { components } from "../../api/schema";
import { useProject } from "../../shell/project-context";
import { count, record } from "./review-data";
import { useSceneCutNames } from "./SceneRunPreview";
import styles from "./SceneReview.module.css";

type Cut = components["schemas"]["ContextCut"];
const sections: { label: string; block: number; cuts: Cut["kind"][] }[] = [
  { label: "projectRules", block: 1, cuts: [] },
  { label: "scenePlan", block: 8, cuts: ["reveal_lines"] },
  { label: "cast", block: 4, cuts: ["cast"] },
  { label: "outline", block: 6, cuts: ["surroundings"] },
  { label: "earlierText", block: 5, cuts: ["earlier_text", "picked_text"] },
  { label: "nextText", block: 7, cuts: ["next_text"] },
  { label: "reviewedText", block: 9, cuts: [] },
];

export function ReviewMaterials({
  blocks,
  cuts,
  characters,
}: {
  blocks: unknown;
  cuts: unknown;
  characters: unknown;
}) {
  const { t } = useTranslation();
  const project = useProject();
  const labels = {
    projectRules: t("review:materialNames.projectRules"),
    scenePlan: t("review:materialNames.scenePlan"),
    cast: t("review:materialNames.cast"),
    outline: t("review:materialNames.outline"),
    earlierText: t("review:materialNames.earlierText"),
    nextText: t("review:materialNames.nextText"),
    reviewedText: t("review:materialNames.reviewedText"),
  };
  const sizes = new Map(
    (Array.isArray(blocks) ? blocks : []).map((value: unknown) => {
      const block = record(value);
      return [count(block.block), count(block.characters)];
    }),
  );
  const details: Cut[] = (Array.isArray(cuts) ? cuts : []).flatMap(
    (value: unknown) => {
      const cut = record(value);
      const kind = sections
        .flatMap(({ cuts }) => cuts)
        .find((kind) => kind === cut.kind);
      if (!kind) return [];
      const ids = Array.isArray(cut.ids)
        ? cut.ids.filter((id): id is string => typeof id === "string")
        : [];
      const removed = Object.entries(record(cut.removed_characters)).filter(
        (entry): entry is [string, number] => typeof entry[1] === "number",
      );
      return [
        {
          kind,
          ids,
          omitted: count(cut.omitted),
          shortened: count(cut.shortened),
          removed_characters: Object.fromEntries(removed),
        },
      ];
    },
  );
  const names = useSceneCutNames(details);
  return (
    <section className={styles.materials}>
      <h2>{t("review:materials")}</h2>
      <ol>
        {sections.map(({ label, block, cuts }) => {
          const matching = details.filter(({ kind }) => cuts.includes(kind));
          const size = block === 9 ? count(characters) : sizes.get(block);
          return (
            <li key={label}>
              <div className={styles.materialLine}>
                <strong>{labels[label as keyof typeof labels]}</strong>
                {size !== undefined && (
                  <span>{t("review:characters", { count: size })}</span>
                )}
              </div>
              {label === "cast" && <div>{t("review:castHidden")}</div>}
              {matching.map((cut) => (
                <div className={styles.cut} key={cut.kind}>
                  {t(`common:codes.ContextCutKind.${cut.kind}`)} ·{" "}
                  {t("scenes:runCutCounts", cut)}
                  {!!cut.ids?.length && (
                    <ul>
                      {cut.ids.map((id) => {
                        const title =
                          names.get(id) ?? t("review:referenceGone");
                        const removed = cut.removed_characters?.[id];
                        return (
                          <li
                            lang={
                              removed === undefined
                                ? project.writing_language
                                : undefined
                            }
                            key={id}
                          >
                            {removed === undefined
                              ? title
                              : t("review:earlierCut", {
                                  title,
                                  count: removed,
                                })}
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </div>
              ))}
            </li>
          );
        })}
      </ol>
      <p>{t("review:styleExcluded")}</p>
    </section>
  );
}
