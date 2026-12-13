import { useCallback, useState } from "react";
import { useTranslation } from "react-i18next";
import type { components } from "../../api/schema";
import { EmptyState } from "../../shared/RegionStates";
import { WarningMark } from "../../shared/WarningMark";
import {
  ConflictNotice,
  OptionCard,
  StateMark,
} from "../../shared/VisualPieces";
import type { TreeNode } from "../outline/outline-data";
import { AdoptOption } from "./AdoptOption";
import { ArrangeResult } from "./ArrangeResult";
import { FigureTies } from "./FigureCardEditor";
import { orderingCounts } from "./arrangement";
import type { Move } from "./arrangement";
import { supportsAdoption } from "./adoption-data";
import type { AdoptionNode } from "./adoption-data";
import { ItemControls } from "./ItemControls";
import { FindingActions } from "./FindingActions";
import type { Item, Run } from "./queries";
import adoptionStyles from "./Adoption.module.css";
import styles from "./Help.module.css";

type Schema = components["schemas"];
type Option =
  | Schema["OptionContent"]
  | Schema["JustifyContent"]
  | Schema["FigureContent"]
  | Schema["FleshOutContent"];
type NodeIndex = ReadonlyMap<string, TreeNode>;
const findingChecks = new Set([
  "logic",
  "motive",
  "knowledge",
  "setting",
  "providence",
  "thread",
  "earned",
]);
const findingSeverities = new Set(["hard", "soft", "minor"]);

function readTitle(item: Item, fallback: string) {
  return typeof item.content.title === "string" ? item.content.title : fallback;
}

function Reasons({
  option,
  language,
  heading = true,
}: {
  option: Option;
  language: string;
  heading?: boolean;
}) {
  const { t } = useTranslation();
  const conflicts = option.conflicts_with?.filter((text) => text.trim()) ?? [];
  const labels = [
    [t("assist:holds"), [option.holds_because]],
    [t("assist:drawsOn"), option.draws_on],
    [t("assist:does"), option.does],
    [t("assist:setsUp"), option.sets_up],
    [t("assist:tradeoffs"), [option.costs]],
  ] as const;
  return (
    <section>
      {heading && (
        <h3 className={styles.visuallyHidden}>{t("assist:reasoning")}</h3>
      )}
      <dl className={styles.reasons}>
        {labels.map(([label, values]) => (
          <Reason
            key={label}
            label={label}
            values={values}
            language={language}
          />
        ))}
        {!conflicts.length && (
          <>
            <dt>{t("assist:conflictLabel")}</dt>
            <dd>{t("assist:noConflicts")}</dd>
          </>
        )}
      </dl>
      {conflicts.length > 0 && (
        <div className={styles.reasonConflict}>
          <ConflictNotice>
            <ul role="list" lang={language}>
              {conflicts.map((text, index) => (
                <li key={index}>{text}</li>
              ))}
            </ul>
          </ConflictNotice>
        </div>
      )}
    </section>
  );
}

function Reason({
  label,
  values,
  language,
}: {
  label: string;
  values: readonly (string | null)[] | undefined;
  language: string;
}) {
  const { t } = useTranslation();
  return (
    <>
      <dt>{label}</dt>
      <dd lang={language}>
        {values?.filter(Boolean).join("\n") || t("assist:notReported")}
      </dd>
    </>
  );
}

function Figure({
  figure,
  language,
}: {
  figure: Schema["FigureContent"];
  language: string;
}) {
  const { t } = useTranslation();
  const description = [
    [t("assist:who"), figure.who],
    [t("assist:wants"), figure.wants],
    [t("assist:ownLogic"), figure.own_logic],
    [t("assist:methods"), figure.methods],
    [t("assist:notAMask"), figure.not_a_mask],
    [t("assist:line"), figure.line],
    [t("assist:entersAt"), figure.enters_at],
  ] as const;
  return (
    <section>
      <h3 lang={language}>{figure.name}</h3>
      <p className={styles.metadata}>
        {t(`common:codes.FigureKind.${figure.kind}`)} ·{" "}
        {t(`common:codes.FigureScale.${figure.scale}`)}
      </p>
      <dl className={styles.reasons}>
        {description.map(([label, value]) => (
          <Reason
            key={label}
            label={label}
            values={[value]}
            language={language}
          />
        ))}
      </dl>
      <FigureTies ties={figure.ties ?? []} language={language} />
    </section>
  );
}

function OptionDetails({
  option,
  language,
}: {
  option: Option;
  language: string;
}) {
  const { t } = useTranslation();
  if ("who" in option)
    return (
      <div className={styles.compare} data-results="true">
        <Figure figure={option} language={language} />
        <div>
          <ProposedNodes nodes={option.nodes} language={language} />
          {option.cards?.length > 0 && (
            <section>
              <h3 className={styles.section}>{t("assist:proposedCards")}</h3>
              <ul className={styles.proposals}>
                {option.cards.map((card, index) => (
                  <li key={index}>
                    <strong lang={language}>{card.name}</strong>
                    {" · "}
                    {t(`common:codes.EntityKind.${card.kind}`)}
                    {card.summary && <p lang={language}>{card.summary}</p>}
                  </li>
                ))}
              </ul>
            </section>
          )}
          <Reasons option={option} language={language} />
        </div>
      </div>
    );
  return (
    <div className={styles.compare} data-results="true">
      <section>
        {"why_it_happens" in option && (
          <>
            <p className={styles.metadata}>
              {t(`common:codes.CauseKind.${option.cause_kind}`)}
            </p>
            <dl className={styles.reasons}>
              <Reason
                label={t("assist:happens")}
                values={[option.why_it_happens]}
                language={language}
              />
              <Reason
                label={t("assist:lasts")}
                values={[option.why_it_lasts]}
                language={language}
              />
            </dl>
          </>
        )}
        <ProposedNodes nodes={option.nodes} language={language} />
      </section>
      <Reasons option={option} language={language} />
    </div>
  );
}

function ProposedNodes({
  nodes,
  language,
}: {
  nodes: Option["nodes"];
  language: string;
}) {
  const { t } = useTranslation();
  return (
    <section>
      <h3 className={styles.section}>{t("assist:proposals")}</h3>
      <ol className={styles.proposals}>
        {nodes?.map((node, index) => (
          <li key={index}>
            <h4 lang={language}>{node.title}</h4>
            <StateMark state={node.state} />
            {node.purpose && <p lang={language}>{node.purpose}</p>}
            {node.body ? (
              <p className={styles.manuscript} lang={language}>
                {node.body}
              </p>
            ) : (
              <p className={adoptionStyles.emptyBody}>
                {t("assist:titleOnly")}
              </p>
            )}
            {node.entity_names?.length > 0 && (
              <p lang={language}>{node.entity_names.join(" · ")}</p>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

function ImportedNodes({
  nodes,
  language,
}: {
  nodes: Schema["ImportedNode"][];
  language: string;
}) {
  const { t } = useTranslation();
  return (
    <ol className={styles.proposals}>
      {nodes.map((node, index) => (
        <li key={index}>
          <strong lang={language}>{node.title}</strong>{" "}
          <StateMark state={node.state} />
          {node.purpose && <p lang={language}>{node.purpose}</p>}
          {node.body ? (
            <p className={styles.manuscript} lang={language}>
              {node.body}
            </p>
          ) : (
            <p className={adoptionStyles.emptyBody}>{t("assist:titleOnly")}</p>
          )}
          {node.children?.length > 0 && (
            <ImportedNodes nodes={node.children} language={language} />
          )}
        </li>
      ))}
    </ol>
  );
}

type ResultProps = {
  startAgain?: () => void;
  run: Run;
  items: Item[];
  projectId: string;
  language: string;
  index: NodeIndex;
  selectNode: (id: string) => void;
  openAdoption: (id: string) => void;
  anchorText?: string;
};

export function RunResults({
  run,
  items,
  projectId,
  language,
  index,
  selectNode,
  openAdoption,
  anchorText,
  startAgain,
}: ResultProps) {
  const { t } = useTranslation();
  const [optionId, setOptionId] = useState<string>();
  const [arrangedCounts, setArrangedCounts] = useState<
    Record<string, ReturnType<typeof orderingCounts>>
  >({});
  const reportCounts = useCallback(
    (id: string, counts: ReturnType<typeof orderingCounts>) =>
      setArrangedCounts((previous) =>
        previous[id]?.gaps === counts.gaps &&
        previous[id]?.pieces === counts.pieces
          ? previous
          : { ...previous, [id]: counts },
      ),
    [],
  );
  const [pointed, setPointed] = useState<{ item: string; node: string }>();
  const options = items.filter(
    ({ kind, content }) =>
      kind === "option" && typeof content.title === "string",
  );
  const selectedOption =
    options.find(({ id }) => id === optionId) ??
    options[run.tool === "bridge" && options.length === 3 ? 1 : 0];
  const rest = items.filter(({ kind }) => kind !== "option");
  if (run.tool === "import_outline" && items.length > 0) {
    return items.map((item) => {
      const content = item.content as Partial<Schema["ImportedOutlineContent"]>;
      return (
        <section key={item.id}>
          <AdoptOption
            projectId={projectId}
            run={run}
            item={item}
            title={t("assist:proposals")}
            original={content.nodes ?? []}
            index={index}
            language={language}
            openAdoption={openAdoption}
            readOnly={
              <>
                <h2 className={styles.section}>{t("assist:proposals")}</h2>
                <ImportedNodes
                  nodes={content.nodes ?? []}
                  language={language}
                />
              </>
            }
          />
        </section>
      );
    });
  }
  if (!options.length && !rest.length) {
    return run.status === "succeeded" ? (
      <EmptyState
        description={t("assist:noResultsHelp")}
        title={
          run.tool === "stress_test"
            ? t("assist:noFindings")
            : t("assist:noResults")
        }
      />
    ) : null;
  }
  return (
    <>
      {run.tool === "stress_test" && (
        <div className={styles.findingHeader}>
          <h2 className={styles.section}>
            {t("assist:findingsCount", { count: rest.length })}
          </h2>
          <span className={styles.metadata} lang={language}>
            {anchorText}
          </span>
        </div>
      )}
      {rest.length > 0 && (
        <ul className={styles.findings}>
          {rest.map((item) => {
            const finding =
              item.kind === "finding"
                ? (item.content as Partial<Schema["FindingContent"]>)
                : undefined;
            const title = finding
              ? finding.check && findingChecks.has(finding.check)
                ? t(`common:codes.FindingCheck.${finding.check}`)
                : t("assist:unknownFinding")
              : run.tool === "enrich_cast"
                ? t("assist:gapReading")
                : t("assist:answer");
            const text = finding?.problem ?? item.content.text;
            return (
              <li key={item.id}>
                {finding ? (
                  <div className={styles.findingHeader}>
                    <h3 className={styles.severity}>
                      <WarningMark /> {title}
                      {finding.severity &&
                        findingSeverities.has(finding.severity) && (
                          <>
                            {" "}
                            ·{" "}
                            {t(
                              `common:codes.FindingSeverity.${finding.severity}`,
                            )}
                          </>
                        )}
                    </h3>
                    {Array.isArray(finding.node_ids) &&
                      finding.node_ids.length > 0 && (
                        <div className={styles.links}>
                          <span className={styles.metadata}>
                            {t("assist:involves")}
                          </span>
                          {finding.node_ids.map((id) => {
                            const current =
                              pointed?.item === item.id && pointed.node === id;
                            return (
                              <button
                                key={id}
                                type="button"
                                className={styles.quiet}
                                aria-pressed={current}
                                disabled={!index.has(id)}
                                onClick={() => {
                                  setPointed({ item: item.id, node: id });
                                  selectNode(id);
                                }}
                              >
                                {current && <span aria-hidden="true">◆ </span>}
                                <span lang={language}>
                                  {index.get(id)?.title ??
                                    t("assist:anchorMissing")}
                                </span>
                              </button>
                            );
                          })}
                        </div>
                      )}
                  </div>
                ) : (
                  <h2 className={styles.section}>{title}</h2>
                )}
                {typeof text === "string" && (
                  <p lang={language} className={styles.manuscript}>
                    {text}
                  </p>
                )}
                {finding?.suggestion && (
                  <p>
                    <span>{t("assist:suggestion")}</span>{" "}
                    <span lang={language}>{finding.suggestion}</span>
                  </p>
                )}
                {finding && run.tool === "stress_test" && (
                  <FindingActions
                    finding={finding}
                    item={item}
                    projectId={projectId}
                    index={index}
                    language={language}
                  />
                )}
                <ItemControls
                  projectId={projectId}
                  item={item}
                  title={title}
                  ideaText={
                    finding &&
                    [finding.problem, finding.suggestion]
                      .filter(Boolean)
                      .join("\n\n")
                  }
                />
              </li>
            );
          })}
        </ul>
      )}
      {options.length > 0 && (
        <section aria-label={t("assist:options")}>
          <h2 className={styles.visuallyHidden}>{t("assist:options")}</h2>
          <div className={styles.options}>
            {options.map((item, index) => {
              const option = item.content as Partial<Option>;
              return (
                <OptionCard
                  key={item.id}
                  title={readTitle(item, t("assist:options"))}
                  ordinal={String.fromCharCode(65 + index)}
                  summary={option.holds_because ?? ""}
                  count={
                    option.nodes?.length ??
                    (Array.isArray(item.content.moves)
                      ? item.content.moves.length
                      : 0)
                  }
                  surprising={
                    run.tool === "arrange"
                      ? undefined
                      : option.flavour === "surprise"
                  }
                  countLabel={
                    run.tool === "arrange"
                      ? t(
                          "assist:arrangeCardCount",
                          item.ordering_counts ??
                            arrangedCounts[item.id] ??
                            orderingCounts(
                              (item.content.moves as Move[]) ?? [],
                            ),
                        )
                      : undefined
                  }
                  selected={item.id === selectedOption?.id}
                  onSelect={() => setOptionId(item.id)}
                />
              );
            })}
          </div>
          {selectedOption && (
            <>
              {run.tool === "arrange" ? (
                <ArrangeResult
                  key={selectedOption.id}
                  projectId={projectId}
                  run={run}
                  item={selectedOption}
                  index={index}
                  language={language}
                  openAdoption={openAdoption}
                  startAgain={startAgain}
                  onCounts={reportCounts}
                />
              ) : supportsAdoption(run.tool) ? (
                <AdoptOption
                  key={"adoption-" + selectedOption.id}
                  projectId={projectId}
                  run={run}
                  item={selectedOption}
                  title={readTitle(selectedOption, t("assist:options"))}
                  original={
                    (selectedOption.content.nodes as
                      AdoptionNode[] | undefined) ?? []
                  }
                  figureCard={
                    run.tool === "enrich_cast"
                      ? (selectedOption.content as Schema["FigureContent"])
                          .cards?.[0]
                      : undefined
                  }
                  figureTies={
                    run.tool === "enrich_cast"
                      ? (selectedOption.content as Schema["FigureContent"]).ties
                      : undefined
                  }
                  index={index}
                  language={language}
                  openAdoption={openAdoption}
                  reasons={
                    <section>
                      {run.tool === "enrich_cast" && (
                        <Figure
                          figure={
                            selectedOption.content as Schema["FigureContent"]
                          }
                          language={language}
                        />
                      )}
                      <Reasons
                        option={selectedOption.content as Option}
                        language={language}
                        heading={false}
                      />
                    </section>
                  }
                  readOnly={
                    <OptionDetails
                      option={selectedOption.content as Option}
                      language={language}
                    />
                  }
                />
              ) : (
                <OptionDetails
                  option={selectedOption.content as Option}
                  language={language}
                />
              )}
              {run.tool !== "arrange" && !supportsAdoption(run.tool) && (
                <ItemControls
                  key={selectedOption.id}
                  projectId={projectId}
                  item={selectedOption}
                  title={readTitle(selectedOption, t("assist:options"))}
                />
              )}
            </>
          )}
        </section>
      )}
    </>
  );
}
