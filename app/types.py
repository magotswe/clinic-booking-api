from datetime import datetime
from sqlalchemy import DateTime
import sqlalchemy.types as types


class LocalNaiveDateTime(types.TypeDecorator):
    """Store naive datetimes in a DateTime column but reject/prevent tz-aware inputs.

    This documents the convention: all API datetimes are clinic-local naive values.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if isinstance(value, datetime) and value.tzinfo is not None:
            raise ValueError("Timezone-aware datetimes are not accepted; use clinic-local naive datetimes.")
        return value

    def process_result_value(self, value, dialect):
        return value
