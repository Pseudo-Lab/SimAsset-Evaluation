"""CLI for validating, storing and exporting an archived engine comparison locally."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unicodedata

from .engine_import_source import Archive, DATASET, build


def encoded_json(record):
    return json.dumps(record, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode()


def sql_payload(data):
    encoded = base64.b64encode(data).decode("ascii")
    return f"convert_from(decode('{encoded}', 'base64'), 'UTF8')::jsonb"


def db_query(container, sql):
    result = subprocess.run(
        ["docker", "exec", "-i", container, "psql", "-XqAt", "--set=ON_ERROR_STOP=1",
         "--username=postgres", "--dbname=simasset_engine"],
        input=sql, text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if result.returncode:
        raise ValueError(result.stderr.strip() or "could not execute PostgreSQL query")
    return result.stdout.strip()


def write_json(value, destination=None):
    serialized = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    if destination is None:
        sys.stdout.write(serialized)
        return
    destination = Path(unicodedata.normalize("NFC", str(destination)))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=destination.parent, delete=False
    ) as output:
        temp = Path(output.name)
        try:
            output.write(serialized)
            output.close()
            os.replace(temp, destination)
        finally:
            temp.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", default="simasset-engine-1217", help="dedicated local Docker container")
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("init", help="apply the additive comparison schema")
    audit = subcommands.add_parser("audit", help="check CSV coverage and reconcile measurements with raw evidence")
    audit.add_argument("source", type=Path)
    insert = subcommands.add_parser("import", help="audit and insert a complete archive transactionally")
    insert.add_argument("source", type=Path)
    export = subcommands.add_parser("export", help="write archive rows read from PostgreSQL")
    export.add_argument("--output", type=Path)

    args = parser.parse_args(argv)
    if not re.fullmatch(r"simasset-engine-[a-z0-9][a-z0-9-]*", args.container):
        parser.error("use a dedicated simasset-engine-* container")

    try:
        if args.command == "init":
            schema = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
            db_query(args.container, f"BEGIN;\n{schema}\nCOMMIT;")
        elif args.command == "export":
            result = db_query(args.container, f"SELECT engine_comparison.export('{DATASET}');")
            if not result:
                raise ValueError(f"dataset {DATASET} has not been imported")
            write_json(json.loads(result), args.output)
        else:
            archive = Archive(args.source)
            payload = build(archive)
            data = encoded_json(payload)
            fingerprint = hashlib.sha256(data).hexdigest()
            status = "valid"
            if args.command == "import":
                query = f"SELECT engine_comparison.ingest({sql_payload(data)}, '{fingerprint}');"
                status = db_query(args.container, query)
            write_json({"status": status, "dataset_id": DATASET, "fingerprint": fingerprint,
                        "original_runs": sum(row["repeat"] == 1 for row in payload["runs"]),
                        "repeat_runs": len(payload["repeat_pairs"]), "sources_hashed": len(archive.files)})
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
