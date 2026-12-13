import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useActionFocus } from "../../shared/useActionFocus";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { QuietAction, QuietLink } from "../../shared/Actions";
import { Pagination } from "../../shared/Collection";
import { ConfirmDialog, Dialog } from "../../shared/Dialog";
import type { DraftStore } from "../../shared/draft-store";
import { Notice } from "../../shared/Notice";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "../../shared/RegionStates";
import { useApi } from "../../shell/api-context";
import { cacheConfirmedRecord } from "../../shared/record-cache";
import { SavedReceipt, useSavedReceipt } from "../../shared/SavedReceipt";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { RuleEditor, ruleScopeName } from "./RuleEditor";
import { visibleError } from "./editor-draft";
import { settingsKeys } from "./keys";
import {
  emptyRule,
  findRule,
  loadRules,
  newRuleId,
  pageSize,
  ruleFields,
  ruleResource,
  settingsPath,
} from "./settings-data";
import type { Rule } from "./settings-data";
import styles from "./Settings.module.css";

function RuleRow({
  rule,
  deleted,
  refresh,
  saved,
  restoreFocus,
}: {
  rule: Rule;
  deleted: boolean;
  refresh: () => void;
  saved: (changed: string) => void;
  restoreFocus: () => HTMLElement | undefined;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const { id, writing_language: language } = useProject();
  const [open, setOpen] = useState(false);
  const params = { path: { project_id: id, rule_id: rule.id } };
  const action = useMutation({
    mutationFn: async () => {
      if (deleted) {
        const { data } = await api.POST(
          "/api/projects/{project_id}/rules/{rule_id}/restore",
          {
            params,
          },
        );
        if (!data) throw new Error("Missing restored rule");
        return ruleFields(data);
      } else {
        await api.DELETE("/api/projects/{project_id}/rules/{rule_id}", {
          params,
        });
        return null;
      }
    },
    onSuccess(current) {
      cacheConfirmedRecord(cache, settingsKeys.detail(id, rule.id), current);
      setOpen(false);
      saved(rule.id);
    },
    onSettled: refresh,
  });
  const failure = visibleError(action.error);
  const time =
    deleted && "deleted_at" in rule && typeof rule.deleted_at === "string"
      ? new Intl.DateTimeFormat(i18n.resolvedLanguage ?? i18n.language, {
          dateStyle: "medium",
          timeStyle: "short",
        }).format(new Date(rule.deleted_at))
      : undefined;
  return (
    <li className={styles.ruleRow} data-rule-row={rule.id}>
      <p className={styles.ruleText} lang={language}>
        {rule.text}
      </p>
      <div className={styles.ruleFooter}>
        <span>
          {time
            ? t("project-settings:deletedAt", { time })
            : ruleScopeName(t, rule.applies_to)}
        </span>
        <div className={styles.actions}>
          {deleted ? (
            <QuietAction
              onClick={() => action.mutate()}
              disabled={action.isPending}
            >
              {t("project-settings:restore")}
            </QuietAction>
          ) : (
            <>
              <QuietLink to={settingsPath(id, rule.id)}>
                {t("project-settings:edit")}
              </QuietLink>
              <ConfirmDialog
                title={t("project-settings:deleteTitle")}
                open={open}
                onOpenChange={(next) => {
                  if (next) action.reset();
                  setOpen(next);
                }}
                busy={action.isPending}
                destructive
                confirmLabel={t("project-settings:delete")}
                restoreFocus={restoreFocus}
                trigger={
                  <QuietAction destructive>
                    {t("project-settings:delete")}
                  </QuietAction>
                }
                onConfirm={async () => {
                  try {
                    await action.mutateAsync();
                  } catch {
                    return false;
                  }
                }}
              >
                <Notice tone="warning">
                  {t("project-settings:deleteHelp")}
                </Notice>
                {failure && <Notice tone="warning">{failure.message}</Notice>}
              </ConfirmDialog>
            </>
          )}
        </div>
      </div>
      {deleted && failure && <Notice tone="warning">{failure.message}</Notice>}
    </li>
  );
}

function SelectedRule({
  ruleId,
  store,
  close,
  saved,
  refresh,
}: {
  ruleId: string;
  store: DraftStore;
  close: () => void;
  saved: (pendingRule?: string) => void;
  refresh: () => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const { id } = useProject();
  const { id: accountId } = useSignedInUser();
  const query = useQuery({
    queryKey: settingsKeys.detail(id, ruleId),
    queryFn: ({ signal }) => findRule(api, id, ruleId, signal),
    enabled: ruleId !== newRuleId,
    refetchOnMount: "always",
  });
  const hasDraft =
    store.list(accountId, {
      accountId,
      projectId: id,
      resource: ruleResource,
      resourceId: ruleId,
    }).length > 0;
  const initial =
    ruleId === newRuleId
      ? emptyRule
      : (query.data ??
        (query.data === null && hasDraft ? emptyRule : undefined));
  if (initial) {
    return (
      <RuleEditor
        key={query.data === null ? "missing" : "available"}
        ruleId={ruleId}
        initial={initial}
        missing={query.data === null}
        store={store}
        close={close}
        saved={saved}
        refresh={refresh}
      />
    );
  }
  const failure = visibleError(query.error);
  return (
    <Dialog
      title={t("project-settings:ruleTitle")}
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      {failure ? (
        <ErrorState
          heading="h3"
          message={failure.message}
          retry={() => void query.refetch()}
        />
      ) : query.data === null ? (
        <Notice tone="warning">{t("project-settings:ruleGone")}</Notice>
      ) : (
        <LoadingState />
      )}
    </Dialog>
  );
}

export function Rules({ store }: { store: DraftStore | undefined }) {
  const { t } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const { id } = useProject();
  const navigate = useNavigate();
  const { rule } = useParams();
  const [filter] = useSearchParams();
  const deleted = filter.get("view") === "deleted";
  const [activeOffset, setActiveOffset] = useState(0);
  const [deletedOffset, setDeletedOffset] = useState(0);
  const offset = deleted ? deletedOffset : activeOffset;
  const setOffset = deleted ? setDeletedOffset : setActiveOffset;
  const receipt = useSavedReceipt();
  const section = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const actionFocus = useActionFocus();
  const base = settingsPath(id);
  const query = useQuery({
    queryKey: deleted
      ? settingsKeys.trash(id, offset)
      : settingsKeys.list(id, offset),
    queryFn: ({ signal }) => loadRules(api, id, offset, deleted, signal),
  });
  const failure = visibleError(query.error);
  useEffect(() => {
    if (!query.isFetching && query.data?.length === 0 && offset > 0)
      setOffset(offset - pageSize);
  }, [offset, query.data, query.isFetching, setOffset]);
  const rows = query.data?.slice(0, pageSize) ?? [];
  function refresh() {
    void cache.invalidateQueries({ queryKey: settingsKeys.rules(id) });
    void cache.invalidateQueries({ queryKey: settingsKeys.deleted(id) });
  }
  return (
    <section ref={section}>
      <div className={styles.rulesHeading}>
        <h2 className={styles.sectionTitle} ref={heading} tabIndex={-1}>
          {deleted
            ? t("project-settings:deletedRules")
            : t("project-settings:rules")}
        </h2>
        <div className={styles.actions}>
          <SavedReceipt revision={receipt.revision} />
          <QuietLink
            onClick={receipt.clear}
            to={deleted ? base : `${base}?view=deleted`}
          >
            {deleted
              ? t("project-settings:backToRules")
              : t("project-settings:deletedRules")}
          </QuietLink>
          {!deleted && (
            <Link
              className={styles.outlined}
              onClick={receipt.clear}
              to={settingsPath(id, newRuleId)}
            >
              <span aria-hidden="true">＋ </span>
              {t("project-settings:addRule")}
            </Link>
          )}
        </div>
      </div>
      {failure && !query.data ? (
        <ErrorState
          heading="h3"
          message={failure.message}
          retry={() => void query.refetch()}
        />
      ) : !query.data ? (
        <LoadingState />
      ) : rows.length ? (
        <ul className={styles.rulesList} role="list">
          {rows.map((entry) => (
            <RuleRow
              key={entry.id}
              rule={entry}
              deleted={deleted}
              refresh={refresh}
              saved={(changed) => {
                const current = rows.findIndex(({ id }) => id === changed);
                const next = rows[current + 1] ?? rows[current - 1];
                const moveFocus = deleted
                  ? actionFocus.request
                  : actionFocus.afterDialog;
                moveFocus(
                  () =>
                    section.current?.querySelector<HTMLElement>(
                      `[data-rule-row="${next?.id}"] :is(a[href], button:enabled)`,
                    ) ?? heading.current,
                );
                receipt.saved();
              }}
              restoreFocus={actionFocus.restoreFocus}
            />
          ))}
        </ul>
      ) : (
        <EmptyState
          heading="h3"
          title={
            deleted
              ? t("project-settings:trashEmpty")
              : t("project-settings:rulesEmpty")
          }
          description={
            deleted
              ? t("project-settings:trashEmptyHelp")
              : t("project-settings:rulesEmptyHelp")
          }
        />
      )}
      {query.data && (offset > 0 || query.data.length > pageSize) && (
        <Pagination
          page={offset / pageSize + 1}
          onPrevious={
            offset > 0 ? () => setOffset(offset - pageSize) : undefined
          }
          onNext={
            query.data.length > pageSize
              ? () => setOffset(offset + pageSize)
              : undefined
          }
        />
      )}
      {rule && !deleted && store && (
        <SelectedRule
          key={rule}
          ruleId={rule}
          store={store}
          refresh={refresh}
          close={() => void navigate(base, { replace: true })}
          saved={(pendingRule) => {
            receipt.saved();
            void navigate(settingsPath(id, pendingRule), { replace: true });
          }}
        />
      )}
    </section>
  );
}
