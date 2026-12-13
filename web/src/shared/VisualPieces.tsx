import { useEffect, useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { WarningMark } from "./WarningMark";
import styles from "./VisualPieces.module.css";

const states = ["fixed", "rough", "open"] as const;
type NodeState = (typeof states)[number];

export function StateMark({ state }: { state: NodeState }) {
  const { t } = useTranslation();
  return (
    <span className={styles.state} data-state={state}>
      {state === "open" ? (
        <svg className={styles.gapMark} viewBox="0 0 13 13" aria-hidden="true">
          <rect x=".75" y=".75" width="11.5" height="11.5" />
        </svg>
      ) : (
        <span className={styles.mark} aria-hidden="true" />
      )}
      {t(`common:codes.State.${state}`)}
    </span>
  );
}

export function StateSelect({
  state,
  onChange,
  disabled,
}: {
  state: NodeState;
  onChange: (state: NodeState) => void;
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <span className={styles.stateSelect}>
      <span aria-hidden="true">
        <StateMark state={state} />
      </span>
      <select
        aria-label={t("visual:nodeState")}
        value={state}
        disabled={disabled}
        onChange={(event) => {
          const choice = states.find(
            (candidate) => candidate === event.target.value,
          );
          if (choice) onChange(choice);
        }}
      >
        {states.map((candidate) => (
          <option key={candidate} value={candidate}>
            {t(`common:codes.State.${candidate}`)}
          </option>
        ))}
      </select>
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

export function PinToggle({
  pinned,
  onChange,
  disabled,
}: {
  pinned: boolean;
  onChange: (pinned: boolean) => void;
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <button
      className={styles.pinToggle}
      type="button"
      aria-label={t("visual:pin")}
      aria-pressed={pinned}
      disabled={disabled}
      onClick={() => onChange(!pinned)}
    >
      {pinned && (
        <span className={styles.pin} aria-hidden="true">
          ★
        </span>
      )}
      {pinned ? t("visual:pinned") : t("visual:pin")}
    </button>
  );
}

export function CardStamp({
  children,
  compact,
}: {
  children: ReactNode;
  compact?: boolean;
}) {
  return (
    <span
      className={styles.stamp}
      aria-hidden="true"
      data-compact={compact || undefined}
    >
      {children}
    </span>
  );
}

export function CoverSwitch({
  visible,
  onChange,
}: {
  visible: boolean;
  onChange: (visible: boolean) => void;
}) {
  const { t } = useTranslation();
  return (
    <button
      className={styles.coverSwitch}
      type="button"
      onClick={() => onChange(!visible)}
    >
      {visible ? t("visual:hideCover") : t("visual:showCover")}
    </button>
  );
}

export function OptionCard({
  title,
  ordinal,
  summary,
  count,
  countLabel,
  surprising,
  selected,
  onSelect,
}: {
  title: string;
  ordinal?: string;
  summary: string;
  count: number;
  countLabel?: string;
  surprising?: boolean;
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
      aria-describedby={
        (surprising === undefined ? "" : id + "-surprise ") +
        id +
        "-count " +
        id +
        "-summary"
      }
      onClick={onSelect}
    >
      <span className={styles.optionHead}>
        <strong className={styles.optionTitle} id={id + "-title"}>
          {ordinal && <span aria-hidden="true">{ordinal}　</span>}
          {title}
        </strong>
        <span
          className={`${styles.optionMeta} ${surprising ? styles.surprise : ""}`}
        >
          {surprising !== undefined && (
            <span id={id + "-surprise"}>
              {surprising && <span aria-hidden="true">✦ </span>}
              {surprising ? t("visual:surprising") : t("visual:expected")}
            </span>
          )}
          <span className={styles.optionCount}>
            {surprising !== undefined && <span aria-hidden="true">· </span>}
            <span id={id + "-count"}>
              {countLabel ?? t("visual:nodeCount", { count })}
            </span>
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
        <WarningMark />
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
  showCover = false,
  layout,
}: {
  children: ReactNode;
  details: ReactNode;
  context?: ReactNode;
  showCover?: boolean;
  layout?: "outline";
}) {
  const { t } = useTranslation();
  const id = useId();
  const [expanded, setExpanded] = useState(false);
  const panel = useRef<HTMLElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const details = panel.current;
    const button = toggle.current;
    if (!expanded || !details || !button) return;

    const control = button.getBoundingClientRect();
    if (control.height === 0) return;
    const overflow =
      details.getBoundingClientRect().bottom - window.innerHeight;
    const focusSpace =
      parseFloat(getComputedStyle(button).scrollMarginBlockStart) || 0;
    // Reveal as much of the column as possible while keeping the toggle in view.
    const distance = Math.min(overflow, control.top - focusSpace);
    if (distance > 0) window.scrollBy({ top: distance, behavior: "instant" });
  }, [expanded]);
  return (
    <div className={styles.columns} data-layout={layout}>
      <div className={styles.detailsMain}>
        {children}
        <div className={styles.detailsActions}>
          <button
            ref={toggle}
            className={styles.toggle}
            type="button"
            aria-expanded={expanded}
            aria-controls={id}
            onClick={() => setExpanded((previous) => !previous)}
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
        {showCover && (
          <img
            className={styles.detailsCover}
            src="/assets/lighthouse.svg"
            alt=""
            width={340}
            height={218}
          />
        )}
        {details}
      </aside>
    </div>
  );
}
