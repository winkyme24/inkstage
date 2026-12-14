class AppError(Exception):
    def __init__(
        self,
        code: str,
        status: int,
        params: dict[str, object] | None = None,
        *,
        message_suffixes: tuple[str, ...] = (),
        headers: dict[str, str] | None = None,
    ) -> None:
        # Params must contain only safe metadata, never creative content.
        super().__init__(code)
        self.code = code
        self.status = status
        self.params = params or {}
        self.message_suffixes = message_suffixes
        self.headers = headers


def invalid_field(field: str, code: str) -> AppError:
    return AppError(
        "validation_failed", 422, {"errors": [{"field": field, "type": code}]}
    )
