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
import { ApiError } from "../api/errors";
import type { components } from "../api/schema";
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
import { AuthScreen } from "./AuthScreen";
import { Notices } from "./Notices";
import { ProjectScope } from "./ProjectScope";
import { RenderBoundary } from "./RenderBoundary";
import { ApiContext } from "./api-context";
import { lastOpenedProject, projectPath } from "./last-project";
import { NotifyContext } from "./notifications";
import type { Notice, Notify } from "./notifications";
import { screenPattern, setupRoute, shellRoutes } from "./routes";
import type { User } from "./session-types";
import { watchSetupToken } from "./setup-token";
import type { SetupToken } from "./setup-token";
import { FeatureStatesContext, useSessionFeatures } from "./useFeatures";
import { UserContext } from "./user-context";
import styles from "./App.module.css";

const projectsPath = "/projects";
const publicPaths = new Set(["/login", "/password", "/setup", "/"]);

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

function SignOut({ perform }: { perform: () => Promise<void> }) {
  const { t } = useTranslation();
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
        {t("auth:signOut")}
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
  const location = useLocation();
  const navigate = useNavigate();
  const [user, setUser] = useState<User | null>(null);
  const [signOutDrafts, setSignOutDrafts] = useState<Draft[]>();
  const [signOutUnsafe, setSignOutUnsafe] = useState(false);
  const [signOutBusy, setSignOutBusy] = useState(false);
  const [signOutError, setSignOutError] = useState<string>();
  const backToDrafts = useRef<HTMLButtonElement>(null);
  const identity = useRef<User | null>(null);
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

  function changeSession(nextUser: User | null) {
    if (nextUser || identity.current) setSetupCompleted(false);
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
          changeSession(null);
          void language.changeLanguage(initialLocale);
        } else if (
          error.status === 403 &&
          error.code === "auth.password_change_required"
        ) {
          const current = identity.current;
          if (current) {
            rememberAddress(current.id);
            const restricted = { ...current, must_change_password: true };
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
  const featureStates = useSessionFeatures(
    api,
    ready && !originMismatch && !startupError ? user : null,
  );
  const [setupCompleted, setSetupCompleted] = useState(false);
  const [, setSetupLinkVersion] = useState(0);
  const [dismissedSetupFor, setDismissedSetupFor] = useState<string>();

  useEffect(
    () =>
      watchSetupToken(setupToken, () =>
        setSetupLinkVersion((value) => value + 1),
      ),
    [setupToken],
  );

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
        if (!metadata?.setup_required) {
          if (
            setupToken.current &&
            routePath(currentLocation.current.pathname) === "/setup"
          )
            setSetupCompleted(true);
          setupToken.current = undefined;
        }
        const { data } = await api.GET("/api/auth/me", {
          signal,
          cache: "no-store",
        });
        if (signal.aborted || !data) return;
        await language.changeLanguage(data.locale);
        if (!signal.aborted) {
          if (data.must_change_password) rememberAddress(data.id);
          identity.current = data;
          setUser(data);
        }
      } catch (failure) {
        if (signal.aborted) return;
        if (!(failure instanceof ApiError)) throw failure;
        if (failure.code !== "auth.authentication_required")
          setStartupError(failure);
      } finally {
        if (!signal.aborted) setReady(true);
      }
    }

    void bootstrap();
    return () => controller.abort();
  }, [api, attempt, language, setupToken]);

  useEffect(() => {
    // A 401 can save a new return address before this render's effect runs.
    if (
      user &&
      identity.current === user &&
      !user.must_change_password &&
      !publicPaths.has(routePath(location.pathname))
    ) {
      address.current = undefined;
    }
  }, [user, location.pathname]);

  async function signIn(email: string, password: string) {
    const { data } = await api.POST("/api/auth/login", {
      body: { email, password },
    });
    if (data) {
      const remembered = address.current;
      address.current =
        remembered && (!remembered.userId || remembered.userId === data.id)
          ? { ...remembered, userId: data.id }
          : undefined;
      await language.changeLanguage(data.locale);
      changeSession(data);
    }
  }

  async function changePassword(
    current_password: string,
    new_password: string,
  ) {
    await api.POST("/api/auth/password", {
      body: { current_password, new_password },
    });
    const current = identity.current;
    if (!current) return;
    const destination =
      address.current?.userId === current.id
        ? address.current.path
        : sessionHome(current.id);
    address.current = undefined;
    const unrestricted = { ...current, must_change_password: false };
    identity.current = unrestricted;
    setUser(unrestricted);
    void navigate(destination, { replace: true });
  }

  async function completeSignOut() {
    await api.POST("/api/auth/logout");
    address.current = undefined;
    changeSession(null);
    void language.changeLanguage(initialLocale);
    void navigate("/login", { replace: true });
  }

  async function accountReady(account: User) {
    setupToken.current = undefined;
    await language.changeLanguage(account.locale);
    changeSession(account);
  }

  async function returnToSignIn() {
    const { data: metadata } = await api.GET("/api/meta", {
      cache: "no-store",
    });
    if (metadata?.setup_required) {
      setupToken.current = undefined;
      setMeta(metadata);
      return;
    }
    try {
      const probe = createApi(
        language,
        () => {},
        undefined,
        () => session.current!.signal,
      );
      const { data: account } = await probe.GET("/api/auth/me", {
        cache: "no-store",
      });
      if (account) {
        await accountReady(account);
        setMeta(metadata);
        return;
      }
    } catch (error) {
      if (
        !(error instanceof ApiError) ||
        error.code !== "auth.authentication_required"
      )
        throw error;
    }
    setupToken.current = undefined;
    setMeta(metadata);
    setSetupCompleted(true);
    void navigate("/login", { replace: true });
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

    if (user?.must_change_password) {
      return pathname === "/password" ? (
        <>
          <AccountHeader />
          <Main flush>
            <AuthScreen
              key="forced"
              mode="password"
              submit={changePassword}
              signOut={<SignOut perform={signOut} />}
            />
          </Main>
        </>
      ) : (
        <Navigate replace to="/password" />
      );
    }

    const setup = setupRoute();
    const setupRequired = meta?.setup_required;
    if (setup && pathname === setup.path && (user || setupRequired)) {
      return (
        <UserContext.Provider value={user}>
          <RenderBoundary>
            <setup.Screen
              user={user}
              token={setupToken}
              accountReady={accountReady}
              returnToSignIn={returnToSignIn}
              dismissOffer={() => setDismissedSetupFor(user?.id)}
            />
          </RenderBoundary>
        </UserContext.Provider>
      );
    }

    if (!user) {
      if (setupRequired) {
        return pathname === "/setup" ? (
          <Main>
            <EmptyState
              title={t("shell:setup")}
              description={t("shell:setupHelp")}
            />
          </Main>
        ) : (
          <Navigate replace to="/setup" />
        );
      }

      return pathname === "/login" ? (
        <>
          <AccountHeader />
          <Main flush>
            <AuthScreen
              mode="login"
              submit={signIn}
              sessionEnded={Boolean(address.current?.userId)}
              setupCompleted={setupCompleted}
            />
          </Main>
        </>
      ) : (
        <Navigate replace to="/login" />
      );
    }

    if (pathname !== "/password" && publicPaths.has(pathname)) {
      const destination =
        address.current?.userId === user.id
          ? address.current.path
          : sessionHome(user.id);
      return <Navigate replace to={destination} />;
    }

    const projectId = matchPath("/p/:project/*", pathname)?.params.project;
    const pattern =
      pathname === "/password" ? pathname : screenPattern(pathname);
    const content =
      pathname === "/password" ? (
        <AuthScreen mode="password" submit={changePassword} />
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
          showStatus={pathname !== "/password"}
          signOut={<SignOut perform={signOut} />}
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
          {setup &&
            dismissedSetupFor !== user?.id &&
            pathname === "/projects" && (
              <setup.Offer dismiss={() => setDismissedSetupFor(user?.id)} />
            )}
          <Main pattern={pattern} flush={pathname === "/password"}>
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
          <FeatureStatesContext.Provider value={featureStates}>
            {screen()}
          </FeatureStatesContext.Provider>
        </PricingDateContext.Provider>
      </NotifyContext.Provider>
      {signOutDrafts && (
        <Dialog
          open
          busy={signOutBusy}
          initialFocus={backToDrafts}
          title={t("drafts:signOutTitle")}
          description={
            signOutUnsafe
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
                {t("drafts:keepAndSignOut")}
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
          user && !user.must_change_password && !originMismatch ? notices : []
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
