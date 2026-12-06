from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, localcontext

from sqlalchemy import BigInteger, DateTime
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator

Nusd = BigInteger


class UTCDateTime(TypeDecorator[datetime]):
    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Datetime must be timezone-aware")
        return value.astimezone(UTC)

    def process_result_value(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


def usd_to_nusd(value: Decimal) -> int:
    if not value.is_finite():
        raise ValueError("Money must be finite")
    with localcontext() as context:
        context.prec = max(28, len(value.as_tuple().digits) + 10)
        return int(
            (value * Decimal(1_000_000_000)).to_integral_value(rounding=ROUND_HALF_UP)
        )


def nusd_to_usd_str(value: int) -> str:
    sign = "-" if value < 0 else ""
    whole, fraction = divmod(abs(value), 1_000_000_000)
    if not fraction:
        return f"{sign}{whole}"
    return f"{sign}{whole}.{fraction:09d}".rstrip("0")
