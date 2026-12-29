from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


MANAGE_TFVARS = load_module(
    "manage_tfvars",
    ROOT / ".github/skills/setup-environment/scripts/manage_tfvars.py",
)
CREATE_MANIFEST = load_module(
    "create_github_app_manifest",
    ROOT / ".github/skills/setup-environment/scripts/create_github_app_manifest.py",
)
CONFIGURE_GITHUB = load_module("configure_github", ROOT / "scripts/configure_github.py")
PRUNE_FRONTEND_ASSETS = load_module(
    "prune_frontend_assets",
    ROOT / "scripts/prune_frontend_assets.py",
)


class SetupScriptsTestCase(unittest.TestCase):
    def test_node_version_check_enforces_supported_versions(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            node = Path(temp_dir) / "node"
            for version, expected in (
                ("20.19.0", "OLD"),
                ("21.0.0", "OLD"),
                ("22.13.0", "OLD"),
                ("22.17.9", "OLD"),
                ("22.18.0", "OK"),
                ("23.0.0", "OLD"),
                ("24.0.0", "OK"),
            ):
                with self.subTest(version=version):
                    node.write_text(f"#!/bin/sh\nprintf 'v{version}\\n'\n", encoding="utf-8")
                    node.chmod(0o755)
                    result = subprocess.run(
                        ["bash", str(ROOT / "scripts/check_tools.sh"), "--without-gh"],
                        env={**os.environ, "PATH": f"{temp_dir}:{os.environ['PATH']}"},
                        capture_output=True,
                        text=True,
                    )
                    self.assertRegex(result.stdout, rf"(?m)^{expected}\s+node\s+:")

    def test_tfvars_uses_terraform_defaults_and_replaces_indented_heredoc(self) -> None:
        defaults = MANAGE_TFVARS.terraform_defaults(
            (ROOT / "infrastructure/variables.tf").read_text(encoding="utf-8")
        )
        self.assertEqual(defaults["allowed_cidrs"], [])

        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            example = temp / "terraform.tfvars.example"
            variables = temp / "variables.tf"
            tfvars = temp / "terraform.tfvars"
            example.write_text(
                "# Access ranges\nallowed_cidrs = [\"203.0.113.10/32\"]\n"
                "github_private_key = \"\"\n",
                encoding="utf-8",
            )
            variables.write_text(
                'variable "allowed_cidrs" {\n  default = []\n}\n'
                'variable "github_private_key" {\n  default = ""\n}\n',
                encoding="utf-8",
            )
            tfvars.write_text(
                "  github_private_key = <<-PEM\n"
                "    old private key\n"
                "  PEM\n",
                encoding="utf-8",
            )
            _, parsed = MANAGE_TFVARS.scan(tfvars.read_text(encoding="utf-8"))
            self.assertEqual(parsed["github_private_key"][2], "    old private key")

            inspected = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / ".github/skills/setup-environment/scripts/manage_tfvars.py"),
                    "--tfvars",
                    str(tfvars),
                    "--example",
                    str(example),
                    "--variables",
                    str(variables),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertIn("allowed_cidrs = []", inspected.stdout)

            subprocess.run(
                [
                    sys.executable,
                    str(ROOT / ".github/skills/setup-environment/scripts/manage_tfvars.py"),
                    "--tfvars",
                    str(tfvars),
                    "--example",
                    str(example),
                    "--variables",
                    str(variables),
                    "--set",
                    "github_private_key=new-key",
                    "--sync-missing-keys",
                ],
                check=True,
                capture_output=True,
                text=True,
            )

            content = tfvars.read_text(encoding="utf-8")
            self.assertIn('github_private_key = "new-key"', content)
            self.assertIn("allowed_cidrs = []", content)
            self.assertNotIn("old private key", content)
            self.assertEqual(stat.S_IMODE(tfvars.stat().st_mode), 0o600)

            initialized_tfvars = temp / "initialized.tfvars"
            subprocess.run(
                [
                    sys.executable,
                    str(ROOT / ".github/skills/setup-environment/scripts/manage_tfvars.py"),
                    "--tfvars",
                    str(initialized_tfvars),
                    "--example",
                    str(example),
                    "--variables",
                    str(variables),
                    "--init",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertEqual(stat.S_IMODE(initialized_tfvars.stat().st_mode), 0o600)
    def test_manifest_private_key_is_created_and_replaced_with_private_mode(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            key_path = Path(temp_dir) / "private-key.pem"
            CREATE_MANIFEST.save_private_key(key_path, "first", overwrite=False)
            self.assertEqual(stat.S_IMODE(key_path.stat().st_mode), 0o600)
            with self.assertRaises(FileExistsError):
                CREATE_MANIFEST.save_private_key(key_path, "second", overwrite=False)
            self.assertEqual(key_path.read_text(encoding="utf-8"), "first")

            key_path.chmod(0o644)
            CREATE_MANIFEST.save_private_key(key_path, "replacement", overwrite=True)
            self.assertEqual(key_path.read_text(encoding="utf-8"), "replacement")
            self.assertEqual(stat.S_IMODE(key_path.stat().st_mode), 0o600)

    def test_verify_only_rejects_missing_events_and_installation_permissions(self) -> None:
        def verify(
            events: list[str],
            app_permissions: dict[str, str],
            install_permissions: dict[str, str],
        ) -> int:
            def api_request(_base, method, path, _token, _payload=None):
                if method == "GET" and path == "/app":
                    return 200, {
                        "name": "portal",
                        "id": 123,
                        "permissions": app_permissions,
                        "events": events,
                    }
                if method == "GET" and path == "/repos/org/repo/installation":
                    return 200, {"id": 456, "permissions": install_permissions}
                if method == "POST" and path == "/app/installations/456/access_tokens":
                    return 201, {"token": "installation-token"}
                if method == "GET" and path == "/repos/org/repo":
                    return 200, {}
                raise AssertionError((method, path))

            with patch.object(
                    CONFIGURE_GITHUB,
                    "_materialize_key_file",
                    return_value=(Path("/tmp/private-key.pem"), False),
                ), patch.object(
                    CONFIGURE_GITHUB, "_generate_app_jwt", return_value="app-jwt"
                ), patch.object(
                    CONFIGURE_GITHUB, "_api_request", side_effect=api_request
                ), redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                return CONFIGURE_GITHUB._verify_only(
                    "https://api.github.com",
                    "org",
                    "repo",
                    "123",
                    "456",
                    "/tmp/private-key.pem",
                    "",
                    "",
                )

        self.assertEqual(
            verify(
                ["issues", "issue_comment", "milestone"],
                {"issues": "write", "pull_requests": "read"},
                {"issues": "write", "pull_requests": "read"},
            ),
            1,
        )
        self.assertEqual(
            verify(
                ["issues", "issue_comment", "milestone", "pull_request"],
                {"issues": "write", "pull_requests": "read"},
                {"issues": "read", "pull_requests": "read"},
            ),
            1,
        )
        self.assertEqual(
            verify(
                ["issues", "issue_comment", "milestone", "pull_request"],
                {"issues": "write", "pull_requests": "read"},
                {"issues": "write"},
            ),
            1,
        )
        self.assertEqual(
            verify(
                ["issues", "issue_comment", "milestone", "pull_request"],
                {"issues": "write"},
                {"issues": "write", "pull_requests": "read"},
            ),
            1,
        )
        self.assertEqual(
            verify(
                ["issues", "issue_comment", "milestone", "pull_request"],
                {"issues": "write", "pull_requests": "read"},
                {"issues": "write", "pull_requests": "read"},
            ),
            0,
        )

    def test_asset_pruner_keeps_current_and_recent_objects(self) -> None:
        now = datetime.now(timezone.utc)
        objects = [
            {
                "Key": "_next/static/chunks/current.js",
                "LastModified": (now - timedelta(days=60)).isoformat(),
            },
            {
                "Key": "_next/static/chunks/old.js",
                "LastModified": (now - timedelta(days=31)).isoformat(),
            },
            {
                "Key": "_next/static/chunks/recent.js",
                "LastModified": (now - timedelta(days=5)).isoformat(),
            },
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            current_dir = Path(temp_dir)
            (current_dir / "chunks").mkdir()
            (current_dir / "chunks/current.js").write_text("current", encoding="utf-8")
            with patch.object(
                sys,
                "argv",
                [
                    "prune_frontend_assets.py",
                    "--bucket",
                    "portal-assets",
                    "--current-dir",
                    str(current_dir),
                    "--region",
                    "ap-northeast-1",
                ],
            ), patch.object(
                PRUNE_FRONTEND_ASSETS.subprocess,
                "run",
                side_effect=[SimpleNamespace(stdout=json.dumps({"Contents": objects})), None],
            ) as run:
                self.assertEqual(PRUNE_FRONTEND_ASSETS.main(), 0)

        deleted = [
            call.args[0][call.args[0].index("--key") + 1]
            for call in run.call_args_list
            if "delete-object" in call.args[0]
        ]
        self.assertEqual(deleted, ["_next/static/chunks/old.js"])


if __name__ == "__main__":
    unittest.main()
