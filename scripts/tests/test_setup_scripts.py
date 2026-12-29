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


class StateBucketTestCase(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.backend = self.root / "infrastructure/backend.hcl"
        self.backend.parent.mkdir()
        self.script = self.root / "scripts/setup_state_bucket.sh"
        self.script.parent.mkdir()
        self.script.write_bytes((ROOT / "scripts/setup_state_bucket.sh").read_bytes())
        aws = self.root / "aws"
        aws.write_text("""#!/bin/sh
echo "$2" >> calls
case "$2" in
  get-caller-identity) echo 123456789012 ;;
  head-bucket)
    if [ "$STATUS" != 200 ]; then
      echo "An error occurred ($STATUS) when calling the HeadBucket operation: error" >&2
      exit 254
    fi ;;
  get-bucket-location) echo '{"LocationConstraint":"ap-northeast-1"}' ;;
  get-public-access-block) echo '{"PublicAccessBlockConfiguration":{"BlockPublicAcls":true,
    "IgnorePublicAcls":true,"BlockPublicPolicy":true,"RestrictPublicBuckets":true}}' ;;
  get-bucket-versioning) echo '{"Status":"Enabled"}' ;;
  get-bucket-encryption) echo '{"ServerSideEncryptionConfiguration":{"Rules":[
    {"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}}' ;;
  create-bucket|put-*) ;;
  *) exit 1 ;;
esac
""", encoding="utf-8")
        aws.chmod(0o700)

    def run_setup(self, status: int, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.script), "test-state-bucket", "--key", "dev/terraform.tfstate", *args],
            cwd=self.root, capture_output=True, text=True,
            env={**os.environ, "PATH": f"{self.root}:{os.environ['PATH']}", "STATUS": str(status)},
        )

    def test_create_requires_missing_bucket_and_opt_in(self) -> None:
        self.assertEqual(self.run_setup(404).returncode, 2)
        self.assertNotEqual(self.run_setup(403, "--create").returncode, 0)
        self.assertFalse(self.backend.exists())
        self.assertNotIn("create-bucket", (self.root / "calls").read_text())
        result = self.run_setup(404, "--create")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("create-bucket", (self.root / "calls").read_text())
        self.assertEqual(self.backend.read_text(), 'bucket = "test-state-bucket"\n'
                         'key    = "dev/terraform.tfstate"\nregion = "ap-northeast-1"\n')

    def test_existing_bucket_and_backend_are_not_modified(self) -> None:
        result = self.run_setup(200, "--create")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotRegex((self.root / "calls").read_text(), "create-bucket|put-")
        self.backend.write_text('key = "other/terraform.tfstate"')
        self.assertNotEqual(self.run_setup(200).returncode, 0)
        self.assertEqual(self.backend.read_text(), 'key = "other/terraform.tfstate"')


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
                        env={
                            **os.environ,
                            "ISSUE_SYNC_TOOLING": "1",
                            "PATH": f"{temp_dir}:{os.environ['PATH']}",
                        },
                        capture_output=True,
                        text=True,
                    )
                    self.assertRegex(result.stdout, rf"(?m)^{expected}\s+node\s+:")

    def test_host_check_requires_only_working_docker(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            docker = Path(temp_dir) / "docker"
            env = {"PATH": temp_dir}
            result = subprocess.run(
                ["/bin/bash", str(ROOT / "scripts/check_tools.sh")],
                env=env, capture_output=True, text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("docker compose", result.stderr)

            docker.write_text(
                '#!/bin/sh\n'
                'case "$*" in "compose version") echo "Docker Compose v2";; '
                '"info") [ "$DAEMON_READY" = yes ];; *) exit 1;; esac\n',
                encoding="utf-8",
            )
            docker.chmod(0o755)
            node = Path(temp_dir) / "node"
            node.write_text('#!/bin/sh\nprintf "v23.9.0\\n"\n', encoding="utf-8")
            node.chmod(0o755)
            result = subprocess.run(
                ["/bin/bash", str(ROOT / "scripts/check_tools.sh")],
                env=env, capture_output=True, text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("docker daemon", result.stderr)

            result = subprocess.run(
                ["/bin/bash", str(ROOT / "scripts/check_tools.sh"), "--with-docker"],
                env={**env, "DAEMON_READY": "yes"}, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_installer_builds_container_without_installing_host_tools(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            docker = root / "docker"
            log = root / "docker.log"
            docker.write_text(
                '#!/bin/sh\ncase "$*" in\n'
                '  "compose version") echo "Docker Compose v2";;\n'
                '  "info") :;;\n'
                '  "compose -f "*) printf "%s\\n" "$*" >> "$TEST_LOG";;\n'
                '  *) exit 1;;\nesac\n',
                encoding="utf-8",
            )
            docker.chmod(0o755)
            env = {
                **os.environ,
                "ISSUE_SYNC_TOOLING": "",
                "PATH": f"{root}:/usr/bin:/bin",
                "TEST_LOG": str(log),
            }
            result = subprocess.run(
                ["/bin/bash", str(ROOT / "scripts/install_tools.sh"), "--check"],
                env=env, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(log.exists())
            result = subprocess.run(
                ["/bin/bash", str(ROOT / "scripts/install_tools.sh")],
                env=env, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(log.read_text(encoding="utf-8").endswith(" build tools\n"))
            result = subprocess.run(
                ["/bin/bash", str(ROOT / "scripts/install_tools.sh"), "--force", "--without-gh"],
                env=env, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("build --no-cache tools", log.read_text(encoding="utf-8"))

    @unittest.skipUnless(os.environ.get("ISSUE_SYNC_TOOLING") == "1", "requires the tools image")
    def test_aws_cli_interactive_output_does_not_require_a_pager(self) -> None:
        import errno
        import pty
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = b'{"TableNames":["test-table"]}'
                self.send_response(200)
                self.send_header("Content-Type", "application/x-amz-json-1.0")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args: object) -> None:
                pass

        with tempfile.TemporaryDirectory() as temp_dir, HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            master, slave = pty.openpty()
            try:
                env = {
                    **os.environ,
                    "HOME": temp_dir,
                    "PAGER": "/nonexistent-pager",
                    "AWS_EC2_METADATA_DISABLED": "true",
                    "NO_PROXY": "127.0.0.1,localhost",
                }
                for key in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE", "AWS_CONFIG_FILE",
                            "AWS_SHARED_CREDENTIALS_FILE", "AWS_ENDPOINT_URL"):
                    env.pop(key, None)
                result = subprocess.run(
                    [
                        "aws", "dynamodb", "list-tables", "--no-sign-request",
                        "--region", "us-east-1", "--endpoint-url",
                        f"http://127.0.0.1:{server.server_port}",
                    ],
                    env=env, stdin=subprocess.DEVNULL, stdout=slave, stderr=slave, timeout=20,
                )
                os.close(slave)
                slave = -1
                try:
                    output = os.read(master, 65536).decode(errors="replace")
                except OSError as exc:
                    if exc.errno != errno.EIO:
                        raise
                    output = ""
                self.assertEqual(result.returncode, 0, output)
                self.assertIn("test-table", output)
            finally:
                os.close(master)
                if slave != -1:
                    os.close(slave)
                server.shutdown()
                thread.join()

    def test_frontend_deploy_checks_inputs_before_running_commands(self) -> None:
        result = subprocess.run(
            ["/bin/bash", str(ROOT / "scripts/deploy_frontend.sh")],
            env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("NEXT_PUBLIC_API_BASE_URL", result.stderr)

    def test_frontend_deploy_uses_build_output_and_public_environment(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            scripts = root / "scripts"
            frontend = root / "frontend"
            bin_dir = root / "bin"
            for directory in (scripts, frontend, bin_dir):
                directory.mkdir()
            (scripts / "deploy_frontend.sh").write_text(
                (ROOT / "scripts/deploy_frontend.sh").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            (bin_dir / "npm").write_text(
                '#!/bin/sh\nprintf "npm %s\\n" "$*" >> "$TEST_LOG"\n'
                'if [ "$1" = run ]; then\n'
                '  [ "$NEXT_PUBLIC_DEV_AUTH" = false ] || exit 1\n'
                '  [ "$NEXT_PUBLIC_API_BASE_URL" = https://api.example.test ] || exit 1\n'
                '  mkdir -p out/_next/static && touch out/index.html\n'
                'fi\n',
                encoding="utf-8",
            )
            for command in ("aws", "python3"):
                (bin_dir / command).write_text(
                    f'#!/bin/sh\nprintf "{command} %s\\n" "$*" >> "$TEST_LOG"\n',
                    encoding="utf-8",
                )
            for executable in bin_dir.iterdir():
                executable.chmod(0o755)
            log = root / "commands.log"
            result = subprocess.run(
                ["/bin/bash", str(scripts / "deploy_frontend.sh")],
                env={
                    "PATH": f"{bin_dir}:/usr/bin:/bin",
                    "TEST_LOG": str(log),
                    "NEXT_PUBLIC_API_BASE_URL": "https://api.example.test",
                    "NEXT_PUBLIC_COGNITO_DOMAIN": "https://auth.example.test",
                    "NEXT_PUBLIC_COGNITO_CLIENT_ID": "client",
                    "FRONTEND_S3_BUCKET": "example-bucket",
                    "CLOUDFRONT_DISTRIBUTION_ID": "distribution",
                },
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            commands = log.read_text(encoding="utf-8").splitlines()
            self.assertEqual(commands[0], "npm ci --no-audit --no-fund")
            self.assertEqual(commands[1], "npm run build")
            self.assertTrue(commands[2].startswith("aws s3 sync out/_next/static/"))
            self.assertTrue(commands[3].startswith("aws s3 sync out/"))
            self.assertTrue(commands[4].startswith("aws cloudfront create-invalidation"))
            self.assertTrue(commands[5].startswith("python3 "))

    def test_manifest_binds_to_loopback_unless_container_mode_is_requested(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            for args, expected in (([], "127.0.0.1"), (["--bind", "0.0.0.0"], "0.0.0.0")):
                with self.subTest(address=expected):
                    argv = [
                        "manifest", "--org", "example", "--output-key",
                        str(Path(temp_dir) / "key.pem"), *args,
                    ]
                    with patch.object(sys, "argv", argv), \
                            patch.object(CREATE_MANIFEST, "HTTPServer", side_effect=OSError("stop")) as server:
                        with self.assertRaisesRegex(OSError, "stop"):
                            CREATE_MANIFEST.main()
                        self.assertEqual(server.call_args.args[0], (expected, 8787))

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
