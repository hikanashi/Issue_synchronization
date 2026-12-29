#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--current-dir", type=Path, required=True)
    parser.add_argument("--region", required=True)
    parser.add_argument("--retention-days", type=int, default=30)
    args = parser.parse_args()

    if args.retention_days < 1:
        parser.error("--retention-days must be greater than zero")
    if not args.current_dir.is_dir():
        parser.error(f"current asset directory does not exist: {args.current_dir}")

    current_keys = {
        f"_next/static/{path.relative_to(args.current_dir).as_posix()}"
        for path in args.current_dir.rglob("*")
        if path.is_file()
    }
    result = subprocess.run(
        [
            "aws",
            "s3api",
            "list-objects-v2",
            "--bucket",
            args.bucket,
            "--prefix",
            "_next/static/",
            "--region",
            args.region,
            "--output",
            "json",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    objects: list[dict[str, Any]] = json.loads(result.stdout).get("Contents") or []
    cutoff = datetime.now(timezone.utc) - timedelta(days=args.retention_days)

    for item in objects:
        key = str(item["Key"])
        modified = datetime.fromisoformat(str(item["LastModified"]).replace("Z", "+00:00"))
        if key in current_keys or modified >= cutoff:
            continue
        subprocess.run(
            [
                "aws",
                "s3api",
                "delete-object",
                "--bucket",
                args.bucket,
                "--key",
                key,
                "--region",
                args.region,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
