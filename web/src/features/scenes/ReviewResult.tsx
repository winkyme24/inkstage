import { useId, useState } from "react";
import { useTranslation } from "react-i18next";
import type { components } from "../../api/schema";
import { QuietAction } from "../../shared/Actions";
import { Notice } from "../../shared/Notice";
import {
  count,
  filterFindings,
  quoteSegments,
  record,
  reviewParagraphs,
  severities,
} from "./review-data";
import type { Finding, FindingState, ReviewRun, Severity } from "./review-data";
import styles from "./SceneReview.module.css";

export function ReviewCounts({ run }: { run: ReviewRun }) {
  const { t } = useTranslation();
  return t("review:counts", {
    returned: count(run.counts.returned),
    dropped: count(record(run.counts.dropped).quote_not_found),
  });
}

export function ReviewResult({
  run,
  text,
  previous,
  version,
  language,
  rigour,
  updating,
  change,
  rule,
  revise,
}: {
  run: ReviewRun;
  text: string;
  previous: boolean;
  version: string;
  language: string;
  rigour: components["schemas"]["Rigour"];
  updating: boolean;
  change: (finding: Finding, state: FindingState) => Promise<boolean>;
  rule: (finding: Finding) => void;
  revise: (finding: Finding) => void;
}) {
  const { t } = useTranslation();
  const id = useId();
  const severityNames = new Map<string, string>([
    ["all", t("review:severity.all")],
    ["hard", t("review:severity.hard")],
    ["soft", t("review:severity.soft")],
    ["minor", t("review:severity.minor")],
  ]);
  const kinds = new Map<string, string>([
    ["contradiction", t("review:kinds.contradiction")],
    ["cause", t("review:kinds.cause")],
    ["motive", t("review:kinds.motive")],
    ["convenience", t("review:kinds.convenience")],
  ]);
  const refKinds = new Map<unknown, string>([
    ["rule", t("review:referenceKinds.rule")],
    ["card", t("review:referenceKinds.card")],
    ["node", t("review:referenceKinds.node")],
    ["scene", t("review:referenceKinds.scene")],
    ["version", t("review:referenceKinds.version")],
  ]);
  const [level, setLevel] = useState(rigour);
  const [severity, setSeverity] = useState<Severity | "all">("all");
  const [showAll, setShowAll] = useState(false);
  const [showIgnored, setShowIgnored] = useState(false);
  const [showFixed, setShowFixed] = useState(false);
  const [selected, select] = useState<string | undefined>(
    run.findings.find(
      ({ state, severity }) =>
        state === "open" && (rigour !== "low" || severity === "hard"),
    )?.id,
  );
  const [ignored, setIgnored] = useState<string>();
  const { findings, folded } = filterFindings(
    run.findings,
    severity,
    level === "low" && !showAll,
    showIgnored,
  );
  const ignoredFinding = run.findings.find(
    (finding) => finding.id === ignored && finding.state === "ignored",
  );
  const fixed = findings.filter(({ state }) => state === "fixed");
  const open = findings.filter(
    ({ state, id }) => state !== "fixed" && id !== ignoredFinding?.id,
  );
  const paragraphs = reviewParagraphs(text);

  function focusFinding(finding: Finding, side: "mark" | "card") {
    select(finding.id);
    if (side === "card") {
      if (finding.state === "fixed") setShowFixed(true);
      if (severity !== "all" && severity !== finding.severity)
        setSeverity("all");
      if (finding.severity !== "hard") setShowAll(true);
    }
    requestAnimationFrame(() => {
      const target = document.getElementById(`${id}-${side}-${finding.id}`);
      target?.focus({ preventScroll: true });
      target?.scrollIntoView({ block: "nearest" });
    });
  }

  async function setState(finding: Finding, state: FindingState) {
    if (!(await change(finding, state))) return;
    setIgnored(state === "ignored" ? finding.id : undefined);
    if (state === "fixed") setShowFixed(false);
    requestAnimationFrame(() => {
      const destination =
        state === "ignored"
          ? `${id}-undo-${finding.id}`
          : state === "fixed"
            ? `${id}-fixed`
            : `${id}-card-${finding.id}`;
      document.getElementById(destination)?.focus();
    });
  }

  function card(finding: Finding) {
    const {
      position,
      state,
      severity,
      kind,
      paragraph,
      quote,
      note,
      basis,
      refs,
    } = finding;
    return (
      <article
        key={finding.id}
        className={styles.finding}
        data-state={state}
        data-selected={selected === finding.id || undefined}
        onClick={(event) => {
          if (
            state !== "ignored" &&
            event.target instanceof Element &&
            !event.target.closest("button, a")
          )
            focusFinding(finding, "mark");
        }}
      >
        <h4>
          <QuietAction
            id={`${id}-card-${finding.id}`}
            className={styles.cardJump}
            disabled={state === "ignored"}
            onClick={() => focusFinding(finding, "mark")}
          >
            <span className={styles.badge}>
              {position}
              {state === "fixed" ? " ✓" : ""}
            </span>
            {t("review:findingHeading", {
              kind: kinds.get(kind) ?? t("review:observation"),
              severity: severityNames.get(severity) ?? t("review:observation"),
              paragraph,
            })}
          </QuietAction>
        </h4>
        <blockquote lang={language}>{quote}</blockquote>
        {finding.ambiguous && <p>{t("review:ambiguous")}</p>}
        <p lang={language}>{note}</p>
        <div className={styles.basis}>
          <p>
            <strong>{t("review:basis")}</strong>{" "}
            <span lang={language}>{basis}</span>
          </p>
          {refs.map((ref, index) => (
            <p key={index}>
              <strong>
                {t("review:reference", {
                  label: ref.ref,
                  kind: refKinds.get(ref.kind) ?? t("review:material"),
                })}
              </strong>{" "}
              {typeof ref.quote === "string" ? (
                <q lang={language}>{ref.quote}</q>
              ) : (
                t("review:referenceGone")
              )}
            </p>
          ))}
        </div>
        <div className={styles.actions}>
          {state === "ignored" ? (
            <QuietAction
              disabled={updating}
              onClick={() => void setState(finding, "open")}
            >
              {t("review:undoIgnore")}
            </QuietAction>
          ) : (
            <>
              <QuietAction
                disabled={updating}
                onClick={() =>
                  void setState(finding, state === "fixed" ? "open" : "fixed")
                }
              >
                {state === "fixed" ? t("review:reopen") : t("review:markFixed")}
              </QuietAction>
              <QuietAction
                disabled={updating}
                onClick={() => void setState(finding, "ignored")}
              >
                {t("review:ignore")}
              </QuietAction>
              <QuietAction
                className={styles.endAction}
                disabled={!quote || !note}
                onClick={() => revise(finding)}
              >
                {t("review:reviseNote")}
              </QuietAction>
            </>
          )}
        </div>
      </article>
    );
  }

  return (
    <>
      {previous && <Notice tone="warning">{t("review:earlierVersion")}</Notice>}
      <div className={styles.result}>
        <section className={styles.paper} aria-label={t("review:reviewedText")}>
          <header>
            <h2>{version}</h2>
            <p>{t("review:paragraphCount", { count: paragraphs.length })}</p>
          </header>
          <div className={styles.prose} lang={language}>
            {paragraphs.map((paragraph, index) => (
              <div className={styles.paragraph} key={paragraph.start}>
                <span className={styles.paragraphNumber} aria-hidden="true">
                  {index + 1}
                </span>
                <p>
                  {quoteSegments(
                    paragraph.text,
                    paragraph.start,
                    run.findings,
                  ).map((segment) => {
                    const emphasized =
                      segment.marks.find(({ id }) => selected === id) ??
                      segment.marks[0];
                    if (!emphasized) return segment.text;
                    const starts = segment.marks.filter(
                      ({ utf16_start }) => utf16_start === segment.start,
                    );
                    return (
                      <mark
                        key={segment.start}
                        className={styles.mark}
                        data-state={emphasized.state}
                        data-selected={emphasized.id === selected || undefined}
                      >
                        {starts.map((finding) => (
                          <button
                            key={finding.id}
                            id={`${id}-mark-${finding.id}`}
                            type="button"
                            aria-label={t("review:markLabel", {
                              number: finding.position,
                              state:
                                finding.state === "fixed"
                                  ? t("review:fixedState")
                                  : t("review:openState"),
                              quote: finding.quote,
                            })}
                            className={styles.markJump}
                            onClick={() => focusFinding(finding, "card")}
                          >
                            <span aria-hidden="true" className={styles.badge}>
                              {finding.position}
                              {finding.state === "fixed" ? " ✓" : ""}
                            </span>
                            {segment.marks.length === 1 && segment.text}
                          </button>
                        ))}
                        {(segment.marks.length !== 1 || !starts.length) &&
                          segment.text}
                      </mark>
                    );
                  })}
                </p>
              </div>
            ))}
          </div>
        </section>
        <section className={styles.findings} aria-label={t("review:findings")}>
          {run.outcome === "clean" ? (
            <div className={styles.clean}>
              <Notice tone="success">
                <strong>{t("review:clean")}</strong>
              </Notice>
              <p>{t("review:cleanScope")}</p>
            </div>
          ) : (
            <>
              <div className={styles.filters}>
                <div
                  className={styles.actions}
                  role="group"
                  aria-label={t("review:severityLabel")}
                >
                  {(["all", ...severities] as const).map((option) => (
                    <button
                      type="button"
                      key={option}
                      aria-pressed={severity === option}
                      onClick={() => setSeverity(option)}
                    >
                      {severityNames.get(option)}
                      {" ("}
                      {
                        run.findings.filter(
                          (finding) =>
                            (showIgnored || finding.state !== "ignored") &&
                            (option === "all" || finding.severity === option),
                        ).length
                      }
                      {")"}
                    </button>
                  ))}
                </div>
                <div className={styles.actions}>
                  <label>
                    {t("review:rigour")}{" "}
                    <select
                      value={level}
                      onChange={(event) => {
                        setLevel(event.currentTarget.value as typeof level);
                        setSeverity("all");
                        setShowAll(false);
                      }}
                    >
                      <option value="high">
                        {t("review:rigourLevels.high")}
                      </option>
                      <option value="medium">
                        {t("review:rigourLevels.medium")}
                      </option>
                      <option value="low">
                        {t("review:rigourLevels.low")}
                      </option>
                    </select>
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      checked={showIgnored}
                      onChange={(event) =>
                        setShowIgnored(event.currentTarget.checked)
                      }
                    />
                    {t("review:showIgnored", {
                      count: count(run.counts.ignored),
                    })}
                  </label>
                </div>
              </div>
              <div className={styles.cards}>
                {folded > 0 && severity === "all" && (
                  <div className={styles.actions}>
                    <span>{t("review:folded", { count: folded })}</span>
                    <QuietAction onClick={() => setShowAll(true)}>
                      {t("review:showAll")}
                    </QuietAction>
                  </div>
                )}
                {severities.map((severity) => {
                  const group = open.filter(
                    (finding) => finding.severity === severity,
                  );
                  const receipt =
                    ignoredFinding?.severity === severity
                      ? ignoredFinding
                      : undefined;
                  if (!group.length && !receipt) return null;
                  return (
                    <section key={severity} className={styles.group}>
                      <h3>
                        {severityNames.get(severity)}{" "}
                        <span>{group.length}</span>
                      </h3>
                      {[...group, ...(receipt ? [receipt] : [])]
                        .sort((left, right) => left.position - right.position)
                        .map((finding) =>
                          finding === receipt ? (
                            <div key={finding.id} className={styles.actions}>
                              <span role="status">{t("review:ignored")}</span>
                              <QuietAction
                                id={`${id}-undo-${finding.id}`}
                                disabled={updating}
                                onClick={() => void setState(finding, "open")}
                              >
                                {t("review:undo")}
                              </QuietAction>
                              <QuietAction onClick={() => rule(finding)}>
                                {t("review:rule")}
                              </QuietAction>
                            </div>
                          ) : (
                            card(finding)
                          ),
                        )}
                    </section>
                  );
                })}
                {!!fixed.length && (
                  <details
                    open={showFixed}
                    onToggle={(event) => setShowFixed(event.currentTarget.open)}
                  >
                    <summary id={`${id}-fixed`}>
                      {t("review:fixedGroup", { count: fixed.length })}
                    </summary>
                    {showFixed && fixed.map(card)}
                  </details>
                )}
                {!open.length &&
                  !fixed.length &&
                  !folded &&
                  !ignoredFinding && <p>{t("review:noVisibleFindings")}</p>}
              </div>
            </>
          )}
        </section>
      </div>
    </>
  );
}
