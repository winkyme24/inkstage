import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { Pagination } from "../../shared/Collection";
import { ConfirmDialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "../../shared/RegionStates";
import { useApi } from "../../shell/api-context";
import { refreshAdoption } from "./adoption-data";
import type {
  AdoptionEntry,
  NodeIndex,
  UndoPreview,
  UndoReport,
} from "./adoption-data";
import { adoptionKeys } from "./keys";
import styles from "./Adoption.module.css";
import helpStyles from "./Help.module.css";

const pageSize = 30;

export function Adoptions({
  projectId,
  selected,
  index,
  language,
  open,
  back,
}: {
  projectId: string;
  selected: string | null;
  index: NodeIndex;
  language: string;
  open: (id?: string) => void;
  back: () => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const [page, setPage] = useState(1);
  const offset = (page - 1) * pageSize;
  const history = useQuery({
    queryKey: adoptionKeys.history(projectId, offset),
    retry: false,
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects/{project_id}/assist/adoptions", {
          params: {
            path: { project_id: projectId },
            query: { offset, limit: pageSize + 1 },
          },
          signal,
        })
      ).data ?? [],
  });
  const rows = history.data?.slice(0, pageSize) ?? [];
  const date = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: "medium",
    timeStyle: "short",
  });
  return (
    <section className={helpStyles.surface} aria-labelledby="assist-heading">
      <header className={helpStyles.header}>
        <h1 id="assist-heading" tabIndex={-1}>
          {t("assist:adoptionHistory")}
        </h1>
        <QuietAction onClick={back}>{t("assist:backToHelp")}</QuietAction>
      </header>
      {selected && !rows.some(({ id }) => id === selected) && (
        <AdoptionReview
          key={selected}
          id={selected}
          projectId={projectId}
          index={index}
          language={language}
          open={open}
        />
      )}
      {history.isPending ? (
        <LoadingState />
      ) : history.error ? (
        <ErrorState
          message={history.error.message}
          retry={() => void history.refetch()}
        />
      ) : rows.length ? (
        <>
          <ul className={styles.history}>
            {rows.map((entry) => (
              <li key={entry.id}>
                <button
                  className={styles.historyTitle}
                  type="button"
                  aria-expanded={selected === entry.id}
                  onClick={() =>
                    open(selected === entry.id ? undefined : entry.id)
                  }
                >
                  <span aria-hidden="true">
                    {selected === entry.id ? "−" : "+"}
                  </span>
                  <strong>{t(`common:codes.ToolCode.${entry.tool}`)}</strong>
                  <time dateTime={entry.created_at}>
                    {date.format(new Date(entry.created_at))}
                  </time>
                  <Counts entry={entry} />
                  {entry.undone_at && <span>{t("assist:adoptionUndone")}</span>}
                </button>
                {selected === entry.id && (
                  <AdoptionReview
                    id={entry.id}
                    projectId={projectId}
                    index={index}
                    language={language}
                    open={open}
                  />
                )}
              </li>
            ))}
          </ul>
          {(page > 1 || history.data.length > pageSize) && (
            <Pagination
              page={page}
              onPrevious={
                page > 1
                  ? () => {
                      open();
                      setPage(page - 1);
                    }
                  : undefined
              }
              onNext={
                history.data.length > pageSize
                  ? () => {
                      open();
                      setPage(page + 1);
                    }
                  : undefined
              }
            />
          )}
        </>
      ) : (
        <EmptyState
          title={t("assist:noAdoptions")}
          description={t("assist:noAdoptionsHelp")}
        />
      )}
    </section>
  );
}

function Counts({ entry }: { entry: AdoptionEntry }) {
  const { t } = useTranslation();
  const labels = [
    entry.nodes_created &&
      t("assist:adoptedNodes", { count: entry.nodes_created }),
    entry.cards_created &&
      t("assist:adoptedCards", { count: entry.cards_created }),
    entry.pieces_placed &&
      t("assist:adoptedPieces", { count: entry.pieces_placed }),
    entry.gap_replaced && t("assist:adoptedGap"),
    entry.anchor_fixed && t("assist:adoptedFixed"),
  ];
  return <span>{labels.filter(Boolean).join(" · ")}</span>;
}

function AdoptionReview({
  id,
  projectId,
  index,
  language,
  open,
}: {
  id: string;
  projectId: string;
  index: NodeIndex;
  language: string;
  open: (id?: string) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const path = { project_id: projectId, adoption_id: id };
  const detail = useQuery({
    queryKey: adoptionKeys.detail(projectId, id),
    retry: false,
    staleTime: 0,
    refetchOnWindowFocus: false,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET(
        "/api/projects/{project_id}/assist/adoptions/{adoption_id}",
        {
          params: { path },
          signal,
        },
      );
      if (!data) throw new Error("Missing adoption");
      return data;
    },
  });
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState<ApiError>();
  const [report, setReport] = useState<UndoReport>();
  const [before, setBefore] = useState(index);
  const preview = detail.data?.preview;
  const kept =
    preview?.effects.some(({ status }) => status === "changed") ?? false;
  const results = report ?? detail.data?.report;
  const later = preview?.effects.find(
    ({ replacing_adoption_id }) => replacing_adoption_id,
  )?.replacing_adoption_id;
  const names = detail.data?.effects.names;
  const reportFocus = useRef<HTMLDivElement>(null);
  const completed = Boolean(results);
  useEffect(() => {
    if (completed) reportFocus.current?.focus();
  }, [completed]);
  const losesGap = Boolean(
    later && (preview?.gap === "kept" || preview?.gap === "gone"),
  );
  const gapId = detail.data?.effects.gap_replaced?.node_id;
  const gapTitle = gapId
    ? (index.get(gapId)?.title ?? names?.[gapId])
    : undefined;
  const label = kept ? t("assist:undoRest") : t("assist:undoAdoption");
  const confirmLabel = later ? t("assist:undoAnyway") : label;
  const conflict = error?.code === "assist.adoption_edited";

  async function undo() {
    if (!preview || detail.isFetching || detail.isError) return false as const;
    setBefore(index);
    try {
      const { data } = await api.POST(
        "/api/projects/{project_id}/assist/adoptions/{adoption_id}/undo",
        {
          params: { path },
          body: { keep_edited: kept },
        },
      );
      if (!data)
        throw new ApiError(0, "unexpected", t("errors:writeOutcomeUnknown"));
      setReport(data);
      setConfirm(false);
      void refreshAdoption(cache, projectId);
    } catch (failure) {
      if (failure instanceof DOMException && failure.name === "AbortError")
        return false as const;
      setError(
        failure instanceof ApiError
          ? failure
          : new ApiError(0, "unexpected", t("errors:writeOutcomeUnknown")),
      );
      const refreshed = await detail.refetch();
      if (refreshed.data?.report) {
        setError(undefined);
        setReport(refreshed.data.report);
        setConfirm(false);
        void refreshAdoption(cache, projectId);
      }
      return false as const;
    }
  }

  function openConfirmation() {
    setError(undefined);
    setConfirm(true);
    void detail.refetch();
  }

  if (detail.isPending || (detail.isFetching && !confirm && !results))
    return <LoadingState />;
  if (detail.error && !detail.data)
    return (
      <ErrorState
        message={detail.error.message}
        retry={() => void detail.refetch()}
      />
    );
  return (
    <div className={styles.review}>
      {results ? (
        <>
          <div tabIndex={-1} ref={reportFocus}>
            <Notice tone="success">{t("assist:adoptionUndone")}</Notice>
          </div>
          <UndoEffects
            result={results}
            index={index}
            before={before}
            language={language}
            names={names}
            gapId={detail.data?.effects.gap_replaced?.node_id}
          />
        </>
      ) : (
        preview && (
          <>
            <Notice>{t("assist:undoPreviewHelp")}</Notice>
            <UndoEffects
              result={preview}
              index={index}
              before={before}
              language={language}
              names={names}
              gapId={detail.data?.effects.gap_replaced?.node_id}
            />
            <div className={styles.actions}>
              <QuietAction onClick={() => open()}>
                {t("patterns:cancel")}
              </QuietAction>
              {later ? (
                <>
                  <QuietAction
                    disabled={detail.isError}
                    onClick={openConfirmation}
                  >
                    {confirmLabel}
                  </QuietAction>
                  <PrimaryAction onClick={() => open(later)}>
                    {t("assist:undoOpenLater")}
                  </PrimaryAction>
                </>
              ) : (
                <PrimaryAction
                  disabled={detail.isError}
                  onClick={openConfirmation}
                >
                  {label}
                </PrimaryAction>
              )}
            </div>
          </>
        )
      )}
      {confirm && (
        <ConfirmDialog
          open
          title={
            kept && !later
              ? t("assist:confirmUndoRest")
              : t("assist:confirmUndo")
          }
          confirmLabel={confirmLabel}
          onOpenChange={setConfirm}
          restoreFocus={() => reportFocus.current}
          onConfirm={undo}
          busy={detail.isFetching}
          confirmDisabled={!preview || detail.isError || completed}
        >
          {error && <Notice tone="warning">{error.message}</Notice>}
          {detail.error && (
            <ErrorState
              message={detail.error.message}
              retry={() => void detail.refetch()}
            />
          )}
          {preview && conflict ? (
            <UndoEffects
              result={preview}
              index={index}
              before={before}
              language={language}
              names={names}
              gapId={detail.data?.effects.gap_replaced?.node_id}
            />
          ) : preview ? (
            <UndoConfirmation
              preview={preview}
              index={index}
              names={names}
              language={language}
              later={Boolean(later)}
              losesGap={losesGap}
              gapTitle={gapTitle}
            />
          ) : (
            <p>{t("assist:undoNoPreview")}</p>
          )}
        </ConfirmDialog>
      )}
    </div>
  );
}

function UndoConfirmation({
  preview,
  index,
  names,
  language,
  later,
  losesGap,
  gapTitle,
}: {
  preview: UndoPreview;
  index: NodeIndex;
  names?: Record<string, string>;
  language: string;
  later: boolean;
  losesGap: boolean;
  gapTitle?: string;
}) {
  const { t } = useTranslation();
  const kept = preview.effects.filter(
    ({ status, kind }) =>
      status === "changed" && kind !== "anchor" && kind !== "gap",
  );
  const removed = preview.effects.filter(
    ({ status, kind }) =>
      status === "untouched" && (kind === "node" || kind === "card"),
  ).length;
  const noRemovalOrGap = losesGap && removed === 0;
  const warning = noRemovalOrGap
    ? gapTitle
      ? t("assist:undoOnceNoGap", { title: gapTitle })
      : t("assist:undoOnceNoNamedGap")
    : losesGap
      ? t("assist:undoOnceGapStays")
      : later || kept.length === 0
        ? t("assist:undoOnce")
        : t("assist:undoKeptHelp");
  return (
    <>
      <Notice tone="warning">{warning}</Notice>
      {kept.length > 0 && (
        <ul className={styles.keptNodes}>
          {kept.map(({ id, reason }) => (
            <li key={id} lang={language}>
              {(id && (index.get(id)?.title ?? names?.[id])) ||
                t("assist:unknownEffect")}
              {" · "}
              {reason && effectReason(reason, t)}
            </li>
          ))}
        </ul>
      )}
      {!noRemovalOrGap && (
        <p>{t("assist:undoWillRemove", { count: removed })}</p>
      )}
      {!losesGap && preview.gap === "kept" && <p>{t("assist:undoGapStays")}</p>}
    </>
  );
}

function UndoEffects({
  result,
  index,
  before,
  language,
  names,
  gapId,
}: {
  result: UndoPreview | UndoReport;
  index: NodeIndex;
  before: NodeIndex;
  language: string;
  names?: Record<string, string>;
  gapId?: string;
}) {
  const { t } = useTranslation();
  const report = "kept" in result;
  const titles = new Map([
    ...Object.entries(names ?? {}),
    ...[...before, ...index].map(([id, node]) => [id, node.title] as const),
  ]);
  for (const node of [...before.values(), ...index.values()]) {
    for (const card of node.entities ?? [])
      if (!("missing" in card)) titles.set(card.id, card.name);
  }
  const name = (id: string | null | undefined) =>
    (id && titles.get(id)) || t("assist:unknownEffect");
  const resolve = (status: "untouched" | "changed" | "gone") =>
    report
      ? []
      : result.effects.filter(
          (effect) =>
            effect.status === status &&
            effect.kind !== "anchor" &&
            effect.kind !== "gap",
        );
  const removed = report
    ? [...result.removed_node_ids, ...result.removed_entity_ids]
    : resolve("untouched")
        .filter(({ kind }) => kind !== "piece")
        .map(({ id }) => id);
  const moved = report
    ? result.unplaced_node_ids
    : resolve("untouched")
        .filter(({ kind }) => kind === "piece")
        .map(({ id }) => id);
  const kept = (report ? result.kept : resolve("changed")).filter(
    ({ kind }) => kind !== "anchor" && kind !== "gap",
  );
  const gone = resolve("gone");
  const later =
    !report &&
    result.effects.some(({ replacing_adoption_id }) => replacing_adoption_id);
  const gapStillFilled =
    result.gap === "kept" &&
    !report &&
    result.effects.some(
      ({ kind, status }) => kind === "gap" && status === "untouched",
    );
  const destination = result.gap_destination;
  const gapLabel = (gapId && titles.get(gapId)) || t("assist:originalGap");
  return (
    <div className={styles.effects}>
      <div className={styles.columns}>
        <section>
          <h3 className={styles.heading}>
            {report
              ? t("assist:undoRemoved", { count: removed.length })
              : t("assist:undoWillRemove", { count: removed.length })}
          </h3>
          {removed.length > 0 && (
            <ul>
              {removed.map((id, i) => (
                <li key={id ?? i} lang={language}>
                  {name(id)}
                </li>
              ))}
            </ul>
          )}
          {moved.length > 0 && (
            <>
              <h4>
                {report
                  ? t("assist:undoUnplaced")
                  : t("assist:undoWillUnplace")}
              </h4>
              <ul>
                {moved.map((id, i) => (
                  <li key={id ?? i}>{name(id)}</li>
                ))}
              </ul>
            </>
          )}
        </section>
        <section>
          <h3 className={styles.heading}>
            {report
              ? t("assist:undoKept", { count: kept.length })
              : t("assist:undoWillKeep", { count: kept.length })}
          </h3>
          {kept.length > 0 && (
            <ul>
              {kept.map(({ id, reason }, i) => (
                <li key={id ?? i}>
                  <span lang={language}>{name(id)}</span>
                  {reason && <p>{effectReason(reason, t)}</p>}
                </li>
              ))}
            </ul>
          )}
          {gone.length > 0 && (
            <p>
              {t("assist:undoAlreadyGone", {
                names: gone.map(({ id }) => name(id)).join(" · "),
              })}
            </p>
          )}
        </section>
      </div>
      {result.anchor && (
        <section>
          <h3 className={styles.heading}>{t("assist:undoAnchor")}</h3>
          <p>
            {result.anchor === "restored"
              ? report
                ? t("assist:undoAnchorWasRestored")
                : t("assist:undoAnchorRestored")
              : result.anchor === "shared"
                ? t("assist:undoAnchorShared")
                : result.anchor === "kept"
                  ? t("assist:undoAnchorUnchanged")
                  : t("assist:undoAnchorGone")}
          </p>
        </section>
      )}
      {result.gap && (
        <section>
          <h3 className={styles.heading}>{t("assist:originalGap")}</h3>
          <p>
            {result.gap === "kept"
              ? report && gapId && !index.has(gapId)
                ? t("assist:undoGapDidNotReturn", { title: gapLabel })
                : gapStillFilled
                  ? t("assist:undoGapFilled", { title: gapLabel })
                  : t("assist:undoGapKept", { title: gapLabel })
              : result.gap === "gone"
                ? t("assist:undoGapGone", { title: gapLabel })
                : result.gap === "restored_elsewhere"
                  ? report
                    ? t("assist:undoGapWasElsewhere", { title: gapLabel })
                    : t("assist:undoGapElsewhere", { title: gapLabel })
                  : report
                    ? t("assist:undoGapWasRestored", { title: gapLabel })
                    : t("assist:undoGapRestored", { title: gapLabel })}
          </p>
          {destination && (
            <p>
              {destination.unplaced
                ? report
                  ? t("assist:undoGapWasUnplaced")
                  : t("assist:undoGapUnplaced")
                : [
                    destination.parent_id
                      ? t("assist:insertUnder", {
                          title: name(destination.parent_id),
                        })
                      : t("assist:topLevel"),
                    destination.after_id
                      ? t("assist:after", { title: name(destination.after_id) })
                      : "",
                    destination.before_id
                      ? t("assist:undoBefore", {
                          title: name(destination.before_id),
                        })
                      : "",
                  ]
                    .filter(Boolean)
                    .join(" · ")}
            </p>
          )}
        </section>
      )}
      {!!result.unplaced_elsewhere_node_ids?.length && (
        <p>
          {t("assist:undoUnplacedElsewhere", {
            names: result.unplaced_elsewhere_node_ids.map(name).join(" · "),
          })}
        </p>
      )}
      {later && <Notice>{t("assist:undoLaterFirst")}</Notice>}
    </div>
  );
}

function effectReason(
  reason: NonNullable<UndoPreview["effects"][number]["reason"]>,
  t: ReturnType<typeof useTranslation>["t"],
) {
  switch (reason) {
    case "edited":
      return t("assist:undoReasonEdited");
    case "moved":
      return t("assist:undoReasonMoved");
    case "has_children":
      return t("assist:undoReasonChildren");
    case "referenced":
      return t("assist:undoReasonReferenced");
    case "replaced":
      return t("assist:undoReasonReplaced");
  }
}
