import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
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
import { outlineKeys } from "../outline/keys";
import { writeOutlineSelection } from "../outline/selection";
import type { OutlineSelection } from "../outline/selection";
import type { NodeIndex } from "./adoption-data";
import styles from "./Help.module.css";

type Finding = Partial<components["schemas"]["FindingContent"]>;
const ruleChecks = new Set([
  "logic",
  "setting",
  "knowledge",
  "motive",
  "providence",
]);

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
  findingId,
  runId,
  projectId,
  index,
  language,
}: {
  finding: Finding;
  findingId: string;
  runId: string;
  projectId: string;
  index: NodeIndex;
  language: string;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const [, setParams] = useSearchParams();
  const [dialog, setDialog] = useState<"gap" | "rule">();
  const [text, setText] = useState("");
  const [error, setError] = useState<ApiError>();
  const [saved, setSaved] = useState<"gap" | "rule">();
  const place = findingPlace(finding, index);
  const problem = finding.problem ?? "";
  const limit = dialog === "gap" ? 200 : 500;

  function open(target: "gap" | "rule") {
    const initial = target === "gap" ? problem : finding.suggestion || problem;
    setText(
      Array.from(initial)
        .slice(0, target === "gap" ? 200 : 500)
        .join(""),
    );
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
    setError(undefined);
    try {
      if (dialog === "gap" && place) {
        await api.POST("/api/projects/{project_id}/outline/nodes", {
          params: { path: { project_id: projectId } },
          body: {
            ...place.placement,
            title: text.trim(),
            body: problem || null,
            state: "open",
            pinned: false,
            unplaced: false,
          },
        });
        await cache.invalidateQueries({ queryKey: outlineKeys.all(projectId) });
      } else if (dialog === "rule") {
        const check =
          finding.check && ruleChecks.has(finding.check)
            ? (finding.check as components["schemas"]["ReviewCheck"])
            : null;
        await api.POST("/api/projects/{project_id}/rules", {
          params: { path: { project_id: projectId } },
          body: { text: text.trim(), applies_to: check },
        });
        await cache.invalidateQueries({
          queryKey: keys.projectData(projectId, "rules"),
        });
      } else {
        return false as const;
      }
      setSaved(dialog);
      setDialog(undefined);
    } catch (failure) {
      setError(
        failure instanceof ApiError
          ? failure
          : new ApiError(0, "unexpected", t("errors:writeOutcomeUnknown")),
      );
      return false as const;
    }
  }

  return (
    <>
      <div className={styles.links}>
        <QuietAction disabled={!place} onClick={() => open("gap")}>
          {t("assist:makeFindingGap")}
        </QuietAction>
        <QuietAction disabled={!place} onClick={follow}>
          {t("assist:followFinding")}
        </QuietAction>
        <QuietAction onClick={() => open("rule")}>
          {t("assist:findingRule")}
        </QuietAction>
      </div>
      {!place && (
        <p className={styles.metadata}>{t("assist:findingPlaceMissing")}</p>
      )}
      {saved && (
        <Notice tone="success">
          {saved === "gap"
            ? t("assist:findingGapSaved")
            : t("assist:findingRuleSaved")}
        </Notice>
      )}
      {dialog && (
        <ConfirmDialog
          open
          title={
            dialog === "gap"
              ? t("assist:makeFindingGap")
              : t("assist:findingRule")
          }
          confirmLabel={t("patterns:save")}
          confirmDisabled={
            !text.trim() ||
            Array.from(text).length > limit ||
            (dialog === "gap" && !place) ||
            error?.status === 0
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
                onChange={setText}
                limit={limit}
                rows={2}
              />
            )}
          />
          {error && <Notice tone="warning">{error.message}</Notice>}
        </ConfirmDialog>
      )}
    </>
  );
}
