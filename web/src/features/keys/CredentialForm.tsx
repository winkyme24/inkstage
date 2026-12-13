import { useEffect, useId, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, fieldErrors } from "../../api/errors";
import { Field, FormSection } from "../../shared/Fields";
import { LabelValueList } from "../../shared/Collection";
import { Notice } from "../../shared/Notice";
import { apiMessage, providers, tiers } from "./model";
import type {
  Credential,
  CredentialCreate,
  CredentialPatch,
  ModelPreset,
  PlaygroundResult,
  Tier,
} from "./model";
import { ResultRow, testFailure, TierName } from "./Results";
import type { TestResult } from "./Results";
import styles from "./keys.module.css";

const editableFields = [
  "provider",
  "label",
  "base_url",
  "key",
  "tier_models",
  "tier_models.text.fast",
  "tier_models.text.strong",
  "priority",
  "monthly_cap_usd",
  "status",
];

export interface CredentialFormProps {
  presentation?: "setup";
  credential?: Credential;
  replace?: boolean;
  presets: readonly ModelPreset[];
  presetsLoading?: boolean;
  presetsError?: string;
  retryPresets?: () => void;
  create: (body: CredentialCreate) => Promise<Credential>;
  update: (id: string, body: CredentialPatch) => Promise<Credential>;
  test: (id: string, model: string) => Promise<PlaygroundResult>;
  onChanged?: () => void;
  onBusyChange?: (busy: boolean) => void;
  onComplete?: (credential: Credential, tested: boolean) => void;
}

export function CredentialForm({
  presentation,
  credential,
  replace = false,
  presets,
  presetsLoading,
  presetsError,
  retryPresets,
  create,
  update,
  test,
  onChanged,
  onBusyChange,
  onComplete,
}: CredentialFormProps) {
  const { t, i18n } = useTranslation();
  const id = useId();
  const form = useRef<HTMLFormElement>(null);
  const secret = useRef<HTMLInputElement>(null);
  const composing = useRef(false);
  const submitting = useRef(false);
  const dirty = useRef(false);
  const [saved, setSaved] = useState(credential);
  const [replacing, setReplacing] = useState(replace);
  const [presetIndex, setPresetIndex] = useState("");
  const [setupService, setSetupService] = useState("");
  const [provider, setProvider] = useState(credential?.provider ?? "openai");
  const [baseUrl, setBaseUrl] = useState(credential?.base_url ?? "");
  const [label, setLabel] = useState(credential?.label ?? "");
  const [models, setModels] = useState<Record<Tier, string>>({
    "text.fast": credential?.tier_models?.["text.fast"] ?? "",
    "text.strong": credential?.tier_models?.["text.strong"] ?? "",
  });
  const [priority, setPriority] = useState(String(credential?.priority ?? 0));
  const [cap, setCap] = useState(credential?.monthly_cap_usd ?? "");
  const [enabled, setEnabled] = useState(credential?.status !== "disabled");
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState<ApiError>();
  const [results, setResults] = useState<Partial<Record<Tier, TestResult>>>({});
  const [testModels, setTestModels] = useState(models);
  const setup = presentation === "setup";

  const needsKey = !saved || replacing;
  const canTest =
    enabled && (needsKey || (saved.status !== "invalid" && !saved.unreadable));
  const hasUnpricedModel =
    saved &&
    tiers.some((tier) => {
      const model = models[tier].trim();
      return (
        model && model === saved.tier_models?.[tier] && !saved.priced[tier]
      );
    });
  const fields = saveError ? fieldErrors(saveError, i18n, editableFields) : {};
  const selectedPreset =
    presetIndex === "" ? undefined : presets[Number(presetIndex)];

  useEffect(() => {
    function vetoReload(event: Event) {
      if (dirty.current || submitting.current || secret.current?.value) {
        event.preventDefault();
        if (event instanceof BeforeUnloadEvent) event.returnValue = "";
      }
    }
    window.addEventListener("inkstage:before-asset-reload", vetoReload);
    window.addEventListener("beforeunload", vetoReload);
    return () => {
      window.removeEventListener("inkstage:before-asset-reload", vetoReload);
      window.removeEventListener("beforeunload", vetoReload);
    };
  }, []);

  useEffect(() => {
    if (replacing) secret.current?.focus();
  }, [replacing]);

  function choosePreset(index: string) {
    setPresetIndex(index);
    const preset = index === "" ? undefined : presets[Number(index)];
    if (!preset) return;
    setProvider(preset.provider);
    setBaseUrl(preset.base_url ?? "");
    setModels({
      "text.fast": preset.tier_models["text.fast"] ?? "",
      "text.strong": preset.tier_models["text.strong"] ?? "",
    });
    if (setup || !label.trim()) setLabel(preset.name);
  }

  function chooseProvider(value: string) {
    const next = providers.find((item) => item === value);
    if (!next) return;
    setPresetIndex("");
    setProvider(next);
    setBaseUrl("");
    setModels({ "text.fast": "", "text.strong": "" });
    if (setup) setLabel(t(`common:codes.Provider.${next}`));
  }

  function grouped(title: string, children: ReactNode) {
    return setup ? (
      <div className={styles.setupGroup}>{children}</div>
    ) : (
      <FormSection title={title} columns={2}>
        {children}
      </FormSection>
    );
  }

  async function save(): Promise<Credential> {
    const fields = {
      label: label.trim(),
      tier_models: {
        "text.fast": models["text.fast"].trim(),
        "text.strong": models["text.strong"].trim(),
      },
      priority: Number(priority),
      monthly_cap_usd: cap.trim() || null,
    };
    if (!saved) {
      return create({
        ...fields,
        provider,
        key: secret.current?.value ?? "",
        base_url: provider === "openai_compatible" ? baseUrl.trim() : null,
      });
    }
    return update(saved.id, {
      ...fields,
      ...(replacing ? { key: secret.current?.value ?? "" } : {}),
      ...((saved.status !== "disabled") !== enabled
        ? { status: enabled ? "active" : "disabled" }
        : {}),
    });
  }

  async function runTests(row: Credential, selected: Record<Tier, string>) {
    let resultRow = row;
    setTestModels(selected);
    setResults({
      "text.fast": { state: "pending" },
      "text.strong": { state: "skipped" },
    });
    for (const tier of tiers) {
      setResults((current) => ({ ...current, [tier]: { state: "pending" } }));
      try {
        const result = await test(row.id, selected[tier]);
        setResults((current) => ({
          ...current,
          [tier]: { state: "passed", cost: result.cost_usd },
        }));
      } catch (error) {
        if (!(error instanceof ApiError) || error.code.startsWith("auth."))
          break;
        const failure = testFailure(error, i18n);
        setResults((current) => ({
          ...current,
          [tier]: { state: "failed", reason: failure.reason },
        }));
        if (failure.rejected) resultRow = { ...row, status: "invalid" };
        if (failure.stop) break;
      }
    }
    return resultRow;
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting.current || composing.current) return;
    const button = (event.nativeEvent as SubmitEvent).submitter;
    const shouldTest = button?.getAttribute("value") === "test";
    if (shouldTest && !canTest) return;
    submitting.current = true;
    setBusy(true);
    onBusyChange?.(true);
    setSaveError(undefined);
    setResults({});
    try {
      let row = await save();
      if (secret.current) secret.current.value = "";
      dirty.current = false;
      setSaved(row);
      setReplacing(false);
      onChanged?.();
      if (shouldTest) {
        row = await runTests(row, {
          "text.fast": models["text.fast"].trim(),
          "text.strong": models["text.strong"].trim(),
        });
        setSaved(row);
        onChanged?.();
      }
      onComplete?.(row, shouldTest);
    } catch (error) {
      if (error instanceof ApiError && apiMessage(error)) {
        setSaveError(error);
        if (error.code === "network" || error.code === "unexpected")
          onChanged?.();
      }
    } finally {
      submitting.current = false;
      setBusy(false);
      onBusyChange?.(false);
    }
  }

  return (
    <form
      ref={form}
      className={styles.form}
      data-presentation={presentation}
      onChange={() => {
        dirty.current = true;
      }}
      onCompositionStart={() => {
        composing.current = true;
      }}
      onCompositionEnd={() => {
        composing.current = false;
      }}
      onKeyDown={(event) => {
        if (
          event.key === "Enter" &&
          (composing.current ||
            event.nativeEvent.isComposing ||
            event.keyCode === 229)
        )
          event.preventDefault();
      }}
      onSubmit={(event) => void submit(event)}
    >
      {setup && (
        <Field
          label={t("keys:provider")}
          hint={!saved && presetsLoading ? t("common:loading") : undefined}
          error={fields.provider ?? (!saved ? presetsError : undefined)}
          control={(props) =>
            saved ? (
              <input {...props} value={saved.label} readOnly />
            ) : (
              <div>
                <select
                  {...props}
                  required
                  disabled={busy}
                  value={setupService}
                  onChange={(event) => {
                    const value = event.target.value;
                    setSetupService(value);
                    if (value.startsWith("preset:"))
                      choosePreset(value.slice("preset:".length));
                    else chooseProvider(value);
                  }}
                >
                  <option value="">{t("keys:chooseService")}</option>
                  {presets.map((preset, index) => (
                    <option key={preset.name} value={"preset:" + index}>
                      {preset.name}
                    </option>
                  ))}
                  {providers
                    .filter(
                      (item) =>
                        item === "openai_compatible" ||
                        !presets.some((preset) => preset.provider === item),
                    )
                    .map((item) => (
                      <option key={item} value={item}>
                        {item === "openai_compatible"
                          ? t("keys:otherCompatible")
                          : t(`common:codes.Provider.${item}`)}
                      </option>
                    ))}
                </select>
                {presetsError && retryPresets && (
                  <button type="button" onClick={retryPresets}>
                    {t("common:retry")}
                  </button>
                )}
                {selectedPreset && selectedPreset.gaps.length > 0 && (
                  <ul className={styles.presetNotes}>
                    {selectedPreset.gaps.map((gap, index) => (
                      <li key={index}>{gap}</li>
                    ))}
                  </ul>
                )}
              </div>
            )
          }
        />
      )}
      {!setup && !saved && (
        <Field
          label={t("keys:preset")}
          hint={presetsLoading ? t("common:loading") : undefined}
          error={presetsError}
          control={(props) => (
            <div className={styles.preset}>
              <select
                {...props}
                value={presetIndex}
                disabled={busy}
                onChange={(event) => choosePreset(event.target.value)}
              >
                <option value="">{t("keys:custom")}</option>
                {presets.map((preset, index) => (
                  <option key={preset.name} value={index}>
                    {preset.name}
                  </option>
                ))}
              </select>
              {presetsError && retryPresets && (
                <button type="button" onClick={retryPresets}>
                  {t("common:retry")}
                </button>
              )}
              {selectedPreset && selectedPreset.gaps.length > 0 && (
                <ul className={styles.presetNotes}>
                  {selectedPreset.gaps.map((gap, index) => (
                    <li key={index}>{gap}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        />
      )}
      {grouped(
        t("keys:credential"),
        <>
          {!setup &&
            (saved ? (
              <LabelValueList
                items={[
                  {
                    id: "provider",
                    label: t("keys:provider"),
                    value: t(`common:codes.Provider.${provider}`),
                  },
                ]}
              />
            ) : (
              <Field
                label={t("keys:provider")}
                error={fields.provider}
                control={(props) => (
                  <select
                    {...props}
                    name="provider"
                    value={provider}
                    disabled={busy}
                    onChange={(event) => chooseProvider(event.target.value)}
                  >
                    {providers.map((item) => (
                      <option key={item} value={item}>
                        {t(`common:codes.Provider.${item}`)}
                      </option>
                    ))}
                  </select>
                )}
              />
            ))}
          {!setup && (
            <Field
              label={t("keys:label")}
              error={fields.label}
              control={(props) => (
                <input
                  {...props}
                  name="label"
                  value={label}
                  maxLength={120}
                  required
                  disabled={busy}
                  onChange={(event) => setLabel(event.target.value)}
                />
              )}
            />
          )}
          {provider === "openai_compatible" &&
            (saved && !setup ? (
              <div className={styles.fullWidth}>
                <LabelValueList
                  items={[
                    {
                      id: "base_url",
                      label: t("keys:baseUrl"),
                      value: saved.base_url,
                    },
                  ]}
                />
                <p>{t("keys:fixedAddress")}</p>
              </div>
            ) : (
              <Field
                className={styles.fullWidth}
                label={t("keys:baseUrl")}
                error={fields.base_url}
                control={(props) => (
                  <input
                    {...props}
                    name="base_url"
                    type="url"
                    value={baseUrl}
                    required={!saved}
                    readOnly={Boolean(saved)}
                    maxLength={2048}
                    disabled={busy}
                    onChange={(event) => setBaseUrl(event.target.value)}
                  />
                )}
              />
            ))}
          {needsKey ? (
            <Field
              className={styles.fullWidth}
              label={t("keys:secret")}
              error={fields.key}
              control={(props) => (
                <input
                  {...props}
                  ref={secret}
                  name="key"
                  type="password"
                  autoComplete="off"
                  spellCheck={false}
                  required
                  maxLength={16384}
                  disabled={busy}
                />
              )}
            />
          ) : setup ? (
            <Field
              label={t("keys:secret")}
              control={(props) => (
                <div className={styles.setupStored}>
                  <input {...props} readOnly value={saved.masked_key} />
                  <span className={styles.success}>
                    <span aria-hidden="true">✓ </span>
                    {t("patterns:saved")}
                  </span>
                  <button
                    type="button"
                    className={styles.textButton}
                    disabled={busy}
                    onClick={() => setReplacing(true)}
                  >
                    {t("keys:replace")}
                  </button>
                </div>
              )}
            />
          ) : (
            <div className={styles.fullWidth}>
              <LabelValueList
                items={[
                  {
                    id: "key",
                    label: t("keys:secret"),
                    value: (
                      <span className={styles.storedKey}>
                        <bdi>{saved.masked_key}</bdi>
                        <span className={styles.success}>
                          <span aria-hidden="true">✓ </span>
                          {t("patterns:saved")}
                        </span>
                        <button
                          className={styles.textButton}
                          type="button"
                          disabled={busy}
                          onClick={() => setReplacing(true)}
                        >
                          {t("keys:replace")}
                        </button>
                      </span>
                    ),
                  },
                ]}
              />
            </div>
          )}
        </>,
      )}
      {grouped(
        t("keys:models"),
        <>
          {tiers.map((tier) => {
            const result = results[tier];
            const failed =
              result?.state === "failed" &&
              models[tier].trim() === testModels[tier];
            const resultId = id + tier;
            return (
              <Field
                key={tier}
                label={
                  tier === "text.fast"
                    ? setup
                      ? t("keys:fastModel")
                      : t("keys:fast")
                    : setup
                      ? t("keys:strongModel")
                      : t("keys:strong")
                }
                error={fields["tier_models." + tier] ?? fields.tier_models}
                control={(props) => (
                  <input
                    {...props}
                    name={tier}
                    required
                    value={models[tier]}
                    disabled={busy}
                    aria-invalid={failed || props["aria-invalid"]}
                    aria-describedby={
                      [props["aria-describedby"], failed && resultId]
                        .filter(Boolean)
                        .join(" ") || undefined
                    }
                    onChange={(event) =>
                      setModels((current) => ({
                        ...current,
                        [tier]: event.target.value,
                      }))
                    }
                  />
                )}
              />
            );
          })}
        </>,
      )}
      {!setup && (
        <FormSection title={t("keys:routing")} columns={2}>
          <Field
            label={t("keys:priority")}
            hint={t("keys:priorityHint")}
            error={fields.priority}
            control={(props) => (
              <input
                {...props}
                name="priority"
                type="number"
                step={1}
                min={-(2 ** 31)}
                max={2 ** 31 - 1}
                required
                value={priority}
                disabled={busy}
                onChange={(event) => setPriority(event.target.value)}
              />
            )}
          />
          <Field
            label={t("keys:cap")}
            hint={t("keys:optionalCap")}
            error={fields.monthly_cap_usd}
            control={(props) => (
              <div>
                <input
                  {...props}
                  name="monthly_cap_usd"
                  inputMode="decimal"
                  maxLength={128}
                  value={cap}
                  disabled={busy}
                  onChange={(event) => setCap(event.target.value)}
                />
                <ul className={styles.prices}>
                  {tiers.map((tier) => (
                    <li key={tier}>
                      <TierName tier={tier} /> ·{" "}
                      {!models[tier].trim()
                        ? t("keys:noModel")
                        : models[tier].trim() !== saved?.tier_models?.[tier]
                          ? t("keys:priceAfterSave")
                          : saved.priced[tier]
                            ? t("keys:priced")
                            : t("keys:unpriced")}
                    </li>
                  ))}
                </ul>
                {hasUnpricedModel && <p>{t("keys:unpricedCap")}</p>}
                {saved?.cap_unreliable && <p>{t("keys:unreliableCap")}</p>}
                {cap && <p>{t("keys:capInFlight")}</p>}
              </div>
            )}
          />
          {saved && (
            <Field
              label={t("keys:enabled")}
              error={fields.status}
              control={(props) => (
                <input
                  {...props}
                  name="status"
                  type="checkbox"
                  checked={enabled}
                  disabled={busy}
                  onChange={(event) => setEnabled(event.target.checked)}
                />
              )}
            />
          )}
        </FormSection>
      )}
      {saveError && <Notice tone="warning">{saveError.message}</Notice>}
      <div className={styles.results}>
        {tiers.map((tier) => {
          const result = results[tier];
          return (
            result && (
              <ResultRow
                key={tier}
                id={id + tier}
                tier={tier}
                model={testModels[tier]}
                result={result}
                compact={setup}
              />
            )
          );
        })}
      </div>
      <div className={styles.actions}>
        {!setup && saved && (!replacing || !enabled) && (
          <button type="submit" disabled={busy} value="save">
            {t("keys:saveOnly")}
          </button>
        )}
        {canTest && (
          <button type="submit" disabled={busy} value="test">
            {t("keys:saveTest")}
          </button>
        )}
        {canTest && <span>{t("keys:billing")}</span>}
        {busy && <span role="status">{t("patterns:saving")}</span>}
      </div>
    </form>
  );
}
