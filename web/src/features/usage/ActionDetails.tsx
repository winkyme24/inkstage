import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { QuietLink } from "../../shared/Actions";
import { DataTable } from "../../shared/Collection";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { UnsettledCalls } from "../../shared/UnsettledCalls";
import { useApi } from "../../shell/api-context";
import { usageKeys } from "./keys";
import { Money } from "./UsageCost";
import styles from "./Usage.module.css";

type Call = components["schemas"]["UsageCall"];

function Quantities({ call }: { call: Call }) {
  const { t, i18n } = useTranslation();
  if (!call.usage_reported) return t("usage:notReported");
  if (!call.usage.length) return t("usage:noQuantities");
  const number = new Intl.NumberFormat(i18n.language);
  const input = call.usage.find(({ unit }) => unit === "token_in");
  const output = call.usage.find(({ unit }) => unit === "token_out");
  const pair =
    call.usage.length === 2 && input && output ? [input, output] : undefined;
  return (
    <div className={pair ? styles.pairedQuantities : undefined}>
      {(pair ?? call.usage).map((line) => (
        <div key={line.unit}>
          {t("usage:quantity", {
            unit: t(`common:codes.Unit.${line.unit}`),
            quantity: number.format(line.quantity),
          })}
        </div>
      ))}
    </div>
  );
}

function AttemptCost({ call }: { call: Call }) {
  const { t } = useTranslation();
  if (call.cost_usd !== null) return <Money amount={call.cost_usd} />;
  if (call.usage.every((line) => line.cost_usd === null))
    return t("usage:unknownCost");
  return (
    <div>
      {t("usage:partlyKnown")}
      {call.usage.map((line) => {
        const unit = t(`common:codes.Unit.${line.unit}`);
        return (
          <div key={line.unit}>
            {line.cost_usd === null ? (
              t("usage:unpricedUnit", { unit })
            ) : (
              <>
                {unit} <Money amount={line.cost_usd} />
              </>
            )}
          </div>
        );
      })}
    </div>
  );
}

export function ActionDetails({ actionId }: { actionId: string }) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const query = useQuery({
    queryKey: usageKeys.action(actionId),
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/me/usage/actions/{identifier}", {
          params: { path: { identifier: actionId } },
          signal,
        })
      ).data,
  });
  if (query.error) {
    const missing =
      query.error instanceof ApiError && query.error.status === 404;
    return (
      <ErrorState
        heading="h3"
        message={query.error.message}
        retry={missing ? undefined : () => void query.refetch()}
      >
        {missing && (
          <QuietLink to="/me/usage">{t("usage:backToActions")}</QuietLink>
        )}
      </ErrorState>
    );
  }
  if (!query.data) return <LoadingState />;
  const latency = new Intl.NumberFormat(i18n.language, {
    style: "unit",
    unit: "millisecond",
  });
  const started = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: "medium",
    timeStyle: "short",
  });
  return (
    <DataTable
      caption={t("usage:attempts")}
      captionStyle="hidden"
      rowHeaderWeight="normal"
      verticalAlign="middle"
      empty={t("usage:noAttempts")}
      rows={query.data.calls}
      rowId={(call) => call.id}
      columns={[
        {
          id: "model",
          label: t("usage:model"),
          kind: "rowHeader",
          widthPercent: 29,
          cell: (call) => (
            <>
              {t(`common:codes.Provider.${call.provider}`)} · <wbr />
              <span className={styles.modelIdentifier}>{call.model}</span>
            </>
          ),
        },
        {
          id: "key",
          label: t("usage:key"),
          cell: (call) => call.credential_label,
        },
        {
          id: "status",
          label: t("usage:status"),
          cell: (call) =>
            !("usage" in call) ? (
              <>
                {t(`common:codes.PendingCallStatus.${call.status}`)}
                <div>
                  {t("usage:attemptStarted", {
                    time: started.format(new Date(call.created_at)),
                  })}
                </div>
              </>
            ) : (
              t(`common:codes.CallStatus.${call.status}`)
            ),
        },
        {
          id: "usage",
          label: t("usage:quantities"),
          cell: (call) => ("usage" in call ? <Quantities call={call} /> : null),
        },
        {
          id: "latency",
          label: t("usage:latency"),
          kind: "number",
          cell: (call) =>
            "usage" in call ? latency.format(call.latency_ms) : null,
        },
        {
          id: "cost",
          label: t("usage:cost"),
          cell: (call) =>
            "usage" in call ? (
              <AttemptCost call={call} />
            ) : call.status === "pending" ? (
              <UnsettledCalls count={1} />
            ) : (
              t("usage:unknownCost")
            ),
        },
      ]}
    />
  );
}
