"""Short-lived SQLite connections with explicit path and transaction policy."""

from contextlib import contextmanager
from dataclasses import dataclass
import math
from pathlib import Path
import sqlite3


class DatabaseError(RuntimeError):
    """Raised when a database cannot be opened under the requested policy."""

    def __init__(self, message, *, cleanup_failed=False):
        super().__init__(message)
        self.cleanup_failed = cleanup_failed


class DatabaseTransactionError(DatabaseError):
    """A transaction failure with an explicit commit/rollback outcome."""

    def __init__(self, message, *, outcome, cause, secondary_error=None):
        super().__init__(message)
        self.outcome = outcome
        self.secondary_error = secondary_error
        self.__cause__ = cause


@dataclass
class TransactionOutcome:
    """Observable transaction state for callers with file-level cleanup."""

    status: str = "not_started"
    cleanup_failed: bool = False


class DatabaseConnections:
    """Factory for connections to one canonical SQLite database path."""

    def __init__(self, database_path, timeout_seconds=15.0):
        path = Path(database_path).expanduser()
        self.path = path.resolve(strict=False)
        if isinstance(timeout_seconds, bool):
            raise ValueError("timeout_seconds must be a finite positive number")
        try:
            timeout = float(timeout_seconds)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("timeout_seconds must be a finite positive number") from exc
        max_timeout = 2_147_483_647 / 1000
        if not math.isfinite(timeout) or not 0.001 <= timeout <= max_timeout:
            raise ValueError(
                f"timeout_seconds must be finite and between 0.001 and {max_timeout}"
            )
        self.timeout_seconds = timeout
        self.busy_timeout_ms = max(1, math.ceil(timeout * 1000))

    def _connect_uri(self, mode):
        # Path.as_uri correctly escapes Windows drive paths and reserved chars.
        uri = self.path.as_uri() + "?mode=" + mode
        return sqlite3.connect(
            uri,
            uri=True,
            timeout=self.timeout_seconds,
            isolation_level=None,
        )

    def connect_existing(self):
        """Open an existing database read/write; never create a missing path."""
        return self._connect("rw")

    def connect_read_only(self):
        """Open an existing database read-only; never create a missing path."""
        return self._connect("ro")

    def _connect(self, mode):
        connection = None
        try:
            connection = self._connect_uri(mode)
            connection.row_factory = sqlite3.Row
            # These pragmas are connection-local and must run before BEGIN.
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute(
                f"PRAGMA busy_timeout = {self.busy_timeout_ms}"
            )
            return connection
        except (OSError, sqlite3.Error) as exc:
            cleanup_error = None
            if connection is not None:
                try:
                    connection.close()
                except (OSError, sqlite3.Error) as close_exc:
                    cleanup_error = close_exc
            message = (
                f"Could not open SQLite database at {self.path} in {mode} mode: {exc}"
            )
            if cleanup_error is not None:
                message += f"; connection cleanup also failed: {cleanup_error}"
            raise DatabaseError(
                message, cleanup_failed=cleanup_error is not None
            ) from exc

    @contextmanager
    def existing_connection(self, outcome=None):
        connection = self.connect_existing()
        try:
            yield connection
        except BaseException as primary_error:
            try:
                connection.close()
            except (OSError, sqlite3.Error) as close_error:
                if outcome is not None:
                    outcome.cleanup_failed = True
                raise DatabaseError(
                    f"Operation failed with {primary_error!r}; connection cleanup "
                    f"also failed: {close_error}",
                    cleanup_failed=True,
                ) from primary_error
            raise
        else:
            try:
                connection.close()
            except (OSError, sqlite3.Error) as close_error:
                if outcome is not None:
                    outcome.cleanup_failed = True
                raise DatabaseError(
                    f"Connection cleanup failed: {close_error}",
                    cleanup_failed=True,
                ) from close_error

    @contextmanager
    def read_only_connection(self):
        connection = self.connect_read_only()
        try:
            yield connection
        except BaseException as primary_error:
            try:
                connection.close()
            except (OSError, sqlite3.Error) as close_error:
                raise DatabaseError(
                    f"Operation failed with {primary_error!r}; read-only connection "
                    f"cleanup also failed: {close_error}",
                    cleanup_failed=True,
                ) from primary_error
            raise
        else:
            try:
                connection.close()
            except (OSError, sqlite3.Error) as close_error:
                raise DatabaseError(
                    f"Read-only connection cleanup failed: {close_error}",
                    cleanup_failed=True,
                ) from close_error

    @contextmanager
    def read_transaction(self):
        """Run a short deferred transaction on a read-only connection."""
        with self.read_only_connection() as connection:
            connection.execute("BEGIN")
            try:
                yield connection
                connection.execute("COMMIT")
            except BaseException as primary_error:
                if connection.in_transaction:
                    try:
                        connection.execute("ROLLBACK")
                    except BaseException as rollback_error:
                        raise DatabaseTransactionError(
                            f"Read transaction failed and rollback also failed: "
                            f"{rollback_error}; inspect connection state",
                            outcome="ambiguous",
                            cause=primary_error,
                            secondary_error=rollback_error,
                        ) from primary_error
                raise

    @contextmanager
    def write_transaction(self, outcome=None):
        """Run a short reserved write transaction on an existing database."""
        transaction_outcome = outcome or TransactionOutcome()
        with self.existing_connection(outcome=transaction_outcome) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
            except BaseException:
                transaction_outcome.status = "not_started"
                raise
            transaction_outcome.status = "active"
            try:
                yield connection
            except BaseException as primary_error:
                if connection.in_transaction:
                    try:
                        connection.execute("ROLLBACK")
                        transaction_outcome.status = "rolled_back"
                    except BaseException as rollback_error:
                        transaction_outcome.status = "ambiguous"
                        raise DatabaseTransactionError(
                            f"Write failed and rollback also failed: {rollback_error}; "
                            "manual database inspection is required",
                            outcome="ambiguous",
                            cause=primary_error,
                            secondary_error=rollback_error,
                        ) from primary_error
                else:
                    transaction_outcome.status = "ambiguous"
                    raise DatabaseTransactionError(
                        "Write failed after SQLite left the transaction; transaction "
                        "outcome is ambiguous and manual database inspection is required",
                        outcome="ambiguous",
                        cause=primary_error,
                    ) from primary_error
                raise
            try:
                connection.execute("COMMIT")
            except BaseException as commit_error:
                if connection.in_transaction:
                    try:
                        connection.execute("ROLLBACK")
                        transaction_outcome.status = "rolled_back"
                    except BaseException as rollback_error:
                        transaction_outcome.status = "ambiguous"
                        raise DatabaseTransactionError(
                            "COMMIT and rollback both failed; manual database "
                            "inspection is required",
                            outcome="ambiguous",
                            cause=commit_error,
                            secondary_error=rollback_error,
                        ) from commit_error
                    raise DatabaseTransactionError(
                        "COMMIT failed but rollback completed",
                        outcome="rolled_back",
                        cause=commit_error,
                    ) from commit_error
                transaction_outcome.status = "ambiguous"
                raise DatabaseTransactionError(
                    "COMMIT failed after SQLite left the transaction; manual database "
                    "inspection is required",
                    outcome="ambiguous",
                    cause=commit_error,
                ) from commit_error
            transaction_outcome.status = "committed"
