import type { ReactNode } from "react";
import { WarningMark } from "./WarningMark";
import styles from "./ScreenPatterns.module.css";

export function Notice({
  tone = "info",
  children,
  action,
}: {
  tone?: "info" | "success" | "warning";
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className={styles.notice} data-tone={tone}>
      <div role={tone === "warning" ? "alert" : "status"}>
        {tone === "warning" && <WarningMark />}
        {tone === "success" && <span aria-hidden="true">✓ </span>}
        {children}
      </div>
      {action}
    </div>
  );
}
