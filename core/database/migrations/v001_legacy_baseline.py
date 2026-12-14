"""Version 1 legacy schema contract and conservative compatibility checks."""

from dataclasses import asdict, dataclass
import hashlib
import json
import sqlite3


VERSION = 1
MIGRATION_ID = "v001_legacy_baseline"
# Manually increment this whenever V1 validator requirements or semantics change.
VALIDATION_CONTRACT_REVISION = "v1-schema-validation-2"
VALIDATION_CONTRACT_ID = (
    f"{__name__}.validate_v1_result"
)

SCHEMA_MIGRATIONS_SQL = """CREATE TABLE schema_migrations (
    version INTEGER PRIMARY KEY NOT NULL
        CHECK (version > 0),
    migration_id TEXT NOT NULL UNIQUE,
    applied_at TEXT NOT NULL,
    checksum TEXT NOT NULL CHECK (
        length(checksum) = 64
        AND checksum NOT GLOB '*[^0-9a-f]*'
    )
)"""

# These are the active legacy CREATE TABLE definitions, with only IF NOT EXISTS
# omitted because creation occurs only after an explicit empty-file check.
LEGACY_SCHEMA_STATEMENTS = (
    """CREATE TABLE agents (
        name TEXT PRIMARY KEY,
        description TEXT NOT NULL,
        registered_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL
    )""",
    """CREATE TABLE tasks (
        id TEXT PRIMARY KEY,
        agent_name TEXT NOT NULL,
        task_type TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        status TEXT NOT NULL CHECK (
            status IN ('pending', 'running', 'completed', 'failed')
        ),
        result_json TEXT,
        error TEXT,
        created_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT,
        FOREIGN KEY (agent_name) REFERENCES agents(name)
    )""",
    """CREATE TABLE campaign_queue_items (
        queue_number INTEGER PRIMARY KEY AUTOINCREMENT,
        campaign_id TEXT NOT NULL UNIQUE,
        campaign_key TEXT NOT NULL UNIQUE,
        platform TEXT NOT NULL,
        title TEXT NOT NULL,
        campaign_url TEXT,
        payload_json TEXT NOT NULL,
        status TEXT NOT NULL CHECK (
            status IN ('queued', 'active', 'paused', 'failed', 'completed', 'cancelled')
        ),
        resolution_note TEXT,
        created_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE campaign_queue_control (
        singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
        active_campaign_id TEXT,
        locked_at TEXT,
        FOREIGN KEY (active_campaign_id)
            REFERENCES campaign_queue_items(campaign_id)
    )""",
    """CREATE TABLE campaign_workflows (
        campaign_id TEXT PRIMARY KEY,
        stage TEXT NOT NULL,
        revision INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL,
        notes TEXT,
        FOREIGN KEY (campaign_id)
            REFERENCES campaign_queue_items(campaign_id)
    )""",
    """CREATE TABLE campaign_workflow_events (
        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
        campaign_id TEXT NOT NULL,
        previous_stage TEXT,
        new_stage TEXT NOT NULL,
        actor TEXT NOT NULL,
        reason TEXT,
        created_at TEXT NOT NULL,
        FOREIGN KEY (campaign_id)
            REFERENCES campaign_queue_items(campaign_id)
    )""",
    """CREATE TABLE production_coordinates (
        campaign_id TEXT PRIMARY KEY,
        version INTEGER NOT NULL,
        status TEXT NOT NULL,
        coordinates_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (campaign_id)
            REFERENCES campaign_queue_items(campaign_id)
    )""",
    """CREATE TABLE production_coordinates_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        campaign_id TEXT NOT NULL,
        version INTEGER NOT NULL,
        status TEXT NOT NULL,
        coordinates_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        created_by TEXT NOT NULL,
        UNIQUE (campaign_id, version),
        FOREIGN KEY (campaign_id)
            REFERENCES campaign_queue_items(campaign_id)
    )""",
    """CREATE TABLE content_approvals (
        approval_id TEXT PRIMARY KEY,
        campaign_id TEXT NOT NULL,
        coordinates_version INTEGER NOT NULL,
        report_json TEXT NOT NULL,
        status TEXT NOT NULL CHECK (
            status IN ('pending', 'approved', 'rejected')
        ),
        reviewer TEXT,
        decision_notes TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (campaign_id)
            REFERENCES campaign_queue_items(campaign_id)
    )""",
    """CREATE TABLE publication_packages (
        package_id TEXT PRIMARY KEY,
        approval_id TEXT NOT NULL,
        campaign_id TEXT NOT NULL,
        coordinates_version INTEGER NOT NULL,
        clip_path TEXT NOT NULL,
        clip_sha256 TEXT NOT NULL,
        platform TEXT NOT NULL,
        caption TEXT,
        hashtags_json TEXT NOT NULL,
        status TEXT NOT NULL CHECK (
            status IN ('needs_metadata', 'ready', 'published', 'failed')
        ),
        publication_url TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        published_at TEXT,
        UNIQUE (approval_id, clip_path, platform),
        FOREIGN KEY (approval_id)
            REFERENCES content_approvals(approval_id),
        FOREIGN KEY (campaign_id)
            REFERENCES campaign_queue_items(campaign_id)
    )""",
    """CREATE TABLE system_monitor_reports (
        report_id TEXT PRIMARY KEY,
        generated_at TEXT NOT NULL,
        health_status TEXT NOT NULL,
        report_json TEXT NOT NULL
    )""",
)

QUEUE_CONTROL_SEED_SQL = """INSERT INTO campaign_queue_control (
    singleton_id, active_campaign_id, locked_at
) VALUES (1, NULL, NULL)"""

EXPECTED_TABLES = frozenset(
    (
        "agents",
        "tasks",
        "campaign_queue_items",
        "campaign_queue_control",
        "campaign_workflows",
        "campaign_workflow_events",
        "production_coordinates",
        "production_coordinates_history",
        "content_approvals",
        "publication_packages",
        "system_monitor_reports",
    )
)


@dataclass(frozen=True)
class Column:
    name: str
    declared_type: str
    not_null: int
    default: str | None
    primary_key_position: int


EXPECTED_COLUMNS = {
    "agents": (
        Column("name", "TEXT", 0, None, 1),
        Column("description", "TEXT", 1, None, 0),
        Column("registered_at", "TEXT", 1, None, 0),
        Column("last_seen_at", "TEXT", 1, None, 0),
    ),
    "tasks": (
        Column("id", "TEXT", 0, None, 1),
        Column("agent_name", "TEXT", 1, None, 0),
        Column("task_type", "TEXT", 1, None, 0),
        Column("payload_json", "TEXT", 1, None, 0),
        Column("status", "TEXT", 1, None, 0),
        Column("result_json", "TEXT", 0, None, 0),
        Column("error", "TEXT", 0, None, 0),
        Column("created_at", "TEXT", 1, None, 0),
        Column("started_at", "TEXT", 0, None, 0),
        Column("finished_at", "TEXT", 0, None, 0),
    ),
    "campaign_queue_items": (
        Column("queue_number", "INTEGER", 0, None, 1),
        Column("campaign_id", "TEXT", 1, None, 0),
        Column("campaign_key", "TEXT", 1, None, 0),
        Column("platform", "TEXT", 1, None, 0),
        Column("title", "TEXT", 1, None, 0),
        Column("campaign_url", "TEXT", 0, None, 0),
        Column("payload_json", "TEXT", 1, None, 0),
        Column("status", "TEXT", 1, None, 0),
        Column("resolution_note", "TEXT", 0, None, 0),
        Column("created_at", "TEXT", 1, None, 0),
        Column("started_at", "TEXT", 0, None, 0),
        Column("finished_at", "TEXT", 0, None, 0),
        Column("updated_at", "TEXT", 1, None, 0),
    ),
    "campaign_queue_control": (
        Column("singleton_id", "INTEGER", 0, None, 1),
        Column("active_campaign_id", "TEXT", 0, None, 0),
        Column("locked_at", "TEXT", 0, None, 0),
    ),
    "campaign_workflows": (
        Column("campaign_id", "TEXT", 0, None, 1),
        Column("stage", "TEXT", 1, None, 0),
        Column("revision", "INTEGER", 1, "1", 0),
        Column("updated_at", "TEXT", 1, None, 0),
        Column("notes", "TEXT", 0, None, 0),
    ),
    "campaign_workflow_events": (
        Column("event_id", "INTEGER", 0, None, 1),
        Column("campaign_id", "TEXT", 1, None, 0),
        Column("previous_stage", "TEXT", 0, None, 0),
        Column("new_stage", "TEXT", 1, None, 0),
        Column("actor", "TEXT", 1, None, 0),
        Column("reason", "TEXT", 0, None, 0),
        Column("created_at", "TEXT", 1, None, 0),
    ),
    "production_coordinates": (
        Column("campaign_id", "TEXT", 0, None, 1),
        Column("version", "INTEGER", 1, None, 0),
        Column("status", "TEXT", 1, None, 0),
        Column("coordinates_json", "TEXT", 1, None, 0),
        Column("created_at", "TEXT", 1, None, 0),
        Column("updated_at", "TEXT", 1, None, 0),
    ),
    "production_coordinates_history": (
        Column("id", "INTEGER", 0, None, 1),
        Column("campaign_id", "TEXT", 1, None, 0),
        Column("version", "INTEGER", 1, None, 0),
        Column("status", "TEXT", 1, None, 0),
        Column("coordinates_json", "TEXT", 1, None, 0),
        Column("created_at", "TEXT", 1, None, 0),
        Column("created_by", "TEXT", 1, None, 0),
    ),
    "content_approvals": (
        Column("approval_id", "TEXT", 0, None, 1),
        Column("campaign_id", "TEXT", 1, None, 0),
        Column("coordinates_version", "INTEGER", 1, None, 0),
        Column("report_json", "TEXT", 1, None, 0),
        Column("status", "TEXT", 1, None, 0),
        Column("reviewer", "TEXT", 0, None, 0),
        Column("decision_notes", "TEXT", 0, None, 0),
        Column("created_at", "TEXT", 1, None, 0),
        Column("updated_at", "TEXT", 1, None, 0),
    ),
    "publication_packages": (
        Column("package_id", "TEXT", 0, None, 1),
        Column("approval_id", "TEXT", 1, None, 0),
        Column("campaign_id", "TEXT", 1, None, 0),
        Column("coordinates_version", "INTEGER", 1, None, 0),
        Column("clip_path", "TEXT", 1, None, 0),
        Column("clip_sha256", "TEXT", 1, None, 0),
        Column("platform", "TEXT", 1, None, 0),
        Column("caption", "TEXT", 0, None, 0),
        Column("hashtags_json", "TEXT", 1, None, 0),
        Column("status", "TEXT", 1, None, 0),
        Column("publication_url", "TEXT", 0, None, 0),
        Column("created_at", "TEXT", 1, None, 0),
        Column("updated_at", "TEXT", 1, None, 0),
        Column("published_at", "TEXT", 0, None, 0),
    ),
    "system_monitor_reports": (
        Column("report_id", "TEXT", 0, None, 1),
        Column("generated_at", "TEXT", 1, None, 0),
        Column("health_status", "TEXT", 1, None, 0),
        Column("report_json", "TEXT", 1, None, 0),
    ),
}

EXPECTED_FOREIGN_KEYS = {
    "agents": (),
    "tasks": (("agents", "agent_name", "name", "no action", "no action", "none"),),
    "campaign_queue_items": (),
    "campaign_queue_control": (("campaign_queue_items", "active_campaign_id", "campaign_id", "no action", "no action", "none"),),
    "campaign_workflows": (("campaign_queue_items", "campaign_id", "campaign_id", "no action", "no action", "none"),),
    "campaign_workflow_events": (("campaign_queue_items", "campaign_id", "campaign_id", "no action", "no action", "none"),),
    "production_coordinates": (("campaign_queue_items", "campaign_id", "campaign_id", "no action", "no action", "none"),),
    "production_coordinates_history": (("campaign_queue_items", "campaign_id", "campaign_id", "no action", "no action", "none"),),
    "content_approvals": (("campaign_queue_items", "campaign_id", "campaign_id", "no action", "no action", "none"),),
    "publication_packages": (
        ("content_approvals", "approval_id", "approval_id", "no action", "no action", "none"),
        ("campaign_queue_items", "campaign_id", "campaign_id", "no action", "no action", "none"),
    ),
    "system_monitor_reports": (),
}

# Each item is (unique, origin, ordered key columns). Integer rowid primary
# keys do not create an index and therefore do not appear in these signatures.
EXPECTED_INDEXES = {
    "agents": ((True, "pk", ("name",)),),
    "tasks": ((True, "pk", ("id",)),),
    "campaign_queue_items": (
        (True, "u", ("campaign_id",)),
        (True, "u", ("campaign_key",)),
    ),
    "campaign_queue_control": (),
    "campaign_workflows": ((True, "pk", ("campaign_id",)),),
    "campaign_workflow_events": (),
    "production_coordinates": ((True, "pk", ("campaign_id",)),),
    "production_coordinates_history": ((True, "u", ("campaign_id", "version")),),
    "content_approvals": ((True, "pk", ("approval_id",)),),
    "publication_packages": (
        (True, "pk", ("package_id",)),
        (True, "u", ("approval_id", "clip_path", "platform")),
    ),
    "system_monitor_reports": ((True, "pk", ("report_id",)),),
}

_AUTOINCREMENT_TABLES = frozenset(
    ("campaign_queue_items", "campaign_workflow_events", "production_coordinates_history")
)

# The checksum covers this canonical migration specification: identity, all
# migration-controlled SQL, ordered column metadata, FK/index contracts, and
# AUTOINCREMENT expectations. It intentionally does not hash Python function
# bodies; changes to execution or validation code require explicit code review.
CHECKSUM_SPECIFICATION = json.dumps(
    {
        "version": VERSION,
        "migration_id": MIGRATION_ID,
        "ledger_sql": SCHEMA_MIGRATIONS_SQL,
        "schema_statements": list(LEGACY_SCHEMA_STATEMENTS),
        "queue_control_seed_sql": QUEUE_CONTROL_SEED_SQL,
        "required_sqlite_internal_tables": ["sqlite_sequence"],
        "applied_at_format": "UTC ISO-8601 timestamp with seconds precision and Z suffix",
        "expected_tables": sorted(EXPECTED_TABLES),
        "expected_columns": {
            table: [asdict(column) for column in columns]
            for table, columns in EXPECTED_COLUMNS.items()
        },
        "expected_foreign_keys": EXPECTED_FOREIGN_KEYS,
        "expected_indexes": EXPECTED_INDEXES,
        "autoincrement_tables": sorted(_AUTOINCREMENT_TABLES),
        "ddl_normalization": "ignore whitespace/comments and only a leading CREATE TABLE IF NOT EXISTS clause",
        "validation_expectations": [
            "exact application table set and ordered column metadata",
            "exact foreign-key definitions and actions",
            "exact constraint-created index signatures",
            "exact normalized table DDL including CHECK and AUTOINCREMENT",
            "schema_migrations.version is validated as INTEGER NOT NULL PRIMARY KEY through column metadata",
            "schema_migrations has only the migration_id UNIQUE constraint index; version is a rowid alias",
            "campaign_queue_control contains singleton_id=1 on V1 validation",
        ],
        "validation_contract_revision": VALIDATION_CONTRACT_REVISION,
        "validation_contract_id": VALIDATION_CONTRACT_ID,
    },
    sort_keys=True,
    separators=(",", ":"),
)
CHECKSUM = hashlib.sha256(CHECKSUM_SPECIFICATION.encode("utf-8")).hexdigest()


class SchemaCompatibilityError(RuntimeError):
    """The database does not match the recognized legacy schema."""


def _sql_tokens(sql):
    """Tokenize SQLite DDL while ignoring harmless whitespace/comments."""
    tokens = []
    index = 0
    length = len(sql)
    while index < length:
        char = sql[index]
        if char.isspace():
            index += 1
            continue
        if sql.startswith("--", index):
            newline = sql.find("\n", index + 2)
            index = length if newline < 0 else newline + 1
            continue
        if sql.startswith("/*", index):
            end = sql.find("*/", index + 2)
            if end < 0:
                raise SchemaCompatibilityError("Unterminated SQL comment in stored DDL")
            index = end + 2
            continue
        if char in "'\"`[":
            closing = "]" if char == "[" else char
            start = index
            index += 1
            value = []
            while index < length:
                if sql[index] == closing:
                    if closing != "]" and index + 1 < length and sql[index + 1] == closing:
                        value.append(closing)
                        index += 2
                        continue
                    index += 1
                    break
                value.append(sql[index])
                index += 1
            else:
                raise SchemaCompatibilityError("Unterminated quoted token in stored DDL")
            if char == "'":
                tokens.append(("string", sql[start:index]))
            else:
                tokens.append(("identifier", "".join(value).casefold()))
            continue
        if char.isalpha() or char == "_":
            start = index
            index += 1
            while index < length and (sql[index].isalnum() or sql[index] in "_$"):
                index += 1
            tokens.append(("identifier", sql[start:index].casefold()))
            continue
        if char.isdigit():
            start = index
            index += 1
            while index < length and (sql[index].isalnum() or sql[index] in ".xX"):
                index += 1
            tokens.append(("number", sql[start:index].casefold()))
            continue
        pair = sql[index:index + 2]
        if pair in ("<=", ">=", "!=", "<>", "||", "=="):
            tokens.append(("operator", pair))
            index += 2
            continue
        tokens.append(("punctuation", char))
        index += 1
    return tuple(tokens)


def _normalized_create_table_tokens(sql):
    """Normalize only an optional IF NOT EXISTS in the CREATE TABLE prefix."""
    tokens = list(_sql_tokens(sql))
    prefix = tuple(token[1] for token in tokens[:2])
    if prefix != ("create", "table"):
        raise SchemaCompatibilityError("Stored DDL is not a CREATE TABLE statement")
    if tuple(token[1] for token in tokens[2:5]) == ("if", "not", "exists"):
        del tokens[2:5]
    if len(tokens) < 4 or tokens[2][0] != "identifier":
        raise SchemaCompatibilityError("CREATE TABLE statement has no valid table name")
    return tuple(tokens)


def _get_table_sql(connection, table_name):
    row = connection.execute(
        "SELECT sql FROM sqlite_schema WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    if row is None or row["sql"] is None:
        raise SchemaCompatibilityError(f"Missing table definition for {table_name}")
    return row["sql"]


def _schema_objects(connection):
    rows = connection.execute(
        "SELECT type, name, tbl_name FROM sqlite_schema "
        "WHERE lower(substr(name, 1, 7)) <> 'sqlite_' ORDER BY type, name"
    ).fetchall()
    return tuple((row["type"], row["name"], row["tbl_name"]) for row in rows)


def _expected_table_map():
    return {
        _sql_tokens(sql)[2][1]: sql
        for sql in LEGACY_SCHEMA_STATEMENTS
    }


def _validate_columns(connection, table_name):
    rows = connection.execute(
        f'PRAGMA table_info("{table_name}")'
    ).fetchall()
    actual = tuple(
        Column(
            row["name"],
            (row["type"] or "").upper(),
            int(row["notnull"]),
            row["dflt_value"],
            int(row["pk"]),
        )
        for row in rows
    )
    expected = EXPECTED_COLUMNS[table_name]
    if actual != expected:
        raise SchemaCompatibilityError(
            f"Column metadata does not match the legacy definition for {table_name}"
        )


def _validate_foreign_keys(connection, table_name):
    rows = connection.execute(
        f'PRAGMA foreign_key_list("{table_name}")'
    ).fetchall()
    actual = tuple(sorted(
        (
            row["table"].casefold(),
            row["from"].casefold(),
            row["to"].casefold(),
            row["on_update"].casefold(),
            row["on_delete"].casefold(),
            row["match"].casefold(),
        )
        for row in rows
    ))
    expected = tuple(sorted(EXPECTED_FOREIGN_KEYS[table_name]))
    if actual != expected:
        raise SchemaCompatibilityError(
            f"Foreign-key metadata does not match the legacy definition for {table_name}"
        )


def _quote_identifier(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def _validate_indexes(connection, table_name):
    rows = connection.execute(
        f'PRAGMA index_list({_quote_identifier(table_name)})'
    ).fetchall()
    actual = []
    for row in rows:
        index_name = row["name"]
        xinfo = connection.execute(
            f"PRAGMA index_xinfo({_quote_identifier(index_name)})"
        ).fetchall()
        key_columns = tuple(
            info["name"].casefold()
            for info in sorted(xinfo, key=lambda item: item["seqno"])
            if int(info["key"]) == 1
        )
        if any(
            info["name"] is None and int(info["key"]) == 1
            for info in xinfo
        ):
            raise SchemaCompatibilityError(
                f"Expression index is not part of the legacy schema: {index_name}"
            )
        actual.append((bool(row["unique"]), row["origin"].casefold(), key_columns))
    if tuple(sorted(actual)) != tuple(sorted(EXPECTED_INDEXES[table_name])):
        raise SchemaCompatibilityError(
            f"Index definitions do not match the legacy definition for {table_name}"
        )


def _validate_autoincrement(connection, table_name, expected_sql):
    actual_sql = _get_table_sql(connection, table_name)
    actual_tokens = _normalized_create_table_tokens(actual_sql)
    expected_tokens = _normalized_create_table_tokens(expected_sql)
    if actual_tokens[2][1] != table_name.casefold():
        raise SchemaCompatibilityError(
            f"Stored DDL table name does not match {table_name}"
        )
    actual_has = "autoincrement" in {
        value for kind, value in actual_tokens if kind == "identifier"
    }
    expected_has = table_name in _AUTOINCREMENT_TABLES
    if actual_has != expected_has:
        raise SchemaCompatibilityError(
            f"AUTOINCREMENT behavior does not match for {table_name}"
        )
    if actual_tokens != expected_tokens:
        raise SchemaCompatibilityError(
            f"Stored DDL has an unrecognized constraint or definition for {table_name}"
        )


def validate_legacy_schema(connection, include_ledger=False):
    """Raise unless the application schema exactly matches the V1 contract."""
    expected_map = _expected_table_map()
    if set(expected_map) != EXPECTED_TABLES:
        raise SchemaCompatibilityError(
            "Internal V1 table-name contract disagrees with its SQL definitions"
        )
    expected_names = set(expected_map)
    if include_ledger:
        expected_names.add("schema_migrations")

    objects = _schema_objects(connection)
    actual_tables = {name for kind, name, _ in objects if kind == "table"}
    other_objects = tuple(item for item in objects if item[0] != "table")
    if actual_tables != expected_names:
        missing = sorted(expected_names - actual_tables)
        unexpected = sorted(actual_tables - expected_names)
        raise SchemaCompatibilityError(
            f"Unexpected application schema; missing tables={missing}, "
            f"unexpected tables={unexpected}"
        )
    if other_objects:
        raise SchemaCompatibilityError(
            f"Unexpected application indexes, views, or triggers: {other_objects}"
        )

    for table_name, expected_sql in expected_map.items():
        _validate_columns(connection, table_name)
        _validate_foreign_keys(connection, table_name)
        _validate_indexes(connection, table_name)
        _validate_autoincrement(connection, table_name, expected_sql)

    _validate_sqlite_sequence_presence(connection)

    if include_ledger:
        actual_ledger_sql = _get_table_sql(connection, "schema_migrations")
        if _sql_tokens(actual_ledger_sql) != _sql_tokens(SCHEMA_MIGRATIONS_SQL):
            raise SchemaCompatibilityError("Migration ledger table definition is invalid")
        _validate_ledger_columns(connection)


def _validate_ledger_columns(connection):
    rows = connection.execute('PRAGMA table_info("schema_migrations")').fetchall()
    expected = (
        Column("version", "INTEGER", 1, None, 1),
        Column("migration_id", "TEXT", 1, None, 0),
        Column("applied_at", "TEXT", 1, None, 0),
        Column("checksum", "TEXT", 1, None, 0),
    )
    actual = tuple(
        Column(row["name"], (row["type"] or "").upper(), int(row["notnull"]),
               row["dflt_value"], int(row["pk"]))
        for row in rows
    )
    if actual != expected:
        raise SchemaCompatibilityError("Migration ledger columns are invalid")
    index_rows = connection.execute(
        'PRAGMA index_list("schema_migrations")'
    ).fetchall()
    signatures = []
    for row in index_rows:
        xinfo = connection.execute(
            f"PRAGMA index_xinfo({_quote_identifier(row['name'])})"
        ).fetchall()
        if any(
            entry["name"] is None and int(entry["key"]) == 1
            for entry in xinfo
        ):
            raise SchemaCompatibilityError(
                f"Expression index is not part of the migration ledger: {row['name']}"
            )
        columns = tuple(
            entry["name"].casefold()
            for entry in sorted(xinfo, key=lambda item: item["seqno"])
            if int(entry["key"]) == 1
        )
        signatures.append((bool(row["unique"]), row["origin"].casefold(), columns))
    if tuple(sorted(signatures)) != tuple(sorted((
        (True, "u", ("migration_id",)),
    ))):
        raise SchemaCompatibilityError("Migration ledger indexes are invalid")


def validate_queue_control_singleton(connection):
    row = connection.execute(
        "SELECT 1 FROM campaign_queue_control WHERE singleton_id = 1"
    ).fetchone()
    if row is None:
        raise SchemaCompatibilityError(
            "Legacy queue-control singleton row is missing"
        )


def _validate_sqlite_sequence_presence(connection):
    """Require SQLite's internal AUTOINCREMENT sequence table, without reading rows."""
    row = connection.execute(
        "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = ?",
        ("sqlite_sequence",),
    ).fetchone()
    if row is None:
        raise SchemaCompatibilityError(
            "SQLite internal sqlite_sequence table is missing for AUTOINCREMENT tables"
        )


def migration_checksum():
    return CHECKSUM


def validate_v1_result(connection):
    """Validate the complete V1 schema and its required queue singleton."""
    validate_legacy_schema(connection, include_ledger=True)
    validate_queue_control_singleton(connection)


@dataclass(frozen=True)
class Migration:
    version: int
    migration_id: str
    checksum: str
    checksum_specification: str
    schema_statements: tuple[str, ...]
    ledger_statement: str
    creation_seed_statement: str
    validation_contract_revision: str
    validation_contract_id: str
    validate_schema: object

    def validate_definition(self):
        """Bind the runtime migration object to its checksummed JSON contract."""
        try:
            specification = json.loads(self.checksum_specification)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError("Migration checksum specification is invalid JSON") from exc
        canonical = json.dumps(
            specification,
            sort_keys=True,
            separators=(",", ":"),
        )
        if canonical != self.checksum_specification:
            raise ValueError("Migration checksum specification is not canonical JSON")

        expected_fields = (
            ("version", self.version),
            ("migration_id", self.migration_id),
            ("schema_statements", list(self.schema_statements)),
            ("ledger_sql", self.ledger_statement),
            ("queue_control_seed_sql", self.creation_seed_statement),
            ("validation_contract_revision", self.validation_contract_revision),
            ("validation_contract_id", self.validation_contract_id),
        )
        for key, actual in expected_fields:
            if specification.get(key) != actual:
                raise ValueError(
                    f"Migration object field {key!r} differs from its canonical specification"
                )

        if not callable(self.validate_schema):
            raise ValueError("Migration schema validator must be callable")
        actual_validator_id = (
            f"{self.validate_schema.__module__}.{self.validate_schema.__qualname__}"
        )
        if actual_validator_id != self.validation_contract_id:
            raise ValueError(
                "Migration validator identity differs from its validation contract"
            )

    def calculated_checksum(self):
        self.validate_definition()
        return hashlib.sha256(self.checksum_specification.encode("utf-8")).hexdigest()


MIGRATION = Migration(
    version=VERSION,
    migration_id=MIGRATION_ID,
    checksum=CHECKSUM,
    checksum_specification=CHECKSUM_SPECIFICATION,
    schema_statements=LEGACY_SCHEMA_STATEMENTS,
    ledger_statement=SCHEMA_MIGRATIONS_SQL,
    creation_seed_statement=QUEUE_CONTROL_SEED_SQL,
    validation_contract_revision=VALIDATION_CONTRACT_REVISION,
    validation_contract_id=VALIDATION_CONTRACT_ID,
    validate_schema=validate_v1_result,
)
