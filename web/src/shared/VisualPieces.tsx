import { useEffect, useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import styles from "./VisualPieces.module.css";

export function StateMark({ state }: { state: "fixed" | "rough" | "open" }) {
  const { t } = useTranslation();
  const label = {
    fixed: t("visual:fixed"),
    rough: t("visual:rough"),
    open: t("visual:open"),
  };
  return (
    <span className={styles.state} data-state={state}>
      <span className={styles.mark} aria-hidden="true" />
      {label[state]}
    </span>
  );
}

export function PinMark() {
  const { t } = useTranslation();
  return (
    <span className={styles.pin} role="img" aria-label={t("visual:pinned")}>
      ★
    </span>
  );
}

export function OptionCard({
  title,
  summary,
  count,
  surprising,
  selected,
  onSelect,
}: {
  title: string;
  summary: string;
  count: number;
  surprising: boolean;
  selected: boolean;
  onSelect: () => void;
}) {
  const { t } = useTranslation();
  const id = useId();
  return (
    <button
      className={styles.option}
      type="button"
      aria-pressed={selected}
      aria-labelledby={id + "-title"}
      aria-describedby={id + "-surprise " + id + "-count " + id + "-summary"}
      onClick={onSelect}
    >
      <span className={styles.optionHead}>
        <strong className={styles.optionTitle} id={id + "-title"}>
          {title}
        </strong>
        <span className={styles.optionMeta}>
          <span
            className={surprising ? styles.surprise : styles.tag}
            id={id + "-surprise"}
          >
            {surprising && <span aria-hidden="true">✦ </span>}
            {surprising ? t("visual:surprising") : t("visual:expected")}
          </span>
          <span className={styles.tag} id={id + "-count"}>
            {t("visual:nodeCount", { count })}
          </span>
        </span>
      </span>
      <span className={styles.summary} id={id + "-summary"}>
        {summary}
      </span>
    </button>
  );
}

export function ConflictNotice({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  return (
    <div className={styles.conflict}>
      <strong>
        <span aria-hidden="true">⚠ </span>
        {t("visual:conflict")}
      </strong>
      <div>{children}</div>
    </div>
  );
}

export function FoldingDetails({
  children,
  details,
  context,
}: {
  children: ReactNode;
  details: ReactNode;
  context?: ReactNode;
}) {
  const { t } = useTranslation();
  const id = useId();
  const [expanded, setExpanded] = useState(false);
  const panel = useRef<HTMLElement>(null);

  useEffect(() => {
    const details = panel.current;
    if (
      expanded &&
      details &&
      details.getBoundingClientRect().top >= window.innerHeight
    ) {
      details.scrollIntoView({ block: "start" });
    }
  }, [expanded]);
  return (
    <div className={styles.columns}>
      <div>
        {children}
        <div className={styles.detailsActions}>
          <button
            className={styles.toggle}
            type="button"
            aria-expanded={expanded}
            aria-controls={id}
            onClick={() => setExpanded(!expanded)}
          >
            {expanded ? t("visual:collapseDetails") : t("visual:expandDetails")}
          </button>
          {context}
        </div>
      </div>
      <aside
        id={id}
        ref={panel}
        className={styles.details}
        data-expanded={expanded}
        aria-label={t("visual:details")}
      >
        {details}
      </aside>
    </div>
  );
}
