import createClient from "openapi-fetch";
import type { i18n } from "i18next";
import type { paths } from "./schema";
import { ApiError, responseError } from "./errors";
import { SESSION_KEY_HEADER, sessionKey } from "./session-key";

function createApiClient<Paths extends object>(
  language: i18n,
  handleError: (error: ApiError) => void,
  origin = window.location.origin,
  sessionSignal?: () => AbortSignal,
) {
  // Request requires an absolute URL. The browser's own origin is the only base.
  const api = createClient<Paths>({
    baseUrl: origin,
    credentials: "include",
  });

  function reject(request: Request, error: ApiError): never {
    request.signal.throwIfAborted();
    handleError(error);
    throw error;
  }

  function unreadable(
    request: Request,
    status: number,
    code: "network" | "unexpected",
  ) {
    const write = !["GET", "HEAD", "OPTIONS"].includes(request.method);
    return new ApiError(
      status,
      code,
      write
        ? language.t("errors:writeOutcomeUnknown")
        : code === "network"
          ? language.t("errors:network")
          : language.t("errors:unexpected"),
    );
  }

  api.use({
    onRequest({ request }) {
      request.headers.set("Accept-Language", language.language);
      const key = sessionKey();
      if (
        key &&
        !request.headers.has(SESSION_KEY_HEADER) &&
        new URL(request.url).origin === window.location.origin
      )
        request.headers.set(SESSION_KEY_HEADER, key);
      return sessionSignal
        ? new Request(request, {
            signal: AbortSignal.any([request.signal, sessionSignal()]),
          })
        : request;
    },
    async onResponse({ request, response, options }) {
      request.signal.throwIfAborted();
      if (!response.ok) {
        reject(request, await responseError(response, language));
      }
      if (
        response.status === 204 ||
        response.status === 205 ||
        request.method === "HEAD" ||
        options.parseAs !== "json"
      ) {
        return;
      }
      const mediaType = response.headers
        .get("content-type")
        ?.split(";")[0]
        ?.trim();
      if (
        !mediaType ||
        !/^application\/(?:[\w.-]+\+)?json$/iu.test(mediaType)
      ) {
        reject(request, unreadable(request, response.status, "unexpected"));
      }
      if (
        response.headers.get("content-length") === "0" &&
        !response.headers.get("transfer-encoding")?.includes("chunked")
      ) {
        reject(request, unreadable(request, response.status, "unexpected"));
      }

      // openapi-fetch parses JSON after middleware and outside its error hook.
      let body: string;
      try {
        body = await response.clone().text();
      } catch {
        reject(request, unreadable(request, response.status, "network"));
      }
      request.signal.throwIfAborted();
      try {
        JSON.parse(body);
      } catch {
        reject(request, unreadable(request, response.status, "unexpected"));
      }
    },
    onError({ request }) {
      reject(request, unreadable(request, 0, "network"));
    },
  });
  return api;
}

export function createApi(
  language: i18n,
  handleError: (error: ApiError) => void,
  origin = window.location.origin,
  sessionSignal?: () => AbortSignal,
) {
  function client<Paths extends object>() {
    return createApiClient<Paths>(language, handleError, origin, sessionSignal);
  }
  return Object.assign(client<paths>(), { extension: client });
}

export type Api = ReturnType<typeof createApi>;

export function createExtensionApi<Paths extends object>(api: Api) {
  return api.extension<Paths>();
}
