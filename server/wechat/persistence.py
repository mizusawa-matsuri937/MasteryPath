"""Critical state transitions must be durable before acknowledging them."""

from sqlite3 import Connection, IntegrityError


def write_one(db: Connection, statement: str, values: tuple) -> None:
    """Reject a silently ignored row instead of committing part of a transaction."""
    if db.execute(statement, values).rowcount != 1:
        raise IntegrityError("微信操作未持久化")


def ensure_none(db: Connection, query: str, values: tuple) -> None:
    """Batch and conditional updates may match zero rows, but must leave no old state."""
    if db.execute(query, values).fetchone() is not None:
        raise IntegrityError("微信操作状态未更新")
