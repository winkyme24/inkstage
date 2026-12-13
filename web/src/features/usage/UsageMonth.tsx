import { useTranslation } from "react-i18next";
import styles from "./Usage.module.css";

export function UsageMonth({
  value,
  onChange,
}: {
  value: string;
  onChange: (month: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const date = new Date(`${value}-01T00:00:00Z`);
  const label = new Intl.DateTimeFormat(i18n.language, {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(date);

  function step(direction: -1 | 1) {
    const next = new Date(date);
    next.setUTCMonth(next.getUTCMonth() + direction);
    onChange(next.toISOString().slice(0, 7));
  }

  return (
    <div className={styles.month} role="group" aria-label={t("usage:month")}>
      <div className={styles.monthControls}>
        <button
          className={styles.monthStep}
          type="button"
          aria-label={t("usage:previousMonth")}
          disabled={value === "0001-01"}
          onClick={() => step(-1)}
        >
          <span aria-hidden="true">‹</span>
        </button>
        <time dateTime={value} aria-live="polite">
          {label}
        </time>
        <button
          className={styles.monthStep}
          type="button"
          aria-label={t("usage:nextMonth")}
          disabled={value === "9999-11"}
          onClick={() => step(1)}
        >
          <span aria-hidden="true">›</span>
        </button>
      </div>
      <span className={styles.monthBoundary}>{t("usage:monthBoundary")}</span>
    </div>
  );
}
