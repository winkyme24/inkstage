import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { i18n } from "i18next";
import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { I18nextProvider, useTranslation } from "react-i18next";
import {
  Link,
  matchPath,
  Navigate,
  Route,
  Routes,
  useLocation,
  useNavigate,
} from "react-router";
import { createApi } from "../api/client";
import type { Api } from "../api/client";
import { ApiError } from "../api/errors";
import type { components } from "../api/schema";
import { saveSessionKey, SESSION_KEY_HEADER } from "../api/session-key";
import { Dialog } from "../shared/Dialog";
import { getDraftStore } from "../shared/draft-store";
import type { Draft } from "../shared/draft-store";
import { Notice as InlineNotice } from "../shared/Notice";
import { PricingDateContext } from "../shared/pricing-date";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  StatusFrame,
} from "../shared/RegionStates";
import { WarningMark } from "../shared/WarningMark";
import { AccountHeader, AppFrame } from "./AppFrame";
import { AuthScreen, PasswordSettingsScreen } from "./AuthScreen";
import { Notices } from "./Notices";
import { ProjectScope } from "./ProjectScope";
import { RenderBoundary } from "./RenderBoundary";
import { ApiContext } from "./api-context";
import { lastOpenedProject, projectPath } from "./last-project";
import { NotifyContext } from "./notifications";
import type { Notice, Notify } from "./notifications";
import { screenPattern, setupRoute, shellRoutes } from "./routes";
import type { SessionUser } from "./session-types";
import { watchSetupToken } from "./setup-token";
import type { SetupToken } from "./setup-token";
import { registeredSignIn } from "./sign-in";
import { FeatureStatesContext, useSessionFeatures } from "./useFeatures";
import { UserContext } from "./user-context";
import styles from "./App.module.css";

const projectsPath = "/projects";
const publicPaths = new Set(["/login", "/password", "/setup", "/"]);

async function keepSession(language: i18n, key: string) {
  if (saveSessionKey(key)) return true;
  const cleanup = createApi(language, () => {});
  try {
    // The issued key is still in memory even though storage rejected it.
    await cleanup.DELETE("/api/local/session", {
      params: { query: { lock: false } },
      headers: { [SESSION_KEY_HEADER]: key },
      keepalive: true,
    });
  } catch (failure) {
    if (!(failure instanceof ApiError)) throw failure;
  }
  return false;
}

function routePath(pathname: string) {
  return pathname.replace(/\/+$/u, "") || "/";
}

function noticeScreen({
  pathname,
  search,
}: {
  pathname: string;
  search: string;
}) {
  return routePath(pathname) + search;
}

function focusMain() {
  document.getElementById("main")?.focus();
}

type ReturnAddress = { path: string; userId?: string };

function SignOut({
  labelKey,
  perform,
}: {
  labelKey?: string;
  perform: () => Promise<void>;
}) {
  const { t, i18n } = useTranslation();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<ApiError>();

  async function signOut() {
    if (pending) return;
    setPending(true);
    setError(undefined);
    try {
      await perform();
    } catch (failure) {
      if (failure instanceof DOMException && failure.name === "AbortError")
        return;
      if (!(failure instanceof ApiError)) throw failure;
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  return (
    <div>
      <button
        type="button"
        aria-disabled={pending}
        onClick={() => void signOut()}
      >
        {labelKey ? i18n.getFixedT(i18n.language)(labelKey) : t("auth:signOut")}
      </button>
      {error && (
        <p role="alert">
          <WarningMark />
          {error.message}
        </p>
      )}
    </div>
  );
}

function RegisteredScreen({ pattern }: { pattern: string }) {
  const { t } = useTranslation();
  return (
    <RenderBoundary key={pattern}>
      <Routes>
        {shellRoutes().map(({ path, Component }) => (
          <Route key={path} path={path} element={<Component />} />
        ))}
        <Route
          path="*"
          element={
            <StatusFrame>
              <EmptyState
                title={t("shell:notFound")}
                description={t("shell:notFoundHelp")}
                actions={<Link to={projectsPath}>{t("shell:projects")}</Link>}
              />
            </StatusFrame>
          }
        />
      </Routes>
    </RenderBoundary>
  );
}

function Main({
  children,
  pattern,
  flush = false,
}: {
  children: ReactNode;
  pattern?: string;
  flush?: boolean;
}) {
  const main = useRef<HTMLElement>(null);
  const { pathname } = useLocation();
  const focusKey = pattern ?? pathname;
  useEffect(() => {
    main.current?.focus();
  }, [focusKey]);
  return (
    <main
      ref={main}
      id="main"
      tabIndex={-1}
      className={flush ? styles.flushMain : styles.main}
    >
      {children}
    </main>
  );
}

function OriginError({ publicUrl }: { publicUrl?: string | null }) {
  const { t } = useTranslation();
  let address: URL | undefined;
  if (publicUrl) {
    try {
      const url = new URL(publicUrl);
      if (url.protocol === "https:" || url.protocol === "http:") address = url;
    } catch {
      // A missing or invalid configured URL cannot serve as a recovery link.
    }
  }
  return (
    <ErrorState message={t("shell:wrongAddress")}>
      {address && (
        <p>
          <a href={address.href}>{address.origin}</a>
        </p>
      )}
    </ErrorState>
  );
}

function sessionHome(userId: string) {
  const projectId = lastOpenedProject(userId);
  return projectId ? projectPath(projectId) : projectsPath;
}

function SessionFeatures({
  api,
  user,
  children,
}: {
  api: Api;
  user: SessionUser | null;
  children: ReactNode;
}) {
  const states = useSessionFeatures(api, user);
  return (
    <FeatureStatesContext.Provider value={states}>
      {children}
    </FeatureStatesContext.Provider>
  );
}

function Shell({
  language,
  initialLocale,
  cache,
  setupToken,
}: {
  language: i18n;
  initialLocale: string;
  cache: QueryClient;
  setupToken: SetupToken;
}) {
  const { t } = useTranslation();
  const signIn = registeredSignIn();
  const location = useLocation();
  const navigate = useNavigate();
  const [user, setUser] = useState<SessionUser | null>(null);
  const [signOutDrafts, setSignOutDrafts] = useState<Draft[]>();
  const [signOutUnsafe, setSignOutUnsafe] = useState(false);
  const [signOutBusy, setSignOutBusy] = useState(false);
  const [signOutError, setSignOutError] = useState<string>();
  const backToDrafts = useRef<HTMLButtonElement>(null);
  const identity = useRef<SessionUser | null>(null);
  const session = useRef<AbortController | null>(null);
  session.current ??= new AbortController();
  const address = useRef<ReturnAddress | undefined>(undefined);
  const currentLocation = useRef(location);
  currentLocation.current = location;
  const [originMismatch, setOriginMismatch] = useState(false);
  const [notices, setNotices] = useState<Notice[]>([]);
  const noticeId = useRef(0);
  const notify = useMemo<Notify>(() => {
    function publish(details: Omit<Notice, "id">) {
      const notice = { ...details, id: ++noticeId.current };
      setNotices((current) => [
        ...(notice.undo ? current : current.filter((item) => item.undo)),
        notice,
      ]);
    }
    return {
      saved: () =>
        publish({
          message: t("shell:saved"),
          savedOn: noticeScreen(currentLocation.current),
        }),
      adopted: (undo) => publish({ message: t("shell:adopted"), undo }),
      // Calls throw to their caller. A notice is opt-in when it owns the error.
      couldNotSave: (error) => {
        if (
          error?.code === "auth.authentication_required" ||
          error?.code === "auth.password_change_required" ||
          error?.code === "auth.origin_not_allowed"
        )
          return;
        publish({
          message: error?.message ?? t("shell:couldNotSave"),
          failure: true,
        });
      },
    };
  }, [t]);
  const [attempt, setAttempt] = useState(0);
  const [startupError, setStartupError] = useState<ApiError>();
  const [ready, setReady] = useState(false);

  function rememberAddress(userId?: string) {
    const { pathname, search, hash } = currentLocation.current;
    if (publicPaths.has(routePath(pathname)) || !/^\/(?![\\/])/u.test(pathname))
      return;
    address.current = { path: pathname + search + hash, userId };
  }

  function changeSession(nextUser: SessionUser | null) {
    session.current?.abort();
    session.current = new AbortController();
    cache.clear();
    identity.current = nextUser;
    setUser(nextUser);
    setSignOutDrafts(undefined);
    setNotices([]);
  }

  const [api] = useState(() =>
    createApi(
      language,
      (error) => {
        if (
          error.status === 401 &&
          error.code === "auth.authentication_required"
        ) {
          const formerUser = identity.current;
          if (formerUser || !address.current) rememberAddress(formerUser?.id);
          if (signIn) saveSessionKey(null);
          changeSession(null);
          void language.changeLanguage(initialLocale);
        } else if (
          error.status === 403 &&
          error.code === "auth.password_change_required"
        ) {
          const current = identity.current;
          if (current) {
            rememberAddress(current.id);
            const restricted = { ...current, password_change_required: true };
            identity.current = restricted;
            setUser(restricted);
          }
        } else if (
          error.status === 403 &&
          error.code === "auth.origin_not_allowed"
        ) {
          setOriginMismatch(true);
        }
      },
      undefined,
      () => session.current!.signal,
    ),
  );

  const [meta, setMeta] = useState<components["schemas"]["MetaResponse"]>();
  const [challenge, setChallenge] = useState<string>();
  const [showAdoptedPassword, setShowAdoptedPassword] = useState(false);
  const [storageUnavailable, setStorageUnavailable] = useState(false);
  const exchange = useRef<{
    token: string;
    result: Promise<components["schemas"]["SessionOutput"] | undefined>;
  }>(undefined);

  useEffect(() => {
    if (signIn) return;
    return watchSetupToken(setupToken, () => {
      setAttempt((value) => value + 1);
    });
  }, [setupToken, signIn]);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;

    async function bootstrap() {
      try {
        const { data: metadata } = await api.GET("/api/meta", {
          signal,
          cache: "no-store",
        });
        if (signal.aborted) return;
        setMeta(metadata);
        const probe = createApi(language, () => {});
        const token = signIn ? undefined : setupToken.current;
        if (token) {
          if (exchange.current?.token !== token) {
            exchange.current = {
              token,
              result: probe
                .POST("/api/local/session", { body: { token } })
                .then(
                  ({ data }) => data,
                  (failure: unknown) => {
                    if (
                      failure instanceof ApiError &&
                      failure.code === "auth.local_token_invalid"
                    )
                      return undefined;
                    throw failure;
                  },
                ),
            };
          }
          const handoff = await exchange.current.result;
          if (signal.aborted) return;
          if (handoff?.challenge) {
            setChallenge(handoff.challenge);
            setShowAdoptedPassword(Boolean(handoff.show_adopted_password));
          }
          if (handoff?.session_key) {
            const stored = await keepSession(language, handoff.session_key);
            if (signal.aborted) return;
            setStorageUnavailable(!stored);
          }
        }
        const account = await probe.GET("/api/current-user", { signal }).then(
          ({ data }) => data,
          (failure: unknown) => {
            if (
              failure instanceof ApiError &&
              failure.code === "auth.authentication_required"
            )
              return undefined;
            throw failure;
          },
        );
        if (signal.aborted) return;
        if (!account) {
          if (signIn) saveSessionKey(null);
          if (identity.current) changeSession(null);
          return;
        }
        if (signIn || !account.first_run)
          await language.changeLanguage(account.locale);
        if (!signal.aborted) {
          if (
            (signIn || !account.password_change_required) &&
            address.current?.userId &&
            address.current.userId !== account.id
          ) {
            address.current = undefined;
            void navigate(sessionHome(account.id), { replace: true });
          } else if (account.password_change_required)
            rememberAddress(account.id);
          if (signIn && identity.current?.id !== account.id)
            changeSession(account);
          else {
            identity.current = account;
            setUser(account);
          }
        }
      } catch (failure) {
        if (signal.aborted) return;
        if (!(failure instanceof ApiError)) throw failure;
        if (failure.code === "auth.origin_not_allowed") {
          setOriginMismatch(true);
        } else if (
          ![
            "auth.authentication_required",
            "auth.local_token_invalid",
          ].includes(failure.code)
        )
          setStartupError(failure);
      } finally {
        if (!signal.aborted) {
          if (!signIn) {
            setupToken.current = undefined;
            exchange.current = undefined;
          }
          setReady(true);
        }
      }
    }

    void bootstrap();
    return () => controller.abort();
  }, [api, attempt, language, setupToken, signIn]);

  useEffect(() => {
    // A 401 can save a new return address before this render's effect runs.
    if (
      user &&
      identity.current === user &&
      !user.password_change_required &&
      !publicPaths.has(routePath(location.pathname))
    ) {
      address.current = undefined;
    }
  }, [user, location.pathname]);

  async function unlock(password: string) {
    try {
      const { data } = await api.POST("/api/local/session/password", {
        body: { password, challenge },
      });
      if (data?.session_key) {
        const stored = await keepSession(language, data.session_key);
        setStorageUnavailable(!stored);
        if (stored) setAttempt((value) => value + 1);
      }
      setChallenge(undefined);
      setShowAdoptedPassword(false);
    } catch (failure) {
      if (
        !(failure instanceof ApiError) ||
        failure.code !== "auth.local_token_invalid"
      )
        throw failure;
      setChallenge(undefined);
      setShowAdoptedPassword(false);
    }
  }

  async function changePassword(
    current_password: string,
    new_password: string | null,
  ) {
    const { data } = await api.PUT("/api/local/password", {
      body: { current_password, new_password },
    });
    const current = identity.current;
    if (!current) return;
    if (data) cache.setQueryData(["local-settings"], data);
    const destination =
      address.current?.userId === current.id
        ? address.current.path
        : sessionHome(current.id);
    address.current = undefined;
    const unrestricted = {
      ...current,
      password_change_required: false,
      start_password_set: data?.password_set ?? new_password !== null,
    };
    identity.current = unrestricted;
    setUser(unrestricted);
    void navigate(destination, { replace: true });
  }

  async function completeSignOut() {
    if (signIn) {
      await signIn.signOut.perform(api);
      address.current = undefined;
      saveSessionKey(null);
      changeSession(null);
      void language.changeLanguage(initialLocale);
      void navigate("/", { replace: true });
      return;
    }
    const current = identity.current;
    const { data } = await api.DELETE("/api/local/session");
    address.current = undefined;
    if (data && current) rememberAddress(current.id);
    saveSessionKey(null);
    setChallenge(data?.challenge ?? undefined);
    setShowAdoptedPassword(false);
    changeSession(null);
    if (!data) void language.changeLanguage(initialLocale);
    void navigate("/", { replace: true });
  }

  async function finishSetup() {
    const current = identity.current;
    if (!current?.first_run) return;
    await api.POST(
      signIn ? "/api/current-user/setup-complete" : "/api/local/setup-complete",
    );
    if (identity.current !== current) return;
    const finished = { ...current, first_run: false };
    identity.current = finished;
    setUser(finished);
  }

  async function signOut() {
    const current = identity.current;
    if (!current) return;
    const store = await getDraftStore();
    const remaining = await store.flush(current.id, api);
    if (identity.current?.id !== current.id) return;
    if (remaining.length) {
      setSignOutError(undefined);
      setSignOutUnsafe(store.isUnsafe());
      setSignOutDrafts(remaining);
      return;
    }
    await completeSignOut();
  }

  async function confirmSignOut() {
    if (signOutBusy) return;
    setSignOutBusy(true);
    setSignOutError(undefined);
    try {
      await completeSignOut();
    } catch (error) {
      if (error instanceof ApiError) setSignOutError(error.message);
      else if (!(error instanceof DOMException && error.name === "AbortError"))
        throw error;
    } finally {
      setSignOutBusy(false);
    }
  }

  function refreshSession() {
    setReady(false);
    setAttempt((count) => count + 1);
  }

  function acceptSignIn(key: string | null) {
    if (!saveSessionKey(key)) return false;
    refreshSession();
    return true;
  }

  function screen() {
    const pathname = routePath(location.pathname);

    if (originMismatch)
      return (
        <Main key="origin-error">
          <OriginError publicUrl={meta?.public_url} />
        </Main>
      );
    if (!ready)
      return (
        <Main>
          <LoadingState />
        </Main>
      );
    if (startupError)
      return (
        <Main>
          <ErrorState
            message={startupError.message}
            retry={() => {
              focusMain();
              setReady(false);
              setStartupError(undefined);
              setAttempt((count) => count + 1);
            }}
          />
        </Main>
      );

    if (!user) {
      return (
        <>
          <AccountHeader />
          <Main flush>
            {signIn ? (
              <signIn.Screen signedIn={acceptSignIn} />
            ) : (
              <AuthScreen
                mode={
                  !storageUnavailable && (challenge || meta?.network_password)
                    ? "unlock"
                    : "shortcut"
                }
                submit={unlock}
                showAdoptedPassword={showAdoptedPassword}
              />
            )}
          </Main>
        </>
      );
    }

    if (!signIn && user.password_change_required) {
      return pathname === "/password" ? (
        <>
          <AccountHeader />
          <Main flush>
            <AuthScreen
              key="forced"
              mode="forced"
              submit={changePassword}
              signOut={user.start_password_set && <SignOut perform={signOut} />}
            />
          </Main>
        </>
      ) : (
        <Navigate replace to="/password" />
      );
    }

    const content = signedInScreen(pathname, user);
    if (!signIn) return content;

    const { Gate } = signIn;
    const workspace = (
      <SessionFeatures api={api} user={user}>
        {content}
      </SessionFeatures>
    );
    return Gate ? (
      <UserContext.Provider value={user}>
        <Gate
          key={user.id}
          user={user}
          refresh={refreshSession}
          signOut={
            <SignOut perform={signOut} labelKey={signIn.signOut.labelKey} />
          }
        >
          {workspace}
        </Gate>
      </UserContext.Provider>
    ) : (
      workspace
    );
  }

  function signedInScreen(pathname: string, user: SessionUser) {
    const setup = setupRoute();
    if (setup && pathname === setup.path) {
      return (
        <UserContext.Provider value={user}>
          <RenderBoundary>
            <setup.Screen user={user} finish={finishSetup} />
          </RenderBoundary>
        </UserContext.Provider>
      );
    }

    if (setup && user.first_run) return <Navigate replace to="/setup" />;

    const passwordPage = !signIn && pathname === "/password";
    if (!passwordPage && publicPaths.has(pathname)) {
      const destination =
        address.current?.userId === user.id
          ? address.current.path
          : sessionHome(user.id);
      return <Navigate replace to={destination} />;
    }

    const projectId = matchPath("/p/:project/*", pathname)?.params.project;
    const pattern = passwordPage ? pathname : screenPattern(pathname);
    const content = passwordPage ? (
      <PasswordSettingsScreen submit={changePassword} />
    ) : (
      <RegisteredScreen pattern={pattern} />
    );
    function frame(
      region: ReactNode,
      title?: ReactNode,
      projectMissing = false,
    ) {
      return (
        <AppFrame
          projectLabel={title}
          projectMissing={projectMissing}
          showStatus={!passwordPage}
          signOut={
            (signIn || user.start_password_set) && (
              <SignOut perform={signOut} labelKey={signIn?.signOut.labelKey} />
            )
          }
          accountHint={setup?.AccountHint}
          savedRevision={
            notices.find((notice) => notice.savedOn === noticeScreen(location))
              ?.id
          }
          clearReceipt={() =>
            setNotices((current) =>
              current.some((notice) => notice.savedOn)
                ? current.filter((notice) => !notice.savedOn)
                : current,
            )
          }
        >
          <Main pattern={pattern} flush={passwordPage}>
            {region}
          </Main>
        </AppFrame>
      );
    }

    return (
      <UserContext.Provider value={user}>
        {projectId ? (
          <ProjectScope projectId={projectId} frame={frame}>
            {content}
          </ProjectScope>
        ) : (
          frame(content)
        )}
      </UserContext.Provider>
    );
  }

  const activeNoticeScreen = noticeScreen(location);
  useEffect(() => {
    setNotices((current) =>
      current.some(
        (notice) => notice.savedOn && notice.savedOn !== activeNoticeScreen,
      )
        ? current.filter(
            (notice) =>
              !notice.savedOn || notice.savedOn === activeNoticeScreen,
          )
        : current,
    );
  }, [activeNoticeScreen]);

  function dismissNotice(id: number) {
    document.getElementById("main")?.focus({ preventScroll: true });
    setNotices((current) => current.filter((notice) => notice.id !== id));
  }

  async function undoNotice(notice: Notice) {
    const signal = session.current?.signal;
    dismissNotice(notice.id);
    try {
      await notice.undo?.();
    } catch (error) {
      if (
        signal?.aborted ||
        (error instanceof DOMException && error.name === "AbortError")
      )
        return;
      notify.couldNotSave(error instanceof ApiError ? error : undefined);
    }
  }

  return (
    <ApiContext.Provider value={api}>
      <NotifyContext.Provider value={notify}>
        <PricingDateContext.Provider
          value={meta?.official_prices_as_of ?? null}
        >
          {signIn ? (
            screen()
          ) : (
            <SessionFeatures
              api={api}
              user={ready && !originMismatch && !startupError ? user : null}
            >
              {screen()}
            </SessionFeatures>
          )}
        </PricingDateContext.Provider>
      </NotifyContext.Provider>
      {signOutDrafts && (
        <Dialog
          open
          busy={signOutBusy}
          initialFocus={backToDrafts}
          title={t("drafts:signOutTitle")}
          description={
            signIn
              ? signOutUnsafe
                ? t("drafts:leaveSessionUnsafeHelp")
                : t("drafts:leaveSessionHelp")
              : signOutUnsafe
                ? t("drafts:signOutUnsafeHelp")
                : t("drafts:signOutHelp")
          }
          onOpenChange={(open) => {
            if (!open) setSignOutDrafts(undefined);
          }}
          actions={
            <>
              <button
                ref={backToDrafts}
                type="button"
                disabled={signOutBusy}
                onClick={() => setSignOutDrafts(undefined)}
              >
                {t("drafts:goBack")}
              </button>
              <button
                type="button"
                disabled={signOutBusy}
                onClick={() => void confirmSignOut()}
              >
                {signIn
                  ? t("drafts:keepAndLeaveSession")
                  : t("drafts:keepAndSignOut")}
              </button>
            </>
          }
        >
          <ul>
            {signOutDrafts.map((draft) => (
              <li key={draft.version}>{draft.title}</li>
            ))}
          </ul>
          {signOutUnsafe && (
            <InlineNotice tone="warning">
              {t("drafts:signOutVolatile")}
            </InlineNotice>
          )}
          {signOutError && (
            <InlineNotice tone="warning">{signOutError}</InlineNotice>
          )}
        </Dialog>
      )}
      <Notices
        notices={
          user && !user.password_change_required && !originMismatch
            ? notices
            : []
        }
        dismiss={dismissNotice}
        undo={(notice) => void undoNotice(notice)}
      />
    </ApiContext.Provider>
  );
}

export function App({
  language,
  setupToken,
}: {
  language: i18n;
  setupToken?: SetupToken;
}) {
  const [initialLocale] = useState(language.language);
  const [token] = useState<SetupToken>(
    () => setupToken ?? { current: undefined },
  );
  const [cache] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { networkMode: "always", retry: false },
          mutations: { networkMode: "always", retry: false },
        },
      }),
  );
  return (
    <I18nextProvider i18n={language}>
      <QueryClientProvider client={cache}>
        <RenderBoundary>
          <Shell
            language={language}
            initialLocale={initialLocale}
            cache={cache}
            setupToken={token}
          />
        </RenderBoundary>
      </QueryClientProvider>
    </I18nextProvider>
  );
}
