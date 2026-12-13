import type { i18n } from "i18next";
import { useTranslation } from "react-i18next";
import { ApiError, providerCauseMessage } from "../../api/errors";
import { Notice } from "../../shared/Notice";
import type { Tier } from "./model";

export type TestResult =
  | { state: "passed"; cost: string | null }
  | { state: "failed"; reason: string }
  | { state: "pending" | "skipped" };

export function testFailure(error: ApiError, language: i18n) {
  const causes = Array.isArray(error.params.errors) ? error.params.errors : [];
  const rejected =
    error.code === "ai.all_credentials_failed" && causes.includes("AuthFailed");
  const stop =
    rejected ||
    [
      "network",
      "unexpected",
      "ai.outcome_unknown",
      "ai.no_usable_credentials",
    ].includes(error.code);
  let reason = error.message;
  if (error.code === "ai.invalid_request") {
    reason = providerCauseMessage("InvalidRequest", language);
  }
  if (error.code === "ai.all_credentials_failed") {
    const cause = rejected
      ? "AuthFailed"
      : causes.find((item): item is string => typeof item === "string");
    reason = providerCauseMessage(cause ?? "", language);
  }
  return { reason, rejected, stop };
}

export function TierName({ tier }: { tier: Tier }) {
  const { t } = useTranslation();
  return tier === "text.fast" ? t("keys:fast") : t("keys:strong");
}

export function ResultRow({
  tier,
  model,
  result,
  id,
  compact,
}: {
  tier: Tier;
  model: string;
  result: TestResult;
  id: string;
  compact?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <div id={id}>
      <Notice
        density={compact ? "compact" : undefined}
        tone={
          result.state === "failed"
            ? "warning"
            : result.state === "passed"
              ? "success"
              : "info"
        }
      >
        <strong>
          <TierName tier={tier} /> · {model}
        </strong>{" "}
        {result.state === "passed"
          ? result.cost === null
            ? t("keys:passedUnknown")
            : t("keys:passedCost", { cost: result.cost })
          : result.state === "failed"
            ? t("keys:failedResult", { reason: result.reason })
            : result.state === "pending"
              ? t("keys:testing")
              : t("keys:notTested")}
      </Notice>
    </div>
  );
}
