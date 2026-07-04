#!/usr/bin/env python3
import argparse
import json
import re
import shutil
import sqlite3
from pathlib import Path
from collections import Counter


DEFAULT_CODEX_HOME = Path.home() / ".codex"


def read_current_provider(config_path):
    pattern = re.compile(r'^\s*model_provider\s*=\s*["\']([^"\']+)["\']\s*(?:#.*)?$')
    for line in config_path.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("#"):
            continue
        match = pattern.match(line)
        if match:
            return match.group(1)
    raise ValueError(f"model_provider not found in {config_path}")


def backup_path(path):
    candidate = path.with_suffix(path.suffix + ".bak")
    index = 1
    while candidate.exists():
        candidate = path.with_suffix(path.suffix + f".bak.{index}")
        index += 1
    return candidate


def migrate_file(path, from_provider, to_provider, apply_changes):
    migrated = 0
    output_lines = []

    for raw_line in path.read_text(encoding="utf-8").splitlines(keepends=True):
        line_body = raw_line[:-1] if raw_line.endswith("\n") else raw_line
        newline = "\n" if raw_line.endswith("\n") else ""

        try:
            record = json.loads(line_body)
        except json.JSONDecodeError:
            output_lines.append(raw_line)
            continue

        payload = record.get("payload") if isinstance(record, dict) else None
        if (
            record.get("type") == "session_meta"
            and isinstance(payload, dict)
            and payload.get("model_provider") == from_provider
        ):
            payload["model_provider"] = to_provider
            migrated += 1
            output_lines.append(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + newline)
        else:
            output_lines.append(raw_line)

    if migrated and apply_changes:
        shutil.copy2(path, backup_path(path))
        path.write_text("".join(output_lines), encoding="utf-8")

    return migrated


def migrate_sessions(sessions_dir, from_provider, to_provider, apply_changes):
    files_scanned = 0
    files_changed = 0
    records_migrated = 0

    for path in sorted(sessions_dir.rglob("*.jsonl")):
        files_scanned += 1
        migrated = migrate_file(path, from_provider, to_provider, apply_changes)
        if migrated:
            files_changed += 1
            records_migrated += migrated

    return files_scanned, files_changed, records_migrated


def list_session_providers(sessions_dir):
    providers = Counter()
    files_scanned = 0

    for path in sorted(sessions_dir.rglob("*.jsonl")):
        files_scanned += 1
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            try:
                record = json.loads(raw_line)
            except json.JSONDecodeError:
                continue

            payload = record.get("payload") if isinstance(record, dict) else None
            if record.get("type") == "session_meta" and isinstance(payload, dict):
                provider = payload.get("model_provider")
                if provider:
                    providers[provider] += 1

    return files_scanned, providers


def backup_sqlite_database(path):
    target = backup_path(path)
    with sqlite3.connect(path) as source, sqlite3.connect(target) as backup:
        source.backup(backup)
    return target


def migrate_state_database(path, from_provider, to_provider, apply_changes):
    if not path.exists():
        return 0, False

    with sqlite3.connect(path) as connection:
        table_exists = connection.execute(
            "select 1 from sqlite_master where type = 'table' and name = 'threads'"
        ).fetchone()
        if not table_exists:
            return 0, False

        column_names = {
            row[1]
            for row in connection.execute("pragma table_info(threads)").fetchall()
        }
        if "model_provider" not in column_names:
            return 0, False

        count = connection.execute(
            "select count(*) from threads where model_provider = ?",
            (from_provider,),
        ).fetchone()[0]

    if count and apply_changes:
        backup_sqlite_database(path)
        with sqlite3.connect(path) as connection:
            connection.execute(
                "update threads set model_provider = ? where model_provider = ?",
                (to_provider, from_provider),
            )
            connection.commit()

    return count, True


def list_state_database_providers(path):
    providers = Counter()
    if not path.exists():
        return providers, False

    with sqlite3.connect(path) as connection:
        table_exists = connection.execute(
            "select 1 from sqlite_master where type = 'table' and name = 'threads'"
        ).fetchone()
        if not table_exists:
            return providers, False

        column_names = {
            row[1]
            for row in connection.execute("pragma table_info(threads)").fetchall()
        }
        if "model_provider" not in column_names:
            return providers, False

        for provider, count in connection.execute(
            "select model_provider, count(*) from threads group by model_provider order by model_provider"
        ):
            providers[provider] += count

    return providers, True


def default_state_databases():
    return [
        DEFAULT_CODEX_HOME / "state_5.sqlite",
        DEFAULT_CODEX_HOME / "sqlite" / "state_5.sqlite",
    ]


def parse_args():
    parser = argparse.ArgumentParser(
        description="Migrate Codex session provider metadata, for example provider A to provider B.",
        epilog=(
            "Examples:\n"
            "  Dry-run custom -> current config provider:\n"
            "    python3 scripts/migrate_codex_provider_sessions.py\n\n"
            "  Apply custom -> current config provider:\n"
            "    python3 scripts/migrate_codex_provider_sessions.py --apply\n\n"
            "  Dry-run provider A -> provider B:\n"
            "    python3 scripts/migrate_codex_provider_sessions.py --from-provider A --to-provider B\n\n"
            "  Apply provider A -> provider B:\n"
            "    python3 scripts/migrate_codex_provider_sessions.py --from-provider A --to-provider B --apply\n\n"
            "  List providers before deciding:\n"
            "    python3 scripts/migrate_codex_provider_sessions.py --list-providers"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CODEX_HOME / "config.toml",
        help="Codex config path used to read the default target provider. Default: ~/.codex/config.toml",
    )
    parser.add_argument(
        "--sessions-dir",
        type=Path,
        default=DEFAULT_CODEX_HOME / "sessions",
        help="Codex JSONL sessions directory to scan and migrate. Default: ~/.codex/sessions",
    )
    parser.add_argument(
        "--from-provider",
        default="custom",
        metavar="NAME",
        help="Source provider to migrate from, such as custom, aether, openAI. Default: custom",
    )
    parser.add_argument(
        "--to-provider",
        metavar="NAME",
        help="Target provider to migrate to. Default: read model_provider from --config",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write changes. Without this flag, only print a dry-run summary.",
    )
    parser.add_argument(
        "--state-db",
        type=Path,
        action="append",
        help=(
            "Codex state SQLite database to migrate. Can be repeated. "
            "Default: ~/.codex/state_5.sqlite and ~/.codex/sqlite/state_5.sqlite when present."
        ),
    )
    parser.add_argument(
        "--list-providers",
        action="store_true",
        help="Print provider counts from JSONL sessions and SQLite thread indexes, then exit without migration.",
    )
    return parser.parse_args()


def main():
    args = parse_args()

    if not args.sessions_dir.is_dir():
        raise SystemExit(f"sessions dir not found: {args.sessions_dir}")

    state_databases = args.state_db or default_state_databases()

    if args.list_providers:
        files_scanned, session_providers = list_session_providers(args.sessions_dir)
        db_providers = Counter()
        dbs_scanned = 0
        for state_db in state_databases:
            providers, scanned = list_state_database_providers(state_db)
            if scanned:
                dbs_scanned += 1
                db_providers.update(providers)

        print(f"session files scanned: {files_scanned}")
        print("session providers:")
        for provider, count in sorted(session_providers.items()):
            print(f"  {provider}: {count}")
        print(f"state dbs scanned: {dbs_scanned}")
        print("state db providers:")
        for provider, count in sorted(db_providers.items()):
            print(f"  {provider}: {count}")
        return

    to_provider = args.to_provider or read_current_provider(args.config)
    if to_provider == args.from_provider:
        raise SystemExit(f"target provider is also {args.from_provider}; nothing to migrate")

    files_scanned, files_changed, records_migrated = migrate_sessions(
        args.sessions_dir,
        args.from_provider,
        to_provider,
        args.apply,
    )
    db_threads_migrated = 0
    dbs_scanned = 0
    dbs_changed = 0
    for state_db in state_databases:
        count, scanned = migrate_state_database(
            state_db,
            args.from_provider,
            to_provider,
            args.apply,
        )
        if scanned:
            dbs_scanned += 1
        if count:
            dbs_changed += 1
            db_threads_migrated += count

    action = "migrated" if args.apply else "would migrate"
    print(f"from provider: {args.from_provider}")
    print(f"to provider: {to_provider}")
    print(f"session files scanned: {files_scanned}")
    print(f"session files changed: {files_changed}")
    print(f"session records {action}: {records_migrated}")
    print(f"state dbs scanned: {dbs_scanned}")
    print(f"state dbs changed: {dbs_changed}")
    print(f"db threads {action}: {db_threads_migrated}")
    if not args.apply:
        print("dry-run only; pass --apply to write changes")


if __name__ == "__main__":
    main()
