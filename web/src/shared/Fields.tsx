import { useId, useRef, useState } from "react";
import type { ReactNode } from "react";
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
  control,
}: {
  label: string;
  hint?: string;
  error?: string;
  manuscript?: boolean;
  control: (props: FieldControlProps) => ReactNode;
}) {
  const id = useId();
  const messages = [hint && id + "-hint", error && id + "-error"].filter(
    Boolean,
  );
  return (
    <div className={styles.field} data-manuscript={manuscript || undefined}>
      <label htmlFor={id}>{label}</label>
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
  onChange,
  disabled,
  error,
}: {
  label: string;
  tags: readonly string[];
  onChange: (tags: string[]) => void;
  disabled?: boolean;
  error?: string;
}) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const composing = useRef(false);
  const candidate = draft.trim();
  const canAdd = Boolean(candidate && !tags.includes(candidate));
  function add() {
    if (!canAdd || disabled || composing.current) return;
    onChange([...tags, candidate]);
    setDraft("");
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
              onChange={(event) => setDraft(event.target.value)}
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
}: {
  title: string;
  summary?: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
}) {
  return (
    <details className={styles.disclosure} open={defaultOpen}>
      <summary>
        <span className={styles.disclosureMark} aria-hidden="true" />
        <span>{title}</span>
        {summary && <span className={styles.disclosureSummary}>{summary}</span>}
      </summary>
      <div className={styles.disclosureBody}>{children}</div>
    </details>
  );
}
