import { useState } from "react";
import { useTranslation } from "react-i18next";
import { QuietAction } from "../../shared/Actions";
import { Notice } from "../../shared/Notice";
import type { ImportSummary, PlannedScene, Removal } from "./api";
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
            <QuietAction
              disabled={disabled}
              destructive
              onClick={() => remove(item.import_id)}
            >
              {t("manuscript-import:removeImport")}
            </QuietAction>
          </li>
        ))}
      </ul>
      <PagePicker page={current} count={count} setPage={setPage} />
    </section>
  );
}

export function PlanTable({
  plan,
  received,
  titles,
  openScene,
  language,
}: {
  plan: readonly PlannedScene[];
  received?: readonly string[];
  titles: ReadonlyMap<string, string>;
  openScene(id: string): void;
  language: string;
}) {
  const { t } = useTranslation();
  const { number, place } = useImportLabels();
  const [page, setPage] = useState(0);
  const size = 25;
  const length = received?.length ?? plan.length;
  const count = Math.ceil(length / size);
  const current = Math.max(0, Math.min(page, count - 1));
  if (!length && received) return null;
  return (
    <>
      {!received && (
        <p>{t("manuscript-import:plannedScenes", { count: length })}</p>
      )}
      {length > 0 && (
        <table
          className={styles.result}
          aria-label={
            received
              ? t("manuscript-import:sceneResults")
              : t("manuscript-import:exactPlan")
          }
        >
          <thead>
            <tr>
              <th scope="col">{t("manuscript-import:importOrder")}</th>
              <th scope="col">{t("manuscript-import:sceneTitle")}</th>
              <th scope="col">{t("manuscript-import:sourcePlace")}</th>
              {received && (
                <th scope="col">{t("manuscript-import:chosenText")}</th>
              )}
            </tr>
          </thead>
          <tbody>
            {Array.from(
              { length: Math.min(size, length - current * size) },
              (_, row) => {
                const index = current * size + row;
                const item = plan[index];
                const id = received?.[index];
                const liveTitle = id ? titles.get(id) : undefined;
                const title =
                  liveTitle ??
                  item?.title ??
                  t("manuscript-import:awaitingScene");
                return (
                  <tr key={id ?? index}>
                    <td>{number(item?.position ?? index + 1)}</td>
                    <th scope="row">
                      {id && liveTitle ? (
                        <QuietAction
                          lang={language}
                          onClick={() => openScene(id)}
                        >
                          {title}
                        </QuietAction>
                      ) : (
                        <span lang={language}>{title}</span>
                      )}
                      {item && item.parts > 1 && (
                        <p>
                          {t("manuscript-import:continuation", {
                            part: item.part,
                            total: item.parts,
                          })}
                        </p>
                      )}
                    </th>
                    <td>{item && place(item.place)}</td>
                    {received && <td>{t("common:codes.Origin.imported")}</td>}
                  </tr>
                );
              },
            )}
          </tbody>
        </table>
      )}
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
