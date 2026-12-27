"""Optional database for Kerniq settings.

SQLite needs no login. MySQL and PostgreSQL are used when their driver is
installed. The password is encrypted. If the database stops answering, reads
and writes stay in the JSON files and the next launch can ask to move those
files back. Unbinding copies the rows into the files, checks them, then drops
the Kerniq table. The file that remains stores only how to connect.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from Kerniq.server.database import database_name_ok, provision_mysql
from Kerniq.settings.secrets import decrypt_secret, encrypt_secret

_FILE = "database.bind.json"
_TABLE = "kerniq_kv"
_DOCUMENTS = {"settings.json", "tools.json", "plugins.json"}
_PROBE: dict[str, tuple[float, bool]] = {}


def engines() -> list[dict[str, Any]]:
    found = [{"id": "sqlite", "label": "SQLite", "needs_login": False, "driver": True}]
    mysql = importlib.util.find_spec("pymysql") is not None
    if mysql or shutil.which("mysql") or shutil.which("mariadb"):
        found.append({
            "id": "mysql",
            "label": "MySQL / MariaDB",
            "needs_login": True,
            "driver": mysql,
        })
    postgres = importlib.util.find_spec("psycopg") is not None or importlib.util.find_spec("psycopg2") is not None
    if postgres or shutil.which("psql"):
        found.append({
            "id": "postgres",
            "label": "PostgreSQL",
            "needs_login": True,
            "driver": postgres,
        })
    return found


def standard_folder(value: str, name: str) -> bool:
    """True only for the built-in ``./name`` folder, not a custom path."""
    text = str(value or "").strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.strip("/") == name


def status(state_dir: Path | str) -> dict[str, Any]:
    """What the settings screen may show. The password is not included."""
    row = _record(state_dir)
    current = [item["id"] for item in engines() if item.get("driver")]
    if not row:
        return {
            "bound": False,
            "degraded": False,
            "engine": "",
            "label": "",
            "engines": engines(),
            "ready": current,
        }
    return {
        "bound": bool(row.get("bound")),
        "degraded": bool(row.get("degraded")),
        "engine": str(row.get("engine") or ""),
        "label": _label(str(row.get("engine") or "")),
        "host": str(row.get("host") or ""),
        "port": int(row.get("port") or 0),
        "user": str(row.get("user") or ""),
        "name": str(row.get("name") or ""),
        "engines": engines(),
        "ready": current,
    }


def active(state_dir: Path | str) -> bool:
    """True when settings must be read from the database, not from JSON."""
    row = _record(state_dir)
    if not row or not row.get("bound") or row.get("degraded"):
        return False
    if _probe(state_dir, row):
        return True
    _mark_degraded(state_dir, True)
    return False


def read_state_document(state_dir: Path | str, filename: str) -> dict | None:
    if filename not in _DOCUMENTS or not active(state_dir):
        return None
    found = _get(state_dir, filename)
    return found if isinstance(found, dict) else {}


def write_state_document(state_dir: Path | str, filename: str, data: dict) -> bool:
    if filename not in _DOCUMENTS or not active(state_dir):
        return False
    _put(state_dir, filename, data if isinstance(data, dict) else {})
    return True


def bind(state_dir: Path | str, spec: dict[str, Any]) -> dict[str, Any]:
    """Create the database, copy the JSON files in, check them, then remove the files."""
    engine = str((spec or {}).get("engine") or "").strip().lower()
    known = {row["id"]: row for row in engines()}
    if engine not in known:
        return {"ok": False, "error": "That database is not available on this computer."}
    if not known[engine].get("driver"):
        return {"ok": False, "error": "The database driver is not installed."}
    if _record(state_dir).get("bound"):
        return {"ok": False, "error": "Kerniq is already using a database. Unbind it first."}
    built = _spec_from_user(state_dir, engine, spec or {})
    if built.get("error"):
        return {"ok": False, "error": built["error"]}
    row = built["row"]
    try:
        _prepare(state_dir, row)
        copied = _copy_files_to_db(state_dir, row)
    except Exception:
        return {"ok": False, "error": "The database was reached, but the tables could not be written."}
    if not copied.get("ok"):
        return copied
    row["bound"] = True
    row["degraded"] = False
    _save_record(state_dir, row)
    _delete_documents(state_dir)
    return {"ok": True, "engine": engine}


def unbind(state_dir: Path | str) -> dict[str, Any]:
    """Copy rows back to JSON, check them, drop the Kerniq table, keep the login."""
    row = _record(state_dir)
    if not row or not row.get("bound"):
        return {"ok": False, "error": "Kerniq is not using a database."}
    if not _probe(state_dir, row, force=True):
        return {"ok": False, "error": "The database is not answering, so nothing was unbound."}
    try:
        moved = _copy_db_to_files(state_dir, row)
    except Exception:
        return {"ok": False, "error": "The rows could not be written back to files."}
    if not moved.get("ok"):
        return moved
    try:
        _drop(state_dir, row)
    except Exception:
        return {"ok": False, "error": "The files were written, but the database table could not be removed."}
    row["bound"] = False
    row["degraded"] = False
    _save_record(state_dir, row)
    return {"ok": True}


def resume(state_dir: Path | str) -> dict[str, Any]:
    """The database is back. Move file changes into it when the files have any."""
    row = _record(state_dir)
    if not row or not row.get("bound"):
        return {"ok": False, "error": "Kerniq is not tied to a database."}
    if not _probe(state_dir, row, force=True):
        _mark_degraded(state_dir, True)
        return {"ok": False, "error": "The database is still not answering. Files stay in use."}
    if _files_have_data(state_dir):
        try:
            copied = _copy_files_to_db(state_dir, row)
        except Exception:
            return {"ok": False, "error": "The database answered, but the files could not be moved in."}
        if not copied.get("ok"):
            return copied
        _delete_documents(state_dir)
    row["degraded"] = False
    row["bound"] = True
    _save_record(state_dir, row)
    _PROBE.pop(str(Path(state_dir)), None)
    return {"ok": True}


def maybe_ask(state_dir: Path | str) -> None:
    """On a terminal, ask once per call whether a dead database has returned."""
    info = status(state_dir)
    if not info.get("bound") or not info.get("degraded"):
        return
    if not sys.stdin or not sys.stdin.isatty():
        return
    print("The database Kerniq was using is not answering. Settings are in files.")
    try:
        answer = input("Has that database come back? [y/N]: ")
    except EOFError:
        return
    if answer.strip().lower() not in {"y", "yes", "1"}:
        print("Files stay in use. Kerniq will ask again the next time it starts.")
        return
    result = resume(state_dir)
    print(result.get("error") or "The database is in use again.")


def ask_database() -> dict[str, Any] | None:
    """Ask which database to use. Enter skips. Does not connect."""
    if not sys.stdin or not sys.stdin.isatty():
        return None
    print("Kerniq can keep settings in a database instead of JSON files.")
    print("This is optional. Press Enter to skip it. Settings then stay in files.")
    try:
        answer = input("Look for a database and use it? [y/N]: ")
    except EOFError:
        return None
    if answer.strip().lower() not in {"y", "yes", "1"}:
        print("Settings stay in JSON files.")
        return None
    choices = [row for row in engines() if row.get("driver")]
    if not choices:
        print("No usable database driver was found. Settings stay in JSON files.")
        return None
    if len(choices) == 1:
        picked = choices[0]
        print(f"Using {picked['label']}.")
    else:
        for index, row in enumerate(choices, 1):
            print(f"  {index}. {row['label']}")
        try:
            raw = input("Choose: ").strip()
            picked = choices[int(raw) - 1]
        except (EOFError, ValueError, IndexError):
            print("No database was selected. Settings stay in JSON files.")
            return None
    spec: dict[str, Any] = {"engine": picked["id"], "name": "kerniq"}
    if picked.get("needs_login"):
        try:
            spec["host"] = input("Host [127.0.0.1]: ").strip() or "127.0.0.1"
            spec["port"] = input("Port: ").strip()
            spec["user"] = input("User: ").strip()
            import getpass

            spec["password"] = getpass.getpass("Password: ")
            spec["name"] = input("Database name [kerniq]: ").strip() or "kerniq"
        except EOFError:
            print("Cancelled. Settings stay in JSON files.")
            return None
    return spec


def offer_install(state_dir: Path | str) -> None:
    """Ask during installation, then connect. One ready driver is chosen without a menu."""
    spec = ask_database()
    if not spec:
        return
    result = bind(state_dir, spec)
    label = spec.get("engine") or "database"
    print(result.get("error") or f"{label} is ready.")


def service_size(state_dir: Path | str) -> dict[str, Any]:
    """Bytes used by Kerniq's own data. ``measurable`` is false when it cannot be known."""
    root = Path(state_dir)
    row = _record(state_dir)
    if row and row.get("bound") and not row.get("degraded") and row.get("engine") in {"mysql", "postgres"}:
        measured = _remote_bytes(state_dir, row)
        if measured is None:
            return {"measurable": False, "used": 0, "limit": _service_limit(root)}
        return {"measurable": True, "used": measured, "limit": _service_limit(root), "full": measured >= _service_limit(root)}
    if not root.is_dir():
        return {"measurable": True, "used": 0, "limit": _service_limit(root), "full": False}
    total = 0
    try:
        for path in root.rglob("*"):
            if not path.is_file() or path.is_symlink():
                continue
            try:
                total += path.stat().st_size
            except OSError:
                continue
    except OSError:
        return {"measurable": False, "used": 0, "limit": _service_limit(root)}
    limit = _service_limit(root)
    return {"measurable": True, "used": total, "limit": limit, "full": total >= limit}


def set_service_limit(state_dir: Path | str, limit: int) -> dict[str, Any]:
    path = Path(state_dir) / "memory.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"service_limit": max(1, int(limit))}), encoding="utf-8")
    return service_size(state_dir)


def _service_limit(root: Path) -> int:
    path = root / "memory.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return max(1, int(data.get("service_limit") or 512 * 1024 * 1024))
    except (OSError, ValueError, TypeError):
        return 512 * 1024 * 1024


def _label(engine: str) -> str:
    for row in engines():
        if row["id"] == engine:
            return str(row["label"])
    return engine


def _path(state_dir: Path | str) -> Path:
    return Path(state_dir) / _FILE


def _record(state_dir: Path | str) -> dict[str, Any]:
    path = _path(state_dir)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    stored = data.get("password")
    if isinstance(stored, str) and stored:
        data["password"] = decrypt_secret(state_dir, stored)
    return data


def _save_record(state_dir: Path | str, row: dict[str, Any]) -> None:
    stored = dict(row)
    password = str(stored.get("password") or "")
    stored["password"] = encrypt_secret(state_dir, password) if password else ""
    path = _path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({k: v for k, v in stored.items() if k != "error"}), encoding="utf-8")


def _mark_degraded(state_dir: Path | str, flag: bool) -> None:
    row = _record(state_dir)
    if not row:
        return
    row["degraded"] = bool(flag)
    _save_record(state_dir, row)
    _PROBE.pop(str(Path(state_dir)), None)


def _spec_from_user(state_dir: Path | str, engine: str, spec: dict[str, Any]) -> dict[str, Any]:
    name = str(spec.get("name") or "kerniq").strip() or "kerniq"
    if engine != "sqlite" and not database_name_ok(name):
        return {"error": "Database name must be letters, digits, and underscores."}
    if engine == "sqlite":
        return {"row": {"engine": "sqlite", "name": "kerniq", "host": "", "port": 0, "user": "", "password": "", "bound": False, "degraded": False}}
    host = str(spec.get("host") or "127.0.0.1").strip()
    if not host or any(ch in host for ch in " /@\\"):
        return {"error": "Database host is not valid."}
    try:
        port = int(spec.get("port") or (3306 if engine == "mysql" else 5432))
    except (TypeError, ValueError):
        return {"error": "Database port is not valid."}
    if port < 1 or port > 65535:
        return {"error": "Database port is not valid."}
    user = str(spec.get("user") or "")
    password = str(spec.get("password") or "")
    if engine == "mysql":
        created = provision_mysql(host=host, port=port, user=user, password=password, name=name)
        if not created.get("ok"):
            return {"error": created.get("error") or "MySQL was not created."}
    elif engine == "postgres":
        made = _create_postgres(host, port, user, password, name)
        if not made.get("ok"):
            return made
    return {"row": {"engine": engine, "name": name, "host": host, "port": port, "user": user, "password": password, "bound": False, "degraded": False}}


def _probe(state_dir: Path | str, row: dict[str, Any], force: bool = False) -> bool:
    key = str(Path(state_dir))
    now = time.monotonic()
    cached = _PROBE.get(key)
    if cached and not force and now - cached[0] < 15:
        return cached[1]
    ok = False
    try:
        conn = _connect(state_dir, row)
        try:
            _ensure_table(conn, str(row.get("engine") or ""))
            ok = True
        finally:
            conn.close()
    except Exception:
        ok = False
    _PROBE[key] = (now, ok)
    return ok


def _prepare(state_dir: Path | str, row: dict[str, Any]) -> None:
    conn = _connect(state_dir, row)
    try:
        _ensure_table(conn, str(row.get("engine") or ""))
    finally:
        conn.close()


def _connect(state_dir: Path | str, row: dict[str, Any]):
    engine = str(row.get("engine") or "")
    if engine == "sqlite":
        path = Path(state_dir) / "kerniq.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        return conn
    if engine == "mysql":
        import pymysql

        return pymysql.connect(
            host=str(row.get("host") or "127.0.0.1"),
            port=int(row.get("port") or 3306),
            user=str(row.get("user") or ""),
            password=str(row.get("password") or ""),
            database=str(row.get("name") or "kerniq"),
            autocommit=True,
            connect_timeout=8,
            charset="utf8mb4",
        )
    if engine == "postgres":
        return _postgres_connect(row)
    raise RuntimeError("unknown database")


def _postgres_connect(row: dict[str, Any]):
    kwargs = dict(
        host=str(row.get("host") or "127.0.0.1"),
        port=int(row.get("port") or 5432),
        user=str(row.get("user") or ""),
        password=str(row.get("password") or ""),
        dbname=str(row.get("name") or "kerniq"),
    )
    try:
        import psycopg

        return psycopg.connect(**kwargs, connect_timeout=8, autocommit=True)
    except ImportError:
        import psycopg2

        conn = psycopg2.connect(**kwargs, connect_timeout=8)
        conn.autocommit = True
        return conn


def _create_postgres(host: str, port: int, user: str, password: str, name: str) -> dict[str, Any]:
    try:
        conn = _postgres_connect({"host": host, "port": port, "user": user, "password": password, "name": "postgres"})
    except Exception:
        return {"ok": False, "error": "Could not connect to PostgreSQL. Check the host, user, and password."}
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,))
        if cur.fetchone() is None:
            cur.execute(f'CREATE DATABASE "{name}"')
        cur.close()
    except Exception:
        return {"ok": False, "error": "Connected, but the database could not be created."}
    finally:
        conn.close()
    return {"ok": True}


def _placeholder(engine: str) -> str:
    return "?" if engine == "sqlite" else "%s"


def _ensure_table(conn, engine: str) -> None:
    if engine == "mysql":
        sql = (
            f"CREATE TABLE IF NOT EXISTS {_TABLE} ("
            "namespace VARCHAR(64) NOT NULL, item_key VARCHAR(191) NOT NULL, "
            "body LONGTEXT NOT NULL, PRIMARY KEY (namespace, item_key)) "
            "CHARACTER SET utf8mb4"
        )
    else:
        sql = (
            f"CREATE TABLE IF NOT EXISTS {_TABLE} ("
            "namespace TEXT NOT NULL, item_key TEXT NOT NULL, body TEXT NOT NULL, "
            "PRIMARY KEY (namespace, item_key))"
        )
    cur = conn.cursor()
    cur.execute(sql)
    if engine == "sqlite":
        conn.commit()
    cur.close()


def _get(state_dir: Path | str, filename: str) -> dict | None:
    row = _record(state_dir)
    engine = str(row.get("engine") or "")
    mark = _placeholder(engine)
    conn = _connect(state_dir, row)
    try:
        cur = conn.cursor()
        cur.execute(
            f"SELECT body FROM {_TABLE} WHERE namespace = {mark} AND item_key = {mark}",
            ("file", filename),
        )
        found = cur.fetchone()
        cur.close()
    finally:
        conn.close()
    if not found:
        return {}
    body = found[0] if not isinstance(found, dict) else found.get("body")
    if hasattr(found, "keys") and not isinstance(found, dict):
        body = found[0]
    try:
        data = json.loads(body or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _put(state_dir: Path | str, filename: str, data: dict) -> None:
    row = _record(state_dir)
    engine = str(row.get("engine") or "")
    mark = _placeholder(engine)
    body = json.dumps(data, ensure_ascii=False)
    conn = _connect(state_dir, row)
    try:
        cur = conn.cursor()
        if engine == "sqlite":
            cur.execute(
                f"INSERT INTO {_TABLE} (namespace, item_key, body) VALUES ({mark}, {mark}, {mark}) "
                f"ON CONFLICT(namespace, item_key) DO UPDATE SET body = excluded.body",
                ("file", filename, body),
            )
            conn.commit()
        elif engine == "mysql":
            cur.execute(
                f"INSERT INTO {_TABLE} (namespace, item_key, body) VALUES ({mark}, {mark}, {mark}) "
                f"ON DUPLICATE KEY UPDATE body = VALUES(body)",
                ("file", filename, body),
            )
        else:
            cur.execute(
                f"INSERT INTO {_TABLE} (namespace, item_key, body) VALUES ({mark}, {mark}, {mark}) "
                "ON CONFLICT (namespace, item_key) DO UPDATE SET body = EXCLUDED.body",
                ("file", filename, body),
            )
        cur.close()
    finally:
        conn.close()


def _drop(state_dir: Path | str, row: dict[str, Any]) -> None:
    conn = _connect(state_dir, row)
    try:
        cur = conn.cursor()
        cur.execute(f"DROP TABLE IF EXISTS {_TABLE}")
        if str(row.get("engine") or "") == "sqlite":
            conn.commit()
        cur.close()
    finally:
        conn.close()


def _copy_files_to_db(state_dir: Path | str, row: dict[str, Any]) -> dict[str, Any]:
    from Kerniq.settings.file import direct_files, read_state_file
    from Kerniq.settings.secrets import open_settings
    from Kerniq.settings.ui_store import UiSettings

    with direct_files():
        payloads = {}
        for name in _DOCUMENTS:
            data = read_state_file(state_dir, name)
            payloads[name] = data if isinstance(data, dict) else {}
    try:
        UiSettings.model_validate(open_settings(state_dir, payloads.get("settings.json") or {}))
    except Exception:
        return {"ok": False, "error": "settings.json did not validate, so it was not moved."}
    for name, data in payloads.items():
        _put_direct(state_dir, row, name, data)
    for name, data in payloads.items():
        back = _get_direct(state_dir, row, name)
        if back != data:
            return {"ok": False, "error": f"{name} did not match after it was written to the database."}
    return {"ok": True}


def _copy_db_to_files(state_dir: Path | str, row: dict[str, Any]) -> dict[str, Any]:
    from Kerniq.settings.file import direct_files, read_state_file, write_state_file
    from Kerniq.settings.secrets import open_settings
    from Kerniq.settings.ui_store import UiSettings

    pulled = {}
    for name in _DOCUMENTS:
        data = _get_direct(state_dir, row, name)
        pulled[name] = data if isinstance(data, dict) else {}
    try:
        UiSettings.model_validate(open_settings(state_dir, pulled.get("settings.json") or {}))
    except Exception:
        return {"ok": False, "error": "The database settings did not validate, so the files were not replaced."}
    with direct_files():
        for name, data in pulled.items():
            write_state_file(state_dir, name, data)
            back = read_state_file(state_dir, name)
            if back != data:
                return {"ok": False, "error": f"{name} did not match after it was written to a file."}
    return {"ok": True}


def _put_direct(state_dir: Path | str, row: dict[str, Any], filename: str, data: dict) -> None:
    engine = str(row.get("engine") or "")
    mark = _placeholder(engine)
    body = json.dumps(data, ensure_ascii=False)
    conn = _connect(state_dir, row)
    try:
        _ensure_table(conn, engine)
        cur = conn.cursor()
        if engine == "sqlite":
            cur.execute(
                f"INSERT INTO {_TABLE} (namespace, item_key, body) VALUES ({mark}, {mark}, {mark}) "
                "ON CONFLICT(namespace, item_key) DO UPDATE SET body = excluded.body",
                ("file", filename, body),
            )
            conn.commit()
        elif engine == "mysql":
            cur.execute(
                f"INSERT INTO {_TABLE} (namespace, item_key, body) VALUES ({mark}, {mark}, {mark}) "
                "ON DUPLICATE KEY UPDATE body = VALUES(body)",
                ("file", filename, body),
            )
        else:
            cur.execute(
                f"INSERT INTO {_TABLE} (namespace, item_key, body) VALUES ({mark}, {mark}, {mark}) "
                "ON CONFLICT (namespace, item_key) DO UPDATE SET body = EXCLUDED.body",
                ("file", filename, body),
            )
        cur.close()
    finally:
        conn.close()


def _get_direct(state_dir: Path | str, row: dict[str, Any], filename: str) -> dict:
    engine = str(row.get("engine") or "")
    mark = _placeholder(engine)
    conn = _connect(state_dir, row)
    try:
        cur = conn.cursor()
        cur.execute(
            f"SELECT body FROM {_TABLE} WHERE namespace = {mark} AND item_key = {mark}",
            ("file", filename),
        )
        found = cur.fetchone()
        cur.close()
    finally:
        conn.close()
    if not found:
        return {}
    body = found[0]
    try:
        data = json.loads(body or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _files_have_data(state_dir: Path | str) -> bool:
    from Kerniq.settings.file import direct_files, read_state_file

    with direct_files():
        for name in _DOCUMENTS:
            data = read_state_file(state_dir, name)
            if isinstance(data, dict) and data:
                return True
    return False


def _delete_documents(state_dir: Path | str) -> None:
    root = Path(state_dir)
    for name in _DOCUMENTS:
        path = root / name
        try:
            if path.is_file():
                path.unlink()
        except OSError:
            continue


def _remote_bytes(state_dir: Path | str, row: dict[str, Any]) -> int | None:
    engine = str(row.get("engine") or "")
    try:
        conn = _connect(state_dir, row)
    except Exception:
        return None
    try:
        cur = conn.cursor()
        if engine == "mysql":
            cur.execute(
                "SELECT COALESCE(SUM(data_length + index_length), 0) "
                "FROM information_schema.tables WHERE table_schema = %s AND table_name = %s",
                (str(row.get("name") or ""), _TABLE),
            )
        elif engine == "postgres":
            cur.execute("SELECT pg_total_relation_size(%s)", (_TABLE,))
        else:
            cur.close()
            return None
        found = cur.fetchone()
        cur.close()
    except Exception:
        return None
    finally:
        conn.close()
    if not found:
        return None
    try:
        return int(found[0] or 0)
    except (TypeError, ValueError):
        return None
