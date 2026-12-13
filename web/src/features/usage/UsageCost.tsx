import { useTranslation } from "react-i18next";
import type { components } from "../../api/schema";
import { UnsettledCalls } from "../../shared/UnsettledCalls";
import styles from "./Usage.module.css";

type Totals = Pick<
  components["schemas"]["MonthlyUsage"],
  "known_cost_usd" | "unknown_cost_calls" | "unsettled_calls"
>;

export function Money({ amount }: { amount: string }) {
  const { t } = useTranslation();
  return <bdi className={styles.money}>{t("usage:amount", { amount })}</bdi>;
}

export function UsageCost({ totals }: { totals: Totals }) {
  const { t, i18n } = useTranslation();
  const { known_cost_usd: known, unknown_cost_calls: count } = totals;
  const amount = t("usage:amount", { amount: known });
  const calls = new Intl.NumberFormat(i18n.language).format(count);
  return (
    <span className={styles.costPhrase}>
      {count === 0
        ? t("usage:knownCost", { amount })
        : /^0(?:\.0+)?$/u.test(known)
          ? t("usage:unknownCalls", { count, calls })
          : t("usage:mixedCost", { count, calls, amount })}
      {totals.unsettled_calls > 0 && (
        <>
          {" · "}
          <UnsettledCalls count={totals.unsettled_calls} />
        </>
      )}
    </span>
  );
}
