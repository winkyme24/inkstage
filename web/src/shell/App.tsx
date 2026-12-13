import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { i18n } from "i18next";
import { useEffect, useRef, useState } from "react";
import { I18nextProvider, useTranslation } from "react-i18next";
import { Link, Navigate, useLocation, useNavigate } from "react-router";
import { createApi } from "../api/client";
import { ApiError } from "../api/errors";
import type { components } from "../api/schema";
import { EmptyState, ErrorState, LoadingState } from "../shared/RegionStates";
import { AccountHeader, AppFrame } from "./AppFrame";
import { AuthScreen } from "./AuthScreen";
import { ProjectsLanding, projectsNavigation } from "./ProjectsLanding";
import { RenderBoundary } from "./RenderBoundary";
import { ApiContext } from "./api-context";
import type { User } from "./session-types";
import styles from "./App.module.css";

const projectsPath = projectsNavigation.route;
const publicPaths = new Set(["/login", "/password", "/setup", "/"]);

function destination(path: unknown): string {
  if (typeof path !== "string" || !/^\/(?![\\/])/u.test(path))
    return projectsPath;
  if (publicPaths.has(path.split(/[?#]/u)[0] ?? "")) return projectsPath;
  return path;
}

function SignOut({ perform }: { perform: () => Promise<void> }) {
  const { t } = useTranslation();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<ApiError>();

  async function signOut() {
    setPending(true);
    setError(undefined);
    try {
      await perform();
    } catch (failure) {
      if (!(failure instanceof ApiError)) throw failure;
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  return (
    <div>
      <button type="button" disabled={pending} onClick={() => void signOut()}>
        {t("auth:signOut")}
      </button>
      {error && <p role="alert">{error.message}</p>}
    </div>
  );
}

function Main({
  children,
  account = false,
}: {
  children: React.ReactNode;
  account?: boolean;
}) {
  const main = useRef<HTMLElement>(null);
  const { pathname } = useLocation();
  useEffect(() => {
    main.current?.focus();
  }, [pathname]);
  return (
    <main
      ref={main}
      id="main"
      tabIndex={-1}
      className={account ? styles.accountMain : styles.main}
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

function Shell({
  language,
  initialLocale,
  cache,
}: {
  language: i18n;
  initialLocale: string;
  cache: QueryClient;
}) {
  const { t } = useTranslation();
  const location = useLocation();
  const navigate = useNavigate();
  const [user, setUser] = useState<User | null>(null);
  const [originMismatch, setOriginMismatch] = useState(false);
  const [toast, setToast] = useState<string>();
  const [attempt, setAttempt] = useState(0);
  const [startupError, setStartupError] = useState<ApiError>();
  const [ready, setReady] = useState(false);

  function clearSession() {
    cache.clear();
    setUser(null);
    setToast(undefined);
    void language.changeLanguage(initialLocale);
  }

  const [api] = useState(() =>
    createApi(language, (error) => {
      if (
        error.status === 401 &&
        error.code === "auth.authentication_required"
      ) {
        clearSession();
      } else if (
        error.status === 403 &&
        error.code === "auth.password_change_required"
      ) {
        setUser(
          (current) => current && { ...current, must_change_password: true },
        );
      } else if (
        error.status === 403 &&
        error.code === "auth.origin_not_allowed"
      ) {
        setOriginMismatch(true);
      } else if (
        error.code === "unexpected" ||
        error.code === "internal_error"
      ) {
        setToast(error.message);
      }
    }),
  );

  const [meta, setMeta] = useState<components["schemas"]["MetaResponse"]>();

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
        const { data } = await api.GET("/api/auth/me", {
          signal,
          cache: "no-store",
        });
        if (signal.aborted || !data) return;
        await language.changeLanguage(data.locale);
        if (!signal.aborted) setUser(data);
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
  }, [api, attempt, language]);

  async function signIn(email: string, password: string) {
    const { data } = await api.POST("/api/auth/login", {
      body: { email, password },
    });
    if (data) {
      await language.changeLanguage(data.locale);
      setUser(data);
    }
  }

  async function changePassword(
    current_password: string,
    new_password: string,
  ) {
    await api.POST("/api/auth/password", {
      body: { current_password, new_password },
    });
    setUser(
      (current) => current && { ...current, must_change_password: false },
    );
    void navigate(destination(location.state?.from), { replace: true });
  }

  async function signOut() {
    await api.POST("/api/auth/logout");
    clearSession();
    void navigate("/login", { replace: true });
  }

  function screen() {
    const { pathname, search, hash, state } = location;
    const requested = destination(
      publicPaths.has(pathname) ? state?.from : pathname + search + hash,
    );
    const returnState = { from: requested };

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
          <Main account>
            <AuthScreen
              key="forced"
              mode="password"
              submit={changePassword}
              signOut={<SignOut perform={signOut} />}
            />
          </Main>
        </>
      ) : (
        <Navigate replace to="/password" state={returnState} />
      );
    }

    if (!user) {
      if (meta?.setup_required) {
        return pathname === "/setup" ? (
          <Main>
            <EmptyState
              title={t("shell:setup")}
              description={t("shell:setupHelp")}
            />
          </Main>
        ) : (
          <Navigate replace to="/setup" state={returnState} />
        );
      }

      return pathname === "/login" ? (
        <>
          <AccountHeader />
          <Main account>
            <AuthScreen mode="login" submit={signIn} />
          </Main>
        </>
      ) : (
        <Navigate replace to="/login" state={returnState} />
      );
    }

    if (pathname !== "/password" && publicPaths.has(pathname)) {
      return <Navigate replace to={requested} />;
    }
    return (
      <AppFrame signOut={<SignOut perform={signOut} />}>
        <Main account={pathname === "/password"}>
          {pathname === "/password" ? (
            <AuthScreen mode="password" submit={changePassword} />
          ) : pathname === projectsPath ? (
            <ProjectsLanding />
          ) : (
            <EmptyState
              title={t("shell:notFound")}
              description={t("shell:notFoundHelp")}
              actions={<Link to={projectsPath}>{t("shell:projects")}</Link>}
            />
          )}
        </Main>
      </AppFrame>
    );
  }

  return (
    <ApiContext.Provider value={api}>
      {screen()}
      {toast && !originMismatch && (
        <aside className={styles.toast} aria-label={t("common:problem")}>
          <p role="status">{toast}</p>
          <button type="button" onClick={() => setToast(undefined)}>
            {t("common:dismiss")}
          </button>
        </aside>
      )}
    </ApiContext.Provider>
  );
}

export function App({ language }: { language: i18n }) {
  const [initialLocale] = useState(language.language);
  const [cache] = useState(
    () =>
      new QueryClient({
        defaultOptions: { queries: { retry: false } },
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
          />
        </RenderBoundary>
      </QueryClientProvider>
    </I18nextProvider>
  );
}
