import { useMemo, useState } from "react";
import type { RefObject } from "react";
import { useTranslation } from "react-i18next";
import { QuietAction } from "../../shared/Actions";
import { Notice } from "../../shared/Notice";
import { hasDifference } from "./api";
import type { Finding, Report } from "./api";
import { PagePicker, useImportLabels } from "./Chapters";
import styles from "./ManuscriptImport.module.css";

export function ImportReport({
  report,
  compact = false,
  headingRef,
  stale = false,
}: {
  report: Report;
  compact?: boolean;
  headingRef?: RefObject<HTMLHeadingElement | null>;
  stale?: boolean;
}) {
  const { t } = useTranslation();
  const { number, heading, place } = useImportLabels();
  const { figures } = report;
  const mismatch = hasDifference(report);
  const entries = useMemo(
    () => new Map(report.entries.map((entry) => [entry.id, entry])),
    [report.entries],
  );
  const groups = useMemo(() => {
    const grouped = new Map<Finding["kind"], Finding[]>();
    for (const finding of report.findings) {
      const group = grouped.get(finding.kind);
      if (group) group.push(finding);
      else grouped.set(finding.kind, [finding]);
    }
    return grouped;
  }, [report.findings]);

  function titleOf(item: Finding) {
    const entry =
      item.entry_id == null ? undefined : entries.get(item.entry_id);
    return entry ? heading(entry) : undefined;
  }

  function download() {
    const lines = [
      t("manuscript-import:reportTitle"),
      t("manuscript-import:sumSentence", {
        kept: number(figures.kept),
        reported: number(figures.reported),
        source: number(figures.source),
      }),
      t("manuscript-import:counting"),
    ];
    if (figures.added)
      lines.push(t("manuscript-import:added", { count: figures.added }));
    if (mismatch) {
      lines.push(
        t("manuscript-import:difference", {
          number: number(figures.difference),
        }),
      );
      for (const id of report.entries_with_difference) {
        const entry = entries.get(id);
        if (entry)
          lines.push(
            `${heading(entry)} · ${place(entry.place)} · ${t("manuscript-import:entryDifference", { counted: number(entry.figures.kept + entry.figures.reported), source: number(entry.figures.source) })}`,
          );
      }
      if (report.difference_outside_entries)
        lines.push(
          t("manuscript-import:outsideDifference", {
            number: number(report.difference_outside_entries),
          }),
        );
    }
    for (const [kind, findings] of groups) {
      lines.push("", t(`common:codes.ManuscriptFinding.${kind}`));
      for (const item of findings) {
        lines.push(
          [
            titleOf(item),
            place(item.place),
            item.characters > 0 &&
              t("manuscript-import:characters", { count: item.characters }),
            item.occurrences > 1 &&
              t("manuscript-import:occurrences", { count: item.occurrences }),
          ]
            .filter(Boolean)
            .join(" · "),
        );
        if (item.detail !== null && item.detail !== undefined)
          lines.push(item.detail);
        if (item.text !== null && item.text !== undefined)
          lines.push(item.text);
      }
    }
    const url = URL.createObjectURL(
      new Blob([lines.join("\n")], { type: "text/plain;charset=utf-8" }),
    );
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = t("manuscript-import:reportFilename");
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return (
    <section
      aria-label={t("manuscript-import:reportTitle")}
      className={styles.report}
    >
      <div className={styles.titleRow}>
        {!compact && (
          <h1 ref={headingRef} tabIndex={-1}>
            {t("manuscript-import:reportTitle")}
          </h1>
        )}
        {compact && (
          <p>
            {t("manuscript-import:sumSentence", {
              kept: number(figures.kept),
              reported: number(figures.reported),
              source: number(figures.source),
            })}
          </p>
        )}
        <QuietAction
          className={styles.reportDownload}
          onClick={download}
          disabled={stale}
        >
          {t("manuscript-import:saveReport")}
        </QuietAction>
      </div>
      {mismatch && (
        <Notice tone="warning">
          <p>
            {t("manuscript-import:difference", {
              number: number(figures.difference),
            })}
          </p>
          {report.entries_with_difference.length > 0 && (
            <ul>
              {report.entries_with_difference.map((id) => {
                const entry = entries.get(id);
                return (
                  entry && (
                    <li key={id}>
                      {heading(entry)} · {place(entry.place)} ·{" "}
                      {t("manuscript-import:entryDifference", {
                        counted: number(
                          entry.figures.kept + entry.figures.reported,
                        ),
                        source: number(entry.figures.source),
                      })}
                    </li>
                  )
                );
              })}
            </ul>
          )}
          {report.difference_outside_entries !== 0 && (
            <p>
              {t("manuscript-import:outsideDifference", {
                number: number(report.difference_outside_entries),
              })}
            </p>
          )}
        </Notice>
      )}
      {!compact && (
        <div className={styles.figures}>
          <dl>
            <dt>{t("manuscript-import:kept")}</dt>
            <dd>{number(figures.kept)}</dd>
          </dl>
          <div aria-hidden="true" className={styles.sign}>
            +
          </div>
          <dl>
            <dt>{t("manuscript-import:reported")}</dt>
            <dd>{number(figures.reported)}</dd>
          </dl>
          <div aria-hidden="true" className={styles.sign}>
            {figures.difference === 0 ? "=" : "≠"}
          </div>
          <dl>
            <dt>{t("manuscript-import:source")}</dt>
            <dd>{number(figures.source)}</dd>
          </dl>
        </div>
      )}
      <p>{t("manuscript-import:counting")}</p>
      {figures.added > 0 && (
        <p>{t("manuscript-import:added", { count: figures.added })}</p>
      )}
      {groups.size === 0 && <p>{t("manuscript-import:noFindings")}</p>}
      {[...groups.entries()].map(([kind, findings]) => (
        <FindingGroup
          key={kind}
          title={t(`common:codes.ManuscriptFinding.${kind}`)}
          findings={findings}
          titleOf={titleOf}
        />
      ))}
      <Notice>{t("manuscript-import:reportEphemeral")}</Notice>
    </section>
  );
}

function FindingGroup({
  title,
  findings,
  titleOf,
}: {
  title: string;
  findings: Finding[];
  titleOf(finding: Finding): string | undefined;
}) {
  const { t } = useTranslation();
  const { place } = useImportLabels();
  const [open, setOpen] = useState(false);
  const [page, setPage] = useState(0);
  const size = 40;
  const count = Math.ceil(findings.length / size);
  const currentPage = Math.min(page, count - 1);
  const total = findings.reduce((sum, item) => sum + item.characters, 0);
  const occurrences = findings.reduce(
    (sum, item) => sum + (item.occurrences ?? 1),
    0,
  );
  return (
    <details
      className={styles.findingGroup}
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>
        {title} · {t("manuscript-import:occurrences", { count: occurrences })}
        {total > 0 &&
          ` · ${t("manuscript-import:characters", { count: total })}`}
      </summary>
      {open && (
        <>
          <ul className={styles.findingList}>
            {findings
              .slice(currentPage * size, (currentPage + 1) * size)
              .map((item, index) => (
                <li key={currentPage * size + index}>
                  <p>
                    {[
                      titleOf(item),
                      place(item.place),
                      item.characters > 0 &&
                        t("manuscript-import:characters", {
                          count: item.characters,
                        }),
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                  {item.detail && (
                    <p className={styles.verbatim}>{item.detail}</p>
                  )}
                  {item.text && <p className={styles.verbatim}>{item.text}</p>}
                </li>
              ))}
          </ul>
          <PagePicker page={currentPage} count={count} setPage={setPage} />
        </>
      )}
    </details>
  );
}
