import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import type { components } from "../../api/schema";
import { DataTable } from "../../shared/Collection";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { useApi } from "../../shell/api-context";
import { usageKeys } from "./keys";
import { Money } from "./UsageCost";

type Call = components["schemas"]["UsageCall"];

function Quantities({ call }: { call: Call }) {
  const { t, i18n } = useTranslation();
  if (!call.usage_reported) return t("usage:notReported");
  if (!call.usage.length) return t("usage:noQuantities");
  const number = new Intl.NumberFormat(i18n.language);
  return (
    <div>
      {call.usage.map((line) => (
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
  const known = call.usage.flatMap(({ unit, cost_usd }) =>
    cost_usd === null ? [] : [{ unit, amount: cost_usd }],
  );
  if (!known.length) return t("usage:unknownCost");
  return (
    <div>
      {t("usage:partlyKnown")}
      {known.map(({ unit, amount }) => (
        <div key={unit}>
          {t(`common:codes.Unit.${unit}`)} <Money amount={amount} />
        </div>
      ))}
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
    return (
      <ErrorState
        heading="h3"
        message={query.error.message}
        retry={() => void query.refetch()}
      />
    );
  }
  if (!query.data) return <LoadingState />;
  const latency = new Intl.NumberFormat(i18n.language, {
    style: "unit",
    unit: "millisecond",
  });
  return (
    <DataTable
      caption={t("usage:attempts")}
      empty={t("usage:noAttempts")}
      rows={query.data.calls}
      rowId={(call) => call.id}
      columns={[
        {
          id: "model",
          label: t("usage:model"),
          kind: "rowHeader",
          cell: (call) => (
            <>
              {t(`common:codes.Provider.${call.provider}`)} · {call.model}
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
          cell: (call) => t(`common:codes.CallStatus.${call.status}`),
        },
        {
          id: "usage",
          label: t("usage:quantities"),
          cell: (call) => <Quantities call={call} />,
        },
        {
          id: "latency",
          label: t("usage:latency"),
          kind: "number",
          cell: (call) => latency.format(call.latency_ms),
        },
        {
          id: "cost",
          label: t("usage:cost"),
          kind: "number",
          cell: (call) => <AttemptCost call={call} />,
        },
      ]}
    />
  );
}
