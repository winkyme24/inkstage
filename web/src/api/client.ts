import createClient from "openapi-fetch";
import type { i18n } from "i18next";
import type { paths } from "./schema";
import type { MetaPath } from "./untyped";
import { ApiError, responseError } from "./errors";

export function createApi(
  language: i18n,
  handleError: (error: ApiError) => void,
  origin = window.location.origin,
) {
  // Request requires an absolute URL. The browser's own origin is the only base.
  const api = createClient<paths & MetaPath>({
    baseUrl: origin,
    credentials: "include",
  });
  api.use({
    onRequest({ request }) {
      request.headers.set("Accept-Language", language.language);
      return request;
    },
    async onResponse({ request, response }) {
      if (!response.ok) {
        const error = await responseError(response, language);
        if (!request.signal.aborted) handleError(error);
        throw error;
      }

      // An upstream proxy can return a successful HTML page in place of JSON.
      if (
        response.status !== 204 &&
        response.headers.get("content-type")?.includes("text/html")
      ) {
        const error = new ApiError(
          response.status,
          "unexpected",
          language.t("errors:unexpected"),
        );
        if (!request.signal.aborted) handleError(error);
        throw error;
      }
    },
    onError({ error, request }) {
      if (request.signal.aborted) return;
      if (error instanceof ApiError) return error;
      const failure = new ApiError(0, "network", language.t("errors:network"));
      handleError(failure);
      return failure;
    },
  });
  return api;
}

export type Api = ReturnType<typeof createApi>;
