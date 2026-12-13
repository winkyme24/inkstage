import { useState } from "react";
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
  const [year, month] = value.split("-");
  const [yearInput, setYearInput] = useState(year);
  const monthName = new Intl.DateTimeFormat(i18n.language, {
    month: "long",
    timeZone: "UTC",
  });

  return (
    <div className={styles.month} role="group" aria-label={t("usage:month")}>
      <span aria-hidden="true">{t("usage:month")}</span>
      <input
        className={styles.year}
        aria-label={t("usage:year")}
        type="number"
        min={1}
        max={9999}
        value={yearInput}
        onChange={(event) => setYearInput(event.currentTarget.value)}
        onBlur={(event) => {
          const next = event.currentTarget.valueAsNumber;
          const valid = Number.isInteger(next) && next >= 1 && next <= 9999;
          const selected = valid ? String(next).padStart(4, "0") : year;
          setYearInput(selected);
          if (valid) onChange(`${selected}-${month}`);
        }}
      />
      <select
        aria-label={t("usage:monthName")}
        value={month}
        onChange={(event) => onChange(`${year}-${event.currentTarget.value}`)}
      >
        {Array.from({ length: 12 }, (_, index) => {
          const code = String(index + 1).padStart(2, "0");
          return (
            <option key={code} value={code}>
              {monthName.format(Date.UTC(2000, index))}
            </option>
          );
        })}
      </select>
    </div>
  );
}
