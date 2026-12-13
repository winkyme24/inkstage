import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";
import { ApiError } from "../../api/errors";
import { keys } from "../../api/keys";
import type { components } from "../../api/schema";
import { QuietAction } from "../../shared/Actions";
import { ConfirmDialog } from "../../shared/Dialog";
import { Field, GrowingTextarea } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { useSignedInUser } from "../../shell/user-context";
import { outlineKeys } from "../outline/keys";
import { writeOutlineSelection } from "../outline/selection";
import type { OutlineSelection } from "../outline/selection";
import type { NodeIndex } from "./adoption-data";
import { patchItem } from "./ItemControls";
import { runKeys } from "./keys";
import type { Item } from "./queries";
import { useHelpDraft } from "./useHelpDraft";
import styles from "./Help.module.css";

type Finding = Partial<components["schemas"]["FindingContent"]>;

export function findingPlace(finding: Finding, index: NodeIndex) {
  const nodes = (finding.node_ids ?? []).flatMap((id) => {
    const node = index.get(id);
    return node?.position != null ? [node] : [];
  });
  const first = nodes[0];
  const second = nodes[1];
  if (!first) return;
  if (
    second &&
    first.parent_id === second.parent_id &&
    first.id !== second.id
  ) {
    const [start, end] =
      (first.position ?? 0) < (second.position ?? 0)
        ? [first, second]
        : [second, first];
    return {
      title: start.title,
      placement: { parent_id: start.parent_id, after_id: start.id },
      follow: {
        kind: "span",
        parentId: start.parent_id,
        afterId: start.id,
        beforeId: end.id,
      } satisfies OutlineSelection,
    };
  }
  return {
    title: first.title,
    placement: { parent_id: first.parent_id, before_id: first.id },
    follow: { kind: "node", nodeId: first.id } satisfies OutlineSelection,
  };
}

export function FindingActions({
  finding,
  item,
  projectId,
  index,
  language,
}: {
  finding: Finding;
  item: Item;
  projectId: string;
  index: NodeIndex;
  language: string;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const account = useSignedInUser();
  const [, setParams] = useSearchParams();
  const [dialog, setDialog] = useState<"gap" | "rule">();
  const receipt = useRef<HTMLDivElement>(null);
  const focusReceipt = useRef(false);
  const [error, setError] = useState<ApiError>();
  const [saved, setSaved] = useState<Partial<Record<"gap" | "rule", boolean>>>(
    {},
  );
  const [resolving, setResolving] = useState(false);
  const [resolveError, setResolveError] = useState<string>();
  const findingId = item.id;
  const runId = item.run_id;
  const gapCreated = saved.gap || item.finding_gap_created;
  const ruleCreated = saved.rule || item.finding_rule_created;
  const place = findingPlace(finding, index);
  const problem = finding.problem ?? "";
  const limit = dialog === "gap" ? 200 : 500;
  const initialText = Array.from(
    dialog === "gap" ? problem : finding.suggestion || problem,
  )
    .slice(0, limit)
    .join("");
  const scope = {
    accountId: account.id,
    projectId,
    resource: "assist-finding",
  };
  const gapDraft = useHelpDraft<{ text: string }>(
    { ...scope, resourceId: findingId + ":gap" },
    problem,
  );
  const ruleDraft = useHelpDraft<{ text: string }>(
    { ...scope, resourceId: findingId + ":rule" },
    problem,
  );
  const draft = dialog === "gap" ? gapDraft : ruleDraft;
  const text = draft.fields.text ?? initialText;
  const created = dialog === "gap" ? gapCreated : ruleCreated;
  const refresh = () =>
    cache.invalidateQueries({
      queryKey: runKeys.detail(projectId, runId),
    });

  function open(target: "gap" | "rule") {
    focusReceipt.current = false;
    setError(undefined);
    setDialog(target);
  }

  function follow() {
    if (!place) return;
    setParams(
      (current) => {
        const next = writeOutlineSelection(current, place.follow);
        for (const key of ["run", "repeat", "adoption", "page"])
          next.delete(key);
        next.set("help", "start");
        next.set("tool", place.follow.kind === "span" ? "bridge" : "justify");
        next.set("findingRun", runId);
        next.set("finding", findingId);
        return next;
      },
      { preventScrollReset: true },
    );
  }

  async function save() {
    if (!dialog || created || (dialog === "gap" && !place))
      return false as const;
    const followup =
      dialog === "gap" && place
        ? { kind: "gap" as const, text, placement: place.placement }
        : { kind: "rule" as const, text };
    setError(undefined);
    try {
      draft.change({ text });
      await draft.save(async () => {
        const result = await patchItem(api, projectId, runId, findingId, {
          followup,
        });
        if (result.finding_followup_applied === false) {
          setSaved((previous) => ({ ...previous, [dialog]: true }));
          throw new ApiError(
            409,
            "assist.finding_already_recorded",
            t("assist:findingAlreadyRecorded"),
          );
        }
        if (
          !(dialog === "gap"
            ? result.finding_gap_created
            : result.finding_rule_created)
        )
          throw new ApiError(0, "unexpected", t("errors:writeOutcomeUnknown"));
      });
      setSaved((previous) => ({ ...previous, [dialog]: true }));
      focusReceipt.current = true;
      setDialog(undefined);
    } catch (failure) {
      setError(
        failure instanceof ApiError
          ? failure
          : new ApiError(0, "unexpected", t("errors:writeOutcomeUnknown")),
      );
      return false as const;
    } finally {
      void refresh();
      void cache.invalidateQueries({
        queryKey:
          dialog === "gap"
            ? outlineKeys.all(projectId)
            : keys.projectData(projectId, "rules"),
      });
    }
  }

  async function markResolved() {
    setResolving(true);
    setResolveError(undefined);
    try {
      await patchItem(api, projectId, runId, findingId, { state: "fixed" });
    } catch (failure) {
      setResolveError(
        failure instanceof ApiError
          ? failure.message
          : t("errors:writeOutcomeUnknown"),
      );
    } finally {
      await refresh();
      setResolving(false);
    }
  }

  return (
    <>
      <div className={styles.links}>
        <QuietAction
          disabled={(!place || gapCreated) && !gapDraft.changed}
          onClick={() => open("gap")}
        >
          {gapCreated && gapDraft.changed
            ? t("assist:editFindingGapDraft")
            : t("assist:makeFindingGap")}
        </QuietAction>
        <QuietAction disabled={!place} onClick={follow}>
          {t("assist:followFinding")}
        </QuietAction>
        <QuietAction
          disabled={ruleCreated && !ruleDraft.changed}
          onClick={() => open("rule")}
        >
          {ruleCreated && ruleDraft.changed
            ? t("assist:editFindingRuleDraft")
            : t("assist:findingRule")}
        </QuietAction>
      </div>
      {!place && (
        <p className={styles.metadata}>{t("assist:findingPlaceMissing")}</p>
      )}
      {(gapCreated || ruleCreated) && (
        <div ref={receipt} tabIndex={-1}>
          <Notice
            tone="success"
            action={
              item.state !== "fixed" && (
                <QuietAction
                  disabled={resolving}
                  onClick={() => void markResolved()}
                >
                  {t("assist:markFindingResolved")}
                </QuietAction>
              )
            }
          >
            {gapCreated && <p>{t("assist:findingGapSaved")}</p>}
            {ruleCreated && <p>{t("assist:findingRuleSaved")}</p>}
          </Notice>
        </div>
      )}
      {resolveError && <Notice tone="warning">{resolveError}</Notice>}
      {((gapDraft.retryRequired && !gapCreated) ||
        (ruleDraft.retryRequired && !ruleCreated)) && (
        <Notice tone="warning">{t("assist:findingOutcomeUnknown")}</Notice>
      )}
      {dialog && (
        <ConfirmDialog
          open
          restoreFocus={() =>
            focusReceipt.current ? receipt.current : undefined
          }
          title={
            dialog === "gap"
              ? t("assist:makeFindingGap")
              : t("assist:findingRule")
          }
          confirmLabel={t("patterns:save")}
          confirmDisabled={
            !draft.ready ||
            !text.trim() ||
            Array.from(text).length > limit ||
            (dialog === "gap" && !place) ||
            created
          }
          onOpenChange={(open) => {
            if (!open) setDialog(undefined);
          }}
          onConfirm={save}
        >
          {dialog === "gap" && place && (
            <p lang={language}>
              {place.follow.kind === "span"
                ? t("assist:after", { title: place.title })
                : t("assist:insertBefore", { title: place.title })}
            </p>
          )}
          <Field
            label={
              dialog === "gap"
                ? t("assist:draftNodeTitle")
                : t("assist:findingRuleText")
            }
            control={(props) => (
              <GrowingTextarea
                {...props}
                lang={language}
                value={text}
                disabled={!draft.ready}
                onChange={(text) => draft.change({ text })}
                limit={limit}
                rows={2}
              />
            )}
          />
          {error && <Notice tone="warning">{error.message}</Notice>}
          {created && draft.changed && !error && (
            <Notice tone="info">{t("assist:findingAlreadyRecorded")}</Notice>
          )}
          {draft.retryRequired && !created && (
            <Notice tone="warning">{t("assist:findingOutcomeUnknown")}</Notice>
          )}
          {!draft.stored && (
            <Notice tone="warning">{t("assist:storageFailed")}</Notice>
          )}
        </ConfirmDialog>
      )}
    </>
  );
}
