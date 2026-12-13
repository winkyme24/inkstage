import { useId, useRef } from "react";
import type { ComponentProps, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import styles from "./ScreenPatterns.module.css";

export function FormSection({
  title,
  children,
  columns = 1,
}: {
  title: string;
  children: ReactNode;
  columns?: 1 | 2;
}) {
  return (
    <fieldset className={styles.formSection}>
      <legend>{title}</legend>
      <div className={styles.formBody} data-columns={columns}>
        {children}
      </div>
    </fieldset>
  );
}

type FieldControlProps = {
  id: string;
  "aria-describedby"?: string;
  "aria-invalid"?: true;
};

export function Field({
  label,
  hint,
  error,
  manuscript,
  variant,
  className,
  control,
}: {
  label: string;
  hint?: string;
  error?: string;
  manuscript?: boolean;
  variant?: "compact" | "ruled" | "scene";
  className?: string;
  control: (props: FieldControlProps) => ReactNode;
}) {
  const id = useId();
  const messages = [hint && id + "-hint", error && id + "-error"].filter(
    Boolean,
  );
  return (
    <div
      className={className ? `${styles.field} ${className}` : styles.field}
      data-manuscript={manuscript || undefined}
      data-variant={variant}
    >
      <label htmlFor={id}>
        {label}
        {variant === "ruled" && (
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="m4 20 4-.8L20 7l-3-3L5 16zM14.5 6.5l3 3" />
          </svg>
        )}
      </label>
      <div className={styles.fieldControl}>
        {control({
          id,
          "aria-describedby": messages.join(" ") || undefined,
          "aria-invalid": error ? true : undefined,
        })}
        {hint && <p id={id + "-hint"}>{hint}</p>}
        {error && (
          <p id={id + "-error"} role="alert">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}

export function SearchField({
  label,
  value,
  onChange,
  placeholder,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
}) {
  const { t } = useTranslation();
  const input = useRef<HTMLInputElement>(null);
  return (
    <Field
      label={label}
      className={styles.searchField}
      control={(props) => (
        <div className={styles.inlineControls}>
          <input
            {...props}
            type="search"
            ref={input}
            value={value}
            placeholder={placeholder}
            onChange={(event) => onChange(event.target.value)}
          />
          {value && (
            <button
              type="button"
              onClick={() => {
                onChange("");
                input.current?.focus();
              }}
            >
              {t("patterns:clearSearch")}
            </button>
          )}
        </div>
      )}
    />
  );
}

export function TagInput({
  label,
  tags,
  draft,
  onDraftChange,
  onChange,
  disabled,
  error,
}: {
  label: string;
  tags: readonly string[];
  draft: string;
  onDraftChange: (draft: string) => void;
  onChange: (tags: string[]) => void;
  disabled?: boolean;
  error?: string;
}) {
  const { t } = useTranslation();
  const input = useRef<HTMLInputElement>(null);
  const composing = useRef(false);
  const candidate = draft.trim();
  const canAdd = Boolean(
    candidate &&
    !tags.some((tag) => tag.toLowerCase() === candidate.toLowerCase()),
  );
  function add() {
    if (!canAdd || disabled || composing.current) return;
    onChange([...tags, candidate]);
    onDraftChange("");
    input.current?.focus();
  }
  return (
    <Field
      label={label}
      error={error}
      control={(props) => (
        <>
          {tags.length > 0 && (
            <ul className={styles.tags} aria-label={label} role="list">
              {tags.map((tag) => (
                <li key={tag}>
                  {tag}
                  <button
                    type="button"
                    disabled={disabled}
                    aria-label={t("patterns:removeTag", { tag })}
                    onClick={() => {
                      input.current?.focus();
                      onChange(tags.filter((item) => item !== tag));
                    }}
                  >
                    <span aria-hidden="true">×</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className={styles.inlineControls}>
            <input
              {...props}
              ref={input}
              disabled={disabled}
              value={draft}
              onChange={(event) => onDraftChange(event.target.value)}
              onCompositionStart={() => {
                composing.current = true;
              }}
              onCompositionEnd={() => {
                composing.current = false;
              }}
              onKeyDown={(event) => {
                if (event.key !== "Enter") return;
                event.preventDefault();
                if (
                  composing.current ||
                  event.nativeEvent.isComposing ||
                  event.keyCode === 229
                )
                  return;
                add();
              }}
            />
            <button type="button" disabled={disabled || !canAdd} onClick={add}>
              {t("patterns:addTag")}
            </button>
          </div>
        </>
      )}
    />
  );
}

export function CollapsibleSection({
  title,
  summary,
  children,
  defaultOpen,
  open,
  onOpenChange,
  emphasis = false,
}: {
  title: string;
  summary?: ReactNode;
  children: ReactNode;
  emphasis?: boolean;
} & (
  | { defaultOpen?: boolean; open?: never; onOpenChange?: never }
  | {
      defaultOpen?: never;
      open: boolean;
      onOpenChange: (open: boolean) => void;
    }
)) {
  return (
    <details
      className={styles.disclosure}
      open={open ?? defaultOpen}
      data-emphasis={emphasis || undefined}
    >
      <summary
        onClick={
          onOpenChange &&
          ((event) => {
            event.preventDefault();
            onOpenChange(!open);
          })
        }
      >
        <span className={styles.disclosureMark} aria-hidden="true" />
        <span>{title}</span>
        {summary && <span className={styles.disclosureSummary}>{summary}</span>}
      </summary>
      <div className={styles.disclosureBody}>{children}</div>
    </details>
  );
}

export function GrowingTextarea({
  value,
  onChange,
  limit,
  variant = "standard",
  rows = variant === "compact" || variant === "title"
    ? 1
    : variant === "ruled"
      ? 3
      : 2,
  "aria-describedby": description,
  ...props
}: Omit<
  ComponentProps<"textarea">,
  "value" | "defaultValue" | "rows" | "onChange" | "maxLength"
> & {
  value: string;
  onChange: (value: string) => void;
  limit?: number;
  variant?: "standard" | "compact" | "ruled" | "title";
  rows?: 1 | 2 | 3 | 4 | 5;
}) {
  const { t } = useTranslation();
  const counter = useId();
  const count = Array.from(value).length;
  return (
    <>
      <div
        className={styles.growingField}
        data-variant={variant}
        data-rows={rows}
        lang={props.lang}
      >
        <textarea
          {...props}
          value={value}
          rows={rows}
          aria-describedby={
            [description, limit === undefined ? undefined : counter]
              .filter(Boolean)
              .join(" ") || undefined
          }
          onChange={(event) => onChange(event.target.value)}
        />
        <div aria-hidden="true" className={styles.growingMirror}>
          {value}
          {"\u00a0"}
        </div>
      </div>
      {limit !== undefined && (
        <p
          id={counter}
          className={styles.counter}
          data-near-limit={count >= limit * 0.9 || undefined}
          data-over-limit={count > limit || undefined}
        >
          {t("patterns:characterCount", { length: count, limit })}
        </p>
      )}
    </>
  );
}
