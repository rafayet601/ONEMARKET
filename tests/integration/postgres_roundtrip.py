"""After clearance, verify a fresh PostgreSQL cluster and a committed row across restart."""
import json
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import uuid

from isolated import approved_images, invoke, service_config


def isolated_service(approved):
    database = service_config(approved, "postgres")
    # No inherited credentials, host ports or project volume. The anonymous
    # volume is initialized by Docker from the non-root image's data directory.
    database["environment"] = dict(POSTGRES_USER="simcheck", POSTGRES_DB="simcheck",
                                   POSTGRES_PASSWORD=secrets.token_hex(24))
    database["volumes"] = ["/var/lib/postgresql/data"]
    return {"services": {"postgres": database}, "networks": {"default": {"internal": True}}}


def roundtrip():
    approved = approved_images()
    if approved is None:
        return
    run = uuid.uuid4().hex
    project = "onemarket-pg-check-" + run
    with tempfile.TemporaryDirectory(prefix="onemarket-postgres-") as directory:
        definition = Path(directory) / "compose.json"
        definition.write_text(json.dumps(isolated_service(approved)))
        compose = ["compose", "-p", project, "-f", str(definition)]
        if invoke(*compose, "ps", "--all", "--quiet").strip():
            raise ValueError("refusing to reuse existing project")

        def start():
            invoke(*compose, "up", "--detach", "--no-build", "--no-recreate",
                   "--wait", "--wait-timeout", "120", "postgres", timeout=180)

        def query(sql):
            # Keep credentials out of process arguments and host logs.
            return invoke(*compose, "exec", "-T", "postgres", "sh", "-ec",
                          'export PGPASSWORD="$POSTGRES_PASSWORD"\n'
                          'exec psql -XAtq -v ON_ERROR_STOP=1 -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
                          payload=sql.encode(), timeout=40)

        print("Isolated PostgreSQL smoke project", project, flush=True)
        try:
            start()
            if query("SELECT current_setting('server_version_num')::int;") != b"170012\n":
                raise ValueError("unexpected PostgreSQL server version")
            query("BEGIN; CREATE TABLE sim_receipt(id text PRIMARY KEY); "
                  f"INSERT INTO sim_receipt VALUES ('{run}'); COMMIT;")
            invoke(*compose, "stop", "--timeout", "30", "postgres", timeout=45)
            start()
            if query("SELECT id FROM sim_receipt;") != (run + "\n").encode():
                raise ValueError("committed PostgreSQL row missing or changed after restart")
        finally:
            invoke(*compose, "down", "--volumes", "--timeout", "30", timeout=45)
    print("Verified one synthetic committed row after PostgreSQL restart")


if __name__ == "__main__":
    try:
        roundtrip()
    except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as err:
        sys.exit(f"PostgreSQL integration refused: {err}")
