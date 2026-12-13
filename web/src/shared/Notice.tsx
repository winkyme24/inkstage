import type { ReactNode } from "react";
import { WarningMark } from "./WarningMark";
import styles from "./ScreenPatterns.module.css";

export function Notice({
  tone = "info",
  children,
  action,
  density,
}: {
  tone?: "info" | "success" | "warning";
  children: ReactNode;
  action?: ReactNode;
  density?: "compact";
}) {
  return (
    <div className={styles.notice} data-tone={tone} data-density={density}>
      <div role={tone === "warning" ? "alert" : "status"}>
        {tone === "warning" && <WarningMark />}
        {tone === "success" && <span aria-hidden="true">✓ </span>}
        {children}
      </div>
      {action}
    </div>
  );
}
