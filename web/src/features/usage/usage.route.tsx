import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { generatePath, useNavigate, useParams } from "react-router";
import { useTranslation } from "react-i18next";
import type { components } from "../../api/schema";
import { DataTable, Pagination } from "../../shared/Collection";
import { CollapsibleSection } from "../../shared/Fields";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "../../shared/RegionStates";
import { AccountPage } from "../../shared/ScreenLayout";
import { PricingBasis } from "../../shared/PricingBasis";
import { useApi } from "../../shell/api-context";
import { registerNavigation } from "../../shell/navigation";
import { registerShellRoute } from "../../shell/routes";
import { ActionDetails } from "./ActionDetails";
import { usageKeys } from "./keys";
import { UsageCost } from "./UsageCost";
import { UsageMonth } from "./UsageMonth";
import styles from "./Usage.module.css";

const listPath = "/me/usage";
const route = "/me/usage/:actionId?";
const pageSize = 25;

registerNavigation({
  id: "usage",
  area: "account",
  route: listPath,
  labelKey: "usage:title",
  order: 30,
});
registerShellRoute({ path: route, Component: UsageScreen });

function MonthlyTables({
  summary,
}: {
  summary: components["schemas"]["MonthlyUsage"];
}) {
  const { t, i18n } = useTranslation();
  const chinese = i18n.resolvedLanguage === "zh-CN";
  return (
    <div className={styles.tables}>
      <DataTable
        caption={t("usage:byKey")}
        captionStyle="section"
        rowHeaderWeight="normal"
        verticalAlign="middle"
        empty={t("usage:noUsageForMonth")}
        rows={summary.credentials}
        rowId={(row) => row.credential_id}
        columns={[
          {
            id: "key",
            label: t("usage:key"),
            kind: "rowHeader",
            widthPercent: chinese ? 25 : 28,
            cell: (row) => row.label,
          },
          {
            id: "cost",
            label: t("usage:monthCost"),
            cell: (row) => <UsageCost totals={row} />,
          },
        ]}
      />
      <DataTable
        caption={t("usage:byModel")}
        captionStyle="section"
        rowHeaderWeight="normal"
        verticalAlign="middle"
        empty={t("usage:noUsageForMonth")}
        rows={summary.models}
        rowId={(row) => JSON.stringify([row.provider, row.model])}
        columns={[
          {
            id: "model",
            label: t("usage:model"),
            kind: "rowHeader",
            widthPercent: 56,
            cell: (row) => (
              <>
                {t(`common:codes.Provider.${row.provider}`)} · <wbr />
                <span className={styles.modelIdentifier}>{row.model}</span>
              </>
            ),
          },
          {
            id: "cost",
            label: t("usage:monthCost"),
            cell: (row) => <UsageCost totals={row} />,
          },
        ]}
      />
    </div>
  );
}

function ActionHistory() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const navigate = useNavigate();
  const { actionId } = useParams();
  const [page, setPage] = useState(1);
  const offset = (page - 1) * pageSize;
  const query = useQuery({
    queryKey: usageKeys.actions(offset),
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/me/usage/actions", {
          params: { query: { offset, limit: pageSize + 1 } },
          signal,
        })
      ).data,
    placeholderData: keepPreviousData,
  });
  const rows = query.data?.slice(0, pageSize);
  const hasNext = (query.data?.length ?? 0) > pageSize;
  const date = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: "medium",
    timeStyle: "short",
  });

  function select(id?: string) {
    void navigate(id ? generatePath(route, { actionId: id }) : listPath, {
      preventScrollReset: true,
    });
  }

  function turn(next: number) {
    if (query.isPlaceholderData) return;
    if (actionId) select();
    setPage(next);
  }

  function actionName(type: string) {
    if (type === "playground") return t("usage:playground");
    if (type.startsWith("assist.")) {
      const tool = type.slice("assist.".length);
      if (i18n.exists(`common:codes.ToolCode.${tool}`))
        return t(`common:codes.ToolCode.${tool}`);
    }
    return t("usage:otherAction");
  }

  return (
    <section aria-labelledby="usage-actions" className={styles.history}>
      <div className={styles.historyHeading}>
        <h2 className={styles.historyTitle} id="usage-actions">
          {t("usage:actions")}
        </h2>
        <span>{t("usage:allMonths")}</span>
        <span>{t("usage:localTime")}</span>
      </div>
      {actionId &&
        (query.error || rows?.every((action) => action.id !== actionId)) && (
          <CollapsibleSection
            title={t("usage:selectedAction")}
            emphasis
            open
            onOpenChange={() => select()}
          >
            <ActionDetails actionId={actionId} />
          </CollapsibleSection>
        )}
      {query.error ? (
        <ErrorState
          heading="h3"
          message={query.error.message}
          retry={() => void query.refetch()}
        />
      ) : !rows ? (
        <LoadingState />
      ) : rows.length ? (
        <ul
          className={styles.actions}
          role="list"
          aria-busy={query.isPlaceholderData || undefined}
        >
          {rows.map((action) => {
            const selected = action.id === actionId;
            return (
              <li key={action.id}>
                <CollapsibleSection
                  title={date.format(new Date(action.created_at))}
                  emphasis
                  summary={
                    <span className={styles.actionFacts}>
                      <span>{actionName(action.type)}</span>
                      <span>
                        {t(`common:codes.ActionStatus.${action.status}`)}
                      </span>
                      <span className={styles.actionCost}>
                        <UsageCost totals={action} />
                      </span>
                    </span>
                  }
                  open={selected}
                  onOpenChange={(open) => select(open ? action.id : undefined)}
                >
                  {selected && <ActionDetails actionId={action.id} />}
                </CollapsibleSection>
              </li>
            );
          })}
        </ul>
      ) : (
        <EmptyState
          heading="h3"
          title={t("usage:noActions")}
          description={t("usage:noActionsHelp")}
        />
      )}
      {(page > 1 || hasNext) && (
        <Pagination
          page={page}
          onPrevious={page > 1 ? () => turn(page - 1) : undefined}
          onNext={hasNext ? () => turn(page + 1) : undefined}
        />
      )}
    </section>
  );
}

function UsageScreen() {
  const { t } = useTranslation();
  const api = useApi();
  const [month, setMonth] = useState(() =>
    new Date().toISOString().slice(0, 7),
  );
  const summary = useQuery({
    queryKey: usageKeys.summary(month),
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/me/usage/summary", {
          params: { query: { month } },
          signal,
        })
      ).data,
  });

  return (
    <AccountPage
      title={t("usage:title")}
      actions={
        <div className={styles.monthHeader}>
          <UsageMonth value={month} onChange={setMonth} />
          {summary.data && !summary.error && (
            <output className={styles.monthTotal}>
              {t("usage:monthTotal")} <UsageCost totals={summary.data} />
            </output>
          )}
        </div>
      }
    >
      <PricingBasis />
      {summary.error ? (
        <ErrorState
          heading="h2"
          message={summary.error.message}
          retry={() => void summary.refetch()}
        />
      ) : summary.data ? (
        <MonthlyTables summary={summary.data} />
      ) : (
        <LoadingState />
      )}
      <ActionHistory />
    </AccountPage>
  );
}
