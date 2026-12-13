from app.core.errors import AppError


class ProviderError(Exception):
    status = 502
    code = "ai.provider_unavailable"

    def as_app_error(self) -> AppError:
        return AppError(self.code, self.status)


class RateLimited(ProviderError):
    code = "ai.rate_limited"
    status = 429


class ProviderUnavailable(ProviderError):
    pass


class ProxyConnectionFailed(ProviderError):
    code = "ai.proxy_connection_failed"


class ProxyTunnelRefused(ProviderError):
    code = "ai.proxy_tunnel_refused"


class Timeout(ProviderError):
    code = "ai.timeout"
    status = 504


class AuthFailed(ProviderError):
    code = "ai.auth_failed"


class AccessDenied(ProviderError):
    code = "ai.auth_failed"


class OutcomeUnknown(ProviderError):
    code = "ai.outcome_unknown"


class InvalidRequest(ProviderError):
    code = "ai.invalid_request"
    status = 422


class MalformedResponse(ProviderError):
    code = "ai.malformed_response"


RETRYABLE_ERRORS = (RateLimited, ProviderUnavailable, Timeout, AuthFailed, AccessDenied)


class ContentRefused(ProviderError):
    code = "ai.content_refused"
    status = 422


class NotSupported(InvalidRequest):
    code = "ai.not_supported"
