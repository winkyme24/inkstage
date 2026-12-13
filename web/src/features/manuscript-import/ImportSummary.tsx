import { useState } from "react";
import { useTranslation } from "react-i18next";
import { QuietAction } from "../../shared/Actions";
import { Notice } from "../../shared/Notice";
import type { Entry, ImportSummary, Preview, Removal } from "./api";
import { PagePicker, useImportLabels } from "./Chapters";
import styles from "./ManuscriptImport.module.css";

export function ImportHistory({
  imports,
  remove,
  disabled,
}: {
  imports: readonly ImportSummary[];
  remove(id: string): void;
  disabled: boolean;
}) {
  const { t, i18n } = useTranslation();
  const [page, setPage] = useState(0);
  const date = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: "medium",
    timeStyle: "short",
  });
  const number = new Intl.NumberFormat(i18n.language).format;
  const size = 5;
  const count = Math.ceil(imports.length / size);
  const current = Math.min(page, count - 1);
  if (!imports.length) return null;
  return (
    <section
      className={styles.history}
      aria-label={t("manuscript-import:earlierImports")}
    >
      <h2>{t("manuscript-import:earlierImports")}</h2>
      <p>{t("manuscript-import:earlierHelp")}</p>
      <ul className={styles.findingList}>
        {imports.slice(current * size, (current + 1) * size).map((item) => (
          <li className={styles.titleRow} key={item.import_id}>
            <div>
              <p>
                <time dateTime={item.created_at}>
                  {date.format(new Date(item.created_at))}
                </time>
                {" · "}
                {t("manuscript-import:importedChapters", {
                  count: item.chapter_count,
                })}
              </p>
              <p>
                {t("manuscript-import:remainingScenes", {
                  remaining: number(item.remaining_scene_count),
                  total: number(item.scene_count),
                })}
              </p>
            </div>
            {item.removed ? (
              <p>{t("manuscript-import:importAlreadyRemoved")}</p>
            ) : (
              <QuietAction
                disabled={disabled}
                destructive
                onClick={() => remove(item.import_id)}
              >
                {t("manuscript-import:removeImport")}
              </QuietAction>
            )}
          </li>
        ))}
      </ul>
      <PagePicker page={current} count={count} setPage={setPage} />
    </section>
  );
}

export function PlanTable({
  preview,
  language,
  recovering,
}: {
  preview: Preview;
  language: string;
  recovering: boolean;
}) {
  const { t } = useTranslation();
  const { number, place } = useImportLabels();
  const { scenes: plan, report, front_matter: frontMatter } = preview;
  const entries = new Map(preview.entries.map((entry) => [entry.id, entry]));
  const excluded = report.findings.flatMap((finding) =>
    finding.kind === "excluded" && finding.entry_id != null
      ? [{ entry_id: finding.entry_id, characters: finding.characters }]
      : [],
  );
  const sceneCharacters = plan.reduce((sum, item) => sum + item.characters, 0);
  const chapterCharacters = new Map<number, number>();
  for (const item of plan)
    chapterCharacters.set(
      item.entry_id,
      (chapterCharacters.get(item.entry_id) ?? 0) + item.characters,
    );
  const frontCharacters = frontMatter.reduce(
    (sum, item) => sum + item.characters,
    0,
  );
  const [page, setPage] = useState(0);
  const size = 25;
  const count = Math.ceil(plan.length / size);
  const current = Math.max(0, Math.min(page, count - 1));
  return (
    <>
      <p>
        {recovering
          ? t("manuscript-import:earlierPlan")
          : t("manuscript-import:plannedScenes", { count: plan.length })}
      </p>
      <p>
        {t("manuscript-import:planBodyFigures", {
          scenes: number(sceneCharacters),
          front: number(frontCharacters),
        })}
      </p>
      <p>
        {t("manuscript-import:sumSentence", {
          kept: number(report.figures.kept),
          reported: number(report.figures.reported),
          source: number(report.figures.source),
        })}
      </p>
      {report.figures.added > 0 && (
        <p>{t("manuscript-import:added", { count: report.figures.added })}</p>
      )}
      {plan.length > 0 && (
        <table
          className={styles.result}
          aria-label={
            recovering
              ? t("manuscript-import:earlierPlanTitle")
              : t("manuscript-import:exactPlan")
          }
        >
          <thead>
            <tr>
              <th scope="col">{t("manuscript-import:importOrder")}</th>
              <th scope="col">{t("manuscript-import:sceneTitle")}</th>
              <th scope="col">{t("manuscript-import:bookHeadings")}</th>
              <th scope="col">{t("manuscript-import:sceneLength")}</th>
              <th scope="col">{t("manuscript-import:sourcePlace")}</th>
            </tr>
          </thead>
          <tbody>
            {plan.slice(current * size, (current + 1) * size).map((item) => (
              <tr key={item.position}>
                <td>{number(item.position)}</td>
                <th scope="row">
                  <span lang={language}>{item.title}</span>
                  {item.parts > 1 && (
                    <p>
                      {t("manuscript-import:continuation", {
                        part: item.part,
                        total: item.parts,
                      })}
                    </p>
                  )}
                </th>
                <td lang={language}>
                  {item.book_volume && <div>{item.book_volume}</div>}
                  {item.book_heading || t("manuscript-import:noPlanHeading")}
                </td>
                <td>
                  {item.characters
                    ? t("manuscript-import:characters", {
                        count: item.characters,
                      })
                    : t("manuscript-import:noBodyText")}
                  {item.parts > 1 && (
                    <div>
                      {t("manuscript-import:chapterTotal", {
                        count:
                          chapterCharacters.get(item.entry_id) ??
                          item.characters,
                      })}
                    </div>
                  )}
                </td>
                <td>{place(item.place)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <PagePicker page={current} count={count} setPage={setPage} />
      <PlanEntries
        title={t("manuscript-import:beforeBook")}
        items={frontMatter}
        entries={entries}
      />
      <PlanEntries
        title={t("manuscript-import:omitted")}
        items={excluded}
        entries={entries}
      />
    </>
  );
}

function PlanEntries({
  title,
  items,
  entries,
}: {
  title: string;
  items: readonly { entry_id: number; characters: number }[];
  entries: ReadonlyMap<number, Entry>;
}) {
  const { t } = useTranslation();
  const { heading, place } = useImportLabels();
  const [page, setPage] = useState(0);
  const size = 25;
  const count = Math.ceil(items.length / size);
  const current = Math.max(0, Math.min(page, count - 1));
  if (!items.length) return null;
  return (
    <section aria-label={title}>
      <h2>{title}</h2>
      <p>
        {t("manuscript-import:characters", {
          count: items.reduce((sum, item) => sum + item.characters, 0),
        })}
      </p>
      <ul className={styles.findingList}>
        {items
          .slice(current * size, (current + 1) * size)
          .map(({ entry_id, characters }) => {
            const entry = entries.get(entry_id);
            return (
              entry && (
                <li key={entry_id}>
                  {heading(entry)} · {place(entry.place)} ·{" "}
                  {t("manuscript-import:characters", { count: characters })}
                </li>
              )
            );
          })}
      </ul>
      <PagePicker page={current} count={count} setPage={setPage} />
    </section>
  );
}

export function ReceiptTable({
  ids,
  titles,
  openScene,
  language,
}: {
  ids: readonly string[];
  titles: ReadonlyMap<string, string>;
  openScene(id: string): void;
  language: string;
}) {
  const { t } = useTranslation();
  const [page, setPage] = useState(0);
  const size = 25;
  const count = Math.ceil(ids.length / size);
  const current = Math.max(0, Math.min(page, count - 1));
  if (!ids.length) return null;
  return (
    <>
      <table
        className={styles.result}
        aria-label={t("manuscript-import:sceneResults")}
      >
        <thead>
          <tr>
            <th scope="col">{t("manuscript-import:sceneTitle")}</th>
            <th scope="col">{t("manuscript-import:chosenText")}</th>
          </tr>
        </thead>
        <tbody>
          {ids.slice(current * size, (current + 1) * size).map((id) => {
            const title = titles.get(id);
            return (
              <tr key={id}>
                <th scope="row">
                  {title ? (
                    <QuietAction lang={language} onClick={() => openScene(id)}>
                      {title}
                    </QuietAction>
                  ) : (
                    t("manuscript-import:sceneUnavailable")
                  )}
                </th>
                <td>{t("common:codes.Origin.imported")}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <PagePicker page={current} count={count} setPage={setPage} />
    </>
  );
}

export function RemovalNotice({
  removal,
  titles,
}: {
  removal: Removal;
  titles: ReadonlyMap<string, string>;
}) {
  const { t } = useTranslation();
  return (
    <Notice tone="success">
      <p>
        {t("manuscript-import:removed", {
          count: removal.removed_scene_ids.length,
        })}
      </p>
      <p>{t("manuscript-import:restorable")}</p>
      {removal.kept_scene_ids.length > 0 && (
        <>
          <p>{t("manuscript-import:keptScenes")}</p>
          <ul>
            {removal.kept_scene_ids.map((id) => (
              <li key={id}>
                {titles.get(id) ?? t("manuscript-import:awaitingScene")}
              </li>
            ))}
          </ul>
        </>
      )}
    </Notice>
  );
}
