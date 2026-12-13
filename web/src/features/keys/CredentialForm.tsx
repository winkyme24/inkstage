import { useEffect, useId, useRef, useState } from "react";
import type { FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, fieldErrors } from "../../api/errors";
import { Field } from "../../shared/Fields";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { Notice } from "../../shared/Notice";
import { UnsettledCalls } from "../../shared/UnsettledCalls";
import { WarningMark } from "../../shared/WarningMark";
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
  test: (
    id: string,
    model: string,
    signal?: AbortSignal,
  ) => Promise<PlaygroundResult>;
  onChanged?: () => void;
  onBusyChange?: (busy: boolean) => void;
  onComplete?: (
    credential: Credential,
    tested: boolean,
    passed: boolean,
  ) => void;
  onSaved?: (credential: Credential) => void;
  onDirtyChange?: (dirty: boolean) => void;
  onReplace?: () => void;
  onClose?: () => void;
  missing?: boolean;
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
  onSaved,
  onDirtyChange,
  onReplace,
  onClose,
  missing,
}: CredentialFormProps) {
  const { t, i18n } = useTranslation();
  const id = useId();
  const form = useRef<HTMLFormElement>(null);
  const secret = useRef<HTMLInputElement>(null);
  const serviceChoice = useRef<HTMLSelectElement>(null);
  const resultRegion = useRef<HTMLDivElement>(null);
  const resultArea = useRef<HTMLDivElement>(null);
  const activeTest = useRef<AbortController | null>(null);
  const mounted = useRef(false);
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
  const editedModels = useRef(new Set<Tier>());
  const [priority, setPriority] = useState(String(credential?.priority ?? 0));
  const [cap, setCap] = useState(credential?.monthly_cap_usd ?? "");
  const [enabled, setEnabled] = useState(credential?.status !== "disabled");
  const [busy, setBusy] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testFinished, setTestFinished] = useState(false);
  const [invalidModels, setInvalidModels] = useState<
    Partial<Record<Tier, string>>
  >({});
  const [saveError, setSaveError] = useState<ApiError>();
  const [results, setResults] = useState<Partial<Record<Tier, TestResult>>>({});
  const [testModels, setTestModels] = useState(models);

  const bothPassed =
    testFinished && tiers.every((tier) => results[tier]?.state === "passed");
  const anyPassed = tiers.some((tier) => results[tier]?.state === "passed");
  const rejectedTier = tiers.find((tier) => {
    const result = results[tier];
    return result?.state === "failed" && result.rejected;
  });
  const needsKey = !saved || replacing;
  const setup = presentation === "setup";
  const TestAction = setup
    ? "button"
    : bothPassed && onClose
      ? QuietAction
      : PrimaryAction;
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
    presetIndex === "" || presetIndex === "manual"
      ? undefined
      : presets[Number(presetIndex)];
  const incomingPresetIndex =
    setup && !saved && setupService && setupService !== "openai_compatible"
      ? presets.findIndex((preset) => preset.provider === setupService)
      : -1;
  const incomingPreset = presets[incomingPresetIndex];

  useEffect(() => {
    if (!incomingPreset) return;
    const index = String(incomingPresetIndex);
    const edited = editedModels.current;
    setPresetIndex(index);
    setSetupService("preset:" + index);
    setLabel(incomingPreset.name);
    setModels((current) => ({
      "text.fast": edited.has("text.fast")
        ? current["text.fast"]
        : (incomingPreset.tier_models["text.fast"] ?? ""),
      "text.strong": edited.has("text.strong")
        ? current["text.strong"]
        : (incomingPreset.tier_models["text.strong"] ?? ""),
    }));
  }, [incomingPreset, incomingPresetIndex]);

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
    mounted.current = true;
    return () => {
      mounted.current = false;
      activeTest.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (testing || testFinished) {
      resultRegion.current?.focus({ preventScroll: true });
      resultArea.current?.scrollIntoView?.({ block: "nearest" });
    }
  }, [testing, testFinished]);

  useEffect(() => {
    if (replacing) secret.current?.focus();
  }, [replacing]);

  useEffect(() => {
    if (setup) serviceChoice.current?.focus();
  }, [setup]);

  function choosePreset(index: string) {
    setPresetIndex(index);
    const preset =
      index === "" || index === "manual" ? undefined : presets[Number(index)];
    if (!preset) return;
    setProvider(preset.provider);
    setBaseUrl(preset.base_url ?? "");
    setModels({
      "text.fast": preset.tier_models["text.fast"] ?? "",
      "text.strong": preset.tier_models["text.strong"] ?? "",
    });
    if (setup || !label.trim()) setLabel(preset.name);
  }

  function chooseSetupService(value: string) {
    editedModels.current = new Set();
    setSetupService(value);
    if (value.startsWith("preset:")) {
      choosePreset(value.slice("preset:".length));
      return;
    }
    const service = providers.find((item) => item === value);
    if (!service) return;
    setPresetIndex("manual");
    setProvider(service);
    setBaseUrl("");
    setModels({ "text.fast": "", "text.strong": "" });
    setLabel(t(`common:codes.Provider.${service}`));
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
    const patch: CredentialPatch = {};
    if (fields.label !== saved.label) patch.label = fields.label;
    if (fields.priority !== saved.priority) patch.priority = fields.priority;
    if (fields.monthly_cap_usd !== saved.monthly_cap_usd)
      patch.monthly_cap_usd = fields.monthly_cap_usd;
    if (
      tiers.some(
        (tier) =>
          fields.tier_models[tier] !== (saved.tier_models?.[tier] ?? ""),
      )
    ) {
      patch.tier_models = { ...credential?.tier_models };
      for (const tier of tiers) {
        if (fields.tier_models[tier] !== (saved.tier_models?.[tier] ?? ""))
          patch.tier_models[tier] = fields.tier_models[tier];
      }
    }
    if (replacing) patch.key = secret.current?.value ?? "";
    if ((saved.status !== "disabled") !== enabled)
      patch.status = enabled ? "active" : "disabled";
    return Object.keys(patch).length > 0
      ? update(saved.id, patch)
      : (credential ?? saved);
  }

  async function runTests(
    row: Credential,
    selected: Record<Tier, string>,
    signal: AbortSignal,
  ) {
    let resultRow = row;
    let passed = false;
    setTestModels(selected);
    setResults({
      "text.fast": { state: "pending" },
      "text.strong": { state: "skipped" },
    });
    for (const tier of tiers) {
      setResults((current) => ({ ...current, [tier]: { state: "pending" } }));
      try {
        const result = await test(row.id, selected[tier], signal);
        if (signal.aborted) break;
        passed = true;
        setResults((current) => ({
          ...current,
          [tier]: {
            state: "passed",
            cost: result.cost_usd,
            proxyReached: result.proxy_reached,
          },
        }));
      } catch (error) {
        if (
          signal.aborted ||
          !(error instanceof ApiError) ||
          error.code.startsWith("auth.")
        )
          break;
        const failure = testFailure(error, i18n);
        setResults((current) => ({
          ...current,
          [tier]: {
            state: "failed",
            reason: failure.reason,
            rejected: failure.rejected,
            proxyFailure: failure.proxyFailure,
            proxyReached:
              typeof error.params.proxy_reached === "boolean"
                ? error.params.proxy_reached
                : undefined,
          },
        }));
        if (failure.rejected) resultRow = { ...row, status: "invalid" };
        if (failure.stop) break;
      }
    }
    return { row: resultRow, passed };
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting.current || composing.current || missing) return;
    const button = (event.nativeEvent as SubmitEvent).submitter;
    const shouldTest = button?.getAttribute("value") === "test";
    if (shouldTest && !canTest) return;
    const invalid: Partial<Record<Tier, string>> = {};
    for (const tier of tiers) {
      if (!models[tier].trim() || /\s/u.test(models[tier].trim()))
        invalid[tier] = t("keys:modelNoSpaces");
    }
    setInvalidModels(invalid);
    const invalidTier = tiers.find((tier) => invalid[tier]);
    if (invalidTier) {
      form.current
        ?.querySelector<HTMLInputElement>(`[name="${invalidTier}"]`)
        ?.focus();
      return;
    }
    submitting.current = true;
    setBusy(true);
    onBusyChange?.(true);
    setSaveError(undefined);
    setResults({});
    setTestFinished(false);
    try {
      let row = await save();
      if (!mounted.current) return;
      if (secret.current) secret.current.value = "";
      dirty.current = false;
      onDirtyChange?.(false);
      setSaved(row);
      setLabel(row.label);
      setModels({
        "text.fast": row.tier_models?.["text.fast"] ?? "",
        "text.strong": row.tier_models?.["text.strong"] ?? "",
      });
      setCap(row.monthly_cap_usd ?? "");
      setPriority(String(row.priority));
      setEnabled(row.status !== "disabled");
      setReplacing(false);
      onChanged?.();
      onSaved?.(row);
      let passed = false;
      if (shouldTest) {
        const controller = new AbortController();
        activeTest.current = controller;
        setBusy(false);
        onBusyChange?.(false);
        setTesting(true);
        const tested = await runTests(
          row,
          {
            "text.fast":
              row.tier_models?.["text.fast"] ?? models["text.fast"].trim(),
            "text.strong":
              row.tier_models?.["text.strong"] ?? models["text.strong"].trim(),
          },
          controller.signal,
        );
        if (!mounted.current || controller.signal.aborted) return;
        row = tested.row;
        passed = tested.passed;
        setSaved(row);
        setTestFinished(true);
      }
      onComplete?.(row, shouldTest, passed);
    } catch (error) {
      if (error instanceof ApiError && apiMessage(error)) {
        setSaveError(error);
        if (
          error.status === 404 ||
          error.code === "network" ||
          error.code === "unexpected"
        )
          onChanged?.();
      }
    } finally {
      if (mounted.current) {
        submitting.current = false;
        setBusy(false);
        setTesting(false);
        onBusyChange?.(false);
      }
      if (activeTest.current) {
        activeTest.current = null;
        onChanged?.();
      }
    }
  }

  return (
    <form
      ref={form}
      className={styles.form}
      data-presentation={presentation}
      onChange={() => {
        dirty.current = true;
        onDirtyChange?.(true);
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
            event.keyCode === 229 ||
            event.target instanceof HTMLInputElement)
        )
          event.preventDefault();
      }}
      onSubmit={(event) => void submit(event)}
    >
      {missing && (
        <Notice tone="warning">{t("keys:removedWhileEditing")}</Notice>
      )}
      <div className={styles.fields}>
        {!saved && (
          <Field
            className={
              presetIndex === "manual" || !presetIndex
                ? styles.fullWidth
                : undefined
            }
            label={setup ? t("keys:provider") : t("keys:preset")}
            hint={
              presetsLoading
                ? t("common:loading")
                : setup
                  ? t("setup:keySkipHelp")
                  : undefined
            }
            error={presetsError}
            control={(props) => (
              <div className={styles.preset}>
                <select
                  {...props}
                  ref={serviceChoice}
                  value={setup ? setupService : presetIndex}
                  disabled={busy || testing}
                  onChange={(event) => {
                    if (setup) chooseSetupService(event.target.value);
                    else choosePreset(event.target.value);
                  }}
                >
                  <option value="" disabled>
                    {t("keys:chooseService")}
                  </option>
                  {presets.map((preset, index) => (
                    <option
                      key={preset.name}
                      value={setup ? "preset:" + index : index}
                    >
                      {preset.name}
                    </option>
                  ))}
                  {setup ? (
                    providers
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
                      ))
                  ) : (
                    <option value="manual">{t("keys:custom")}</option>
                  )}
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
        {(saved || presetIndex !== "") && (
          <>
            {saved ? (
              <Field
                label={t("keys:provider")}
                control={(props) => (
                  <input
                    {...props}
                    className={styles.readOnly}
                    value={
                      setup
                        ? saved.label
                        : t(`common:codes.Provider.${provider}`)
                    }
                    readOnly
                  />
                )}
              />
            ) : (
              !setup &&
              presetIndex === "manual" && (
                <Field
                  label={t("keys:provider")}
                  error={fields.provider}
                  control={(props) => (
                    <select
                      {...props}
                      name="provider"
                      value={provider}
                      disabled={busy || testing}
                      onChange={(event) => {
                        const next = providers.find(
                          (item) => item === event.target.value,
                        );
                        if (next) {
                          setProvider(next);
                          setBaseUrl("");
                          setModels({ "text.fast": "", "text.strong": "" });
                        }
                      }}
                    >
                      {providers.map((item) => (
                        <option key={item} value={item}>
                          {t(`common:codes.Provider.${item}`)}
                        </option>
                      ))}
                    </select>
                  )}
                />
              )
            )}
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
                    disabled={busy || testing}
                    onChange={(event) => setLabel(event.target.value)}
                  />
                )}
              />
            )}
            {provider === "openai_compatible" &&
              (saved ? (
                <Field
                  className={styles.fullWidth}
                  label={t("keys:baseUrl")}
                  hint={setup ? undefined : t("keys:fixedAddress")}
                  control={(props) => (
                    <input
                      {...props}
                      className={styles.readOnly}
                      value={saved.base_url ?? ""}
                      readOnly
                    />
                  )}
                />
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
                      required
                      maxLength={2048}
                      disabled={busy || testing}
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
                    type={
                      globalThis.CSS?.supports?.(
                        "-webkit-text-security",
                        "disc",
                      ) === false
                        ? "password"
                        : "text"
                    }
                    className={styles.secret}
                    autoComplete="off"
                    autoCapitalize="none"
                    spellCheck={false}
                    required
                    maxLength={16384}
                    disabled={busy || testing}
                  />
                )}
              />
            ) : (
              <Field
                className={styles.fullWidth}
                label={t("keys:secret")}
                control={(props) => (
                  <span className={styles.storedKey}>
                    <input
                      {...props}
                      className={styles.readOnly}
                      value={saved.masked_key}
                      readOnly
                      aria-invalid={rejectedTier ? true : undefined}
                      aria-describedby={
                        rejectedTier ? id + rejectedTier : undefined
                      }
                    />
                    <span className={styles.success}>
                      <span aria-hidden="true">✓ </span>
                      {t("patterns:saved")}
                    </span>
                    <button
                      className={styles.textButton}
                      type="button"
                      disabled={busy || testing}
                      onClick={() => {
                        setReplacing(true);
                        setResults({});
                        setTestFinished(false);
                        onReplace?.();
                      }}
                    >
                      {t("keys:replace")}
                    </button>
                  </span>
                )}
              />
            )}
            {tiers.map((tier) => {
              const result = results[tier];
              const failed =
                result?.state === "failed" &&
                !result.rejected &&
                !result.proxyFailure &&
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
                  hint={
                    tier === "text.fast"
                      ? t("keys:fastHelp")
                      : t("keys:strongHelp")
                  }
                  error={
                    invalidModels[tier] ??
                    fields["tier_models." + tier] ??
                    fields.tier_models
                  }
                  control={(props) => (
                    <input
                      {...props}
                      name={tier}
                      required
                      value={models[tier]}
                      disabled={busy || testing}
                      aria-invalid={failed || props["aria-invalid"]}
                      aria-describedby={
                        [props["aria-describedby"], failed && resultId]
                          .filter(Boolean)
                          .join(" ") || undefined
                      }
                      onChange={(event) => {
                        editedModels.current.add(tier);
                        if (tier !== rejectedTier)
                          setResults((current) => ({
                            ...current,
                            [tier]: undefined,
                          }));
                        setInvalidModels((current) => ({
                          ...current,
                          [tier]: undefined,
                        }));
                        setModels((current) => ({
                          ...current,
                          [tier]: event.target.value,
                        }));
                      }}
                    />
                  )}
                />
              );
            })}
            {!setup && (
              <>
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
                      disabled={busy || testing}
                      onChange={(event) => setPriority(event.target.value)}
                    />
                  )}
                />
                <Field
                  label={t("keys:cap")}
                  hint={`${t("keys:optionalCap")} ${t("keys:capInFlight")} ${t("keys:capSettledCosts")}`}
                  error={fields.monthly_cap_usd}
                  control={(props) => (
                    <div>
                      <input
                        {...props}
                        name="monthly_cap_usd"
                        inputMode="decimal"
                        maxLength={128}
                        value={cap}
                        disabled={busy || testing}
                        onChange={(event) => setCap(event.target.value)}
                      />
                    </div>
                  )}
                />
                <div className={styles.fullWidth}>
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
                  {hasUnpricedModel && (
                    <p className={styles.capWarning}>
                      <WarningMark /> {t("keys:unpricedCap")}
                    </p>
                  )}
                  {saved?.cap_unreliable && <p>{t("keys:unreliableCap")}</p>}
                  {saved && saved.unsettled_calls > 0 && (
                    <p>
                      <UnsettledCalls count={saved.unsettled_calls} />
                    </p>
                  )}
                </div>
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
                        disabled={busy || testing}
                        onChange={(event) => setEnabled(event.target.checked)}
                      />
                    )}
                  />
                )}
              </>
            )}
          </>
        )}
      </div>
      {saveError && Object.keys(fields).length === 0 && (
        <Notice tone="warning">{saveError.message}</Notice>
      )}
      <div ref={resultArea} className={styles.resultArea}>
        <div
          ref={resultRegion}
          className={styles.results}
          tabIndex={-1}
          role="region"
          aria-label={t("keys:testResults")}
          aria-live="polite"
        >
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
                />
              )
            );
          })}
          {setup &&
            testFinished &&
            tiers.some((tier) => results[tier]?.state === "failed") && (
              <p className={styles.setupResultHelp}>
                {rejectedTier
                  ? t("setup:keyReplaceHelp")
                  : anyPassed
                    ? t("setup:keyContinueHelp")
                    : t("setup:keyTestFailedHelp")}
              </p>
            )}
        </div>
        <div className={styles.actions}>
          {onClose && !bothPassed && (
            <QuietAction onClick={onClose} disabled={busy}>
              {testFinished ? t("keys:done") : t("patterns:cancel")}
            </QuietAction>
          )}
          {!setup && saved && (!replacing || !enabled) && (
            <QuietAction
              type="submit"
              disabled={busy || testing || missing}
              value="save"
            >
              {t("keys:saveOnly")}
            </QuietAction>
          )}
          {(saved || presetIndex !== "") && canTest && (
            <TestAction
              type="submit"
              disabled={busy || testing || missing}
              value="test"
            >
              {t("keys:saveTest")}
            </TestAction>
          )}
          {onClose && bothPassed && (
            <PrimaryAction onClick={onClose} disabled={busy}>
              {t("keys:done")}
            </PrimaryAction>
          )}
          {(saved || presetIndex !== "") && canTest && (
            <span>{t("keys:billing")}</span>
          )}
          {busy && <span role="status">{t("patterns:saving")}</span>}
        </div>
      </div>
    </form>
  );
}
