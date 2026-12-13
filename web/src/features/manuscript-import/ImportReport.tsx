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
    const text = new Map<Finding["kind"], Finding[]>();
    const notes = new Map<Finding["kind"], Finding[]>();
    for (const finding of report.findings) {
      const grouped =
        finding.kind !== "heading_separator" &&
        (finding.characters > 0 ||
          finding.kind === "excluded" ||
          finding.kind === "undefined_number" ||
          finding.kind === "undefined_symbol")
          ? text
          : notes;
      const group = grouped.get(finding.kind);
      if (group) group.push(finding);
      else grouped.set(finding.kind, [finding]);
    }
    return { text, notes };
  }, [report.findings]);
  const separators = t("manuscript-import:headingSeparators", {
    count:
      groups.notes
        .get("heading_separator")
        ?.reduce((sum, item) => sum + item.occurrences, 0) ?? 0,
  });
  const sections = [
    { heading: t("manuscript-import:textFindings"), findings: groups.text },
    { heading: t("manuscript-import:otherFindings"), findings: groups.notes },
  ];

  function findingLocation(item: Finding) {
    const entry =
      item.entry_id == null ? undefined : entries.get(item.entry_id);
    if (item.kind === "excluded" && entry) {
      const location = place(entry.place);
      const affectedRange = place(item.place);
      return [
        heading(entry),
        location,
        affectedRange !== location && affectedRange,
      ];
    }
    return [entry && heading(entry), place(item.place)];
  }

  function findingDetail({ kind, detail, text }: Finding) {
    if (detail == null) return;
    if (kind === "undefined_number")
      return t("manuscript-import:numberDetail", { id: detail });
    if (kind === "undefined_symbol") {
      const separator = detail.lastIndexOf(": ");
      if (separator !== -1)
        return t("manuscript-import:symbolDetail", {
          font: detail.slice(0, separator),
          code: detail.slice(separator + 2),
        });
    }
    if (kind === "object")
      return /^(drawing|pict|image)$/u.test(detail)
        ? t("manuscript-import:picture")
        : t("manuscript-import:embeddedObject");
    if (kind === "tracked_change") {
      switch (detail) {
        case "del":
        case "moveFrom":
          return t("manuscript-import:deletedWords");
        case "ins":
        case "moveTo":
          return t("manuscript-import:insertedWords");
        case "deleted_paragraph_mark":
          return t("manuscript-import:deletedParagraphBreak");
        default:
          return;
      }
    }
    if (
      kind === "deleted_text" ||
      kind === "footnote" ||
      kind === "endnote" ||
      kind === "comment" ||
      kind === "header_footer" ||
      kind === "unknown_element" ||
      (kind === "table" &&
        detail.replace(/\s/gu, "") === text?.replace(/\s/gu, ""))
    )
      return;
    return detail;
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
    for (const group of sections) {
      if (!group.findings.size) continue;
      lines.push("", group.heading);
      for (const [kind, findings] of group.findings) {
        if (kind === "heading_separator") {
          lines.push(separators);
          continue;
        }
        lines.push("", t(`common:codes.ManuscriptFinding.${kind}`));
        for (const item of findings) {
          lines.push(
            [
              ...findingLocation(item),
              item.characters > 0 &&
                t("manuscript-import:characters", { count: item.characters }),
              item.occurrences > 1 &&
                t("manuscript-import:occurrences", { count: item.occurrences }),
            ]
              .filter(Boolean)
              .join(" · "),
          );
          const detail = findingDetail(item);
          if (detail != null) lines.push(detail);
          if (
            item.text != null &&
            (item.kind !== "excluded" || item.text !== findingLocation(item)[0])
          )
            lines.push(item.text);
        }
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
  const save = (
    <QuietAction
      className={styles.reportDownload}
      onClick={download}
      disabled={stale}
    >
      {compact
        ? t("manuscript-import:saveReceiptReport")
        : t("manuscript-import:saveReport")}
    </QuietAction>
  );
  const findings = (
    <>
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
      {report.findings.length === 0 && (
        <p>{t("manuscript-import:noFindings")}</p>
      )}
      {sections.map(
        (group) =>
          group.findings.size > 0 && (
            <section key={group.heading}>
              <h2>{group.heading}</h2>
              {group.findings === groups.notes && (
                <p>{t("manuscript-import:formattingNotes")}</p>
              )}
              {[...group.findings].map(([kind, items]) =>
                kind === "heading_separator" ? (
                  <p key={kind}>{separators}</p>
                ) : (
                  <FindingGroup
                    key={kind}
                    title={t(`common:codes.ManuscriptFinding.${kind}`)}
                    findings={items}
                    location={findingLocation}
                    detailOf={findingDetail}
                  />
                ),
              )}
            </section>
          ),
      )}
    </>
  );
  return (
    <section
      aria-label={t("manuscript-import:reportTitle")}
      className={styles.report}
    >
      <div className={styles.titleRow}>
        {compact ? (
          <p>
            {t("manuscript-import:receiptFigures", {
              kept: number(figures.kept),
              reported: number(figures.reported),
            })}
          </p>
        ) : (
          <h1 ref={headingRef} tabIndex={-1}>
            {t("manuscript-import:reportTitle")}
          </h1>
        )}
        {save}
      </div>
      {compact ? (
        <>
          <p>{t("manuscript-import:reportEphemeral")}</p>
          <details className={styles.findingGroup}>
            <summary>{t("manuscript-import:report")}</summary>
            <div className={styles.report}>{findings}</div>
          </details>
        </>
      ) : (
        <>
          {findings}
          <Notice>{t("manuscript-import:reportEphemeral")}</Notice>
        </>
      )}
    </section>
  );
}

function FindingGroup({
  title,
  findings,
  location,
  detailOf,
}: {
  title: string;
  findings: Finding[];
  location(finding: Finding): (string | false | undefined)[];
  detailOf(finding: Finding): string | undefined;
}) {
  const { t } = useTranslation();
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
              .map((item, index) => {
                const parts = location(item);
                const detail = detailOf(item);
                return (
                  <li key={currentPage * size + index}>
                    <p>
                      {[
                        ...parts,
                        item.characters > 0 &&
                          t("manuscript-import:characters", {
                            count: item.characters,
                          }),
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                    {detail && <p className={styles.verbatim}>{detail}</p>}
                    {item.text &&
                      (item.kind !== "excluded" || item.text !== parts[0]) && (
                        <p className={styles.verbatim}>{item.text}</p>
                      )}
                  </li>
                );
              })}
          </ul>
          <PagePicker page={currentPage} count={count} setPage={setPage} />
        </>
      )}
    </details>
  );
}
