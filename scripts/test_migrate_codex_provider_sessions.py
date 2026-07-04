import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


SCRIPT = Path(__file__).with_name("migrate_codex_provider_sessions.py")


def write_jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )


def test_dry_run_does_not_modify_session_file():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        config = root / "config.toml"
        session = root / "sessions" / "rollout.jsonl"
        config.write_text('model_provider = "openai"\n', encoding="utf-8")
        records = [
            {
                "type": "session_meta",
                "payload": {
                    "id": "abc",
                    "model_provider": "custom",
                },
            }
        ]
        write_jsonl(session, records)

        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--config",
                str(config),
                "--sessions-dir",
                str(session.parent),
            ],
            text=True,
            capture_output=True,
            check=True,
        )

        assert "would migrate: 1" in result.stdout
        assert json.loads(session.read_text(encoding="utf-8"))["payload"]["model_provider"] == "custom"
        assert not session.with_suffix(session.suffix + ".bak").exists()


def test_apply_migrates_custom_sessions_and_creates_backup():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        config = root / "config.toml"
        session = root / "sessions" / "rollout.jsonl"
        config.write_text('model_provider = "openai"\n', encoding="utf-8")
        write_jsonl(
            session,
            [
                {"type": "session_meta", "payload": {"id": "custom-id", "model_provider": "custom"}},
                {"type": "session_meta", "payload": {"id": "openai-id", "model_provider": "openai"}},
                {"type": "event_msg", "message": "provider custom should stay as text"},
            ],
        )

        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--config",
                str(config),
                "--sessions-dir",
                str(session.parent),
                "--apply",
            ],
            text=True,
            capture_output=True,
            check=True,
        )

        lines = [json.loads(line) for line in session.read_text(encoding="utf-8").splitlines()]
        backup_lines = [
            json.loads(line)
            for line in session.with_suffix(session.suffix + ".bak").read_text(encoding="utf-8").splitlines()
        ]
        assert "migrated: 1" in result.stdout
        assert lines[0]["payload"]["model_provider"] == "openai"
        assert lines[1]["payload"]["model_provider"] == "openai"
        assert lines[2]["message"] == "provider custom should stay as text"
        assert backup_lines[0]["payload"]["model_provider"] == "custom"


def test_apply_migrates_thread_index_database_and_creates_backup():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        config = root / "config.toml"
        session_dir = root / "sessions"
        db = root / "state_5.sqlite"
        config.write_text('model_provider = "openai"\n', encoding="utf-8")
        session_dir.mkdir()

        with sqlite3.connect(db) as connection:
            connection.execute(
                "create table threads (id text primary key, model_provider text not null, title text not null)"
            )
            connection.execute(
                "insert into threads (id, model_provider, title) values (?, ?, ?)",
                ("custom-id", "custom", "custom session"),
            )
            connection.execute(
                "insert into threads (id, model_provider, title) values (?, ?, ?)",
                ("openai-id", "openai", "openai session"),
            )

        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--config",
                str(config),
                "--sessions-dir",
                str(session_dir),
                "--state-db",
                str(db),
                "--apply",
            ],
            text=True,
            capture_output=True,
            check=True,
        )

        with sqlite3.connect(db) as connection:
            providers = dict(connection.execute("select id, model_provider from threads"))
        with sqlite3.connect(db.with_suffix(db.suffix + ".bak")) as connection:
            backup_providers = dict(connection.execute("select id, model_provider from threads"))

        assert "db threads migrated: 1" in result.stdout
        assert providers["custom-id"] == "openai"
        assert providers["openai-id"] == "openai"
        assert backup_providers["custom-id"] == "custom"


def test_list_providers_reports_session_and_database_counts():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        config = root / "config.toml"
        session = root / "sessions" / "rollout.jsonl"
        db = root / "state_5.sqlite"
        config.write_text('model_provider = "openai"\n', encoding="utf-8")
        write_jsonl(
            session,
            [
                {"type": "session_meta", "payload": {"id": "session-custom", "model_provider": "custom"}},
                {"type": "session_meta", "payload": {"id": "session-openai", "model_provider": "openai"}},
            ],
        )

        with sqlite3.connect(db) as connection:
            connection.execute(
                "create table threads (id text primary key, model_provider text not null, title text not null)"
            )
            connection.execute(
                "insert into threads (id, model_provider, title) values (?, ?, ?)",
                ("thread-custom", "custom", "custom thread"),
            )
            connection.execute(
                "insert into threads (id, model_provider, title) values (?, ?, ?)",
                ("thread-aether", "aether", "aether thread"),
            )

        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--config",
                str(config),
                "--sessions-dir",
                str(session.parent),
                "--state-db",
                str(db),
                "--list-providers",
            ],
            text=True,
            capture_output=True,
            check=True,
        )

        assert "session providers:" in result.stdout
        assert "  custom: 1" in result.stdout
        assert "  openai: 1" in result.stdout
        assert "state db providers:" in result.stdout
        assert "  aether: 1" in result.stdout
        assert "  custom: 1" in result.stdout


if __name__ == "__main__":
    test_dry_run_does_not_modify_session_file()
    test_apply_migrates_custom_sessions_and_creates_backup()
    test_apply_migrates_thread_index_database_and_creates_backup()
    test_list_providers_reports_session_and_database_counts()
