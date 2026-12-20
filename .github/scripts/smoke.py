#!/usr/bin/env python3
"""Render (via holo) and run container smoke tests for holo community templates.

Subcommands:
  targets [--base SHA --head SHA | --template NAME]  Print JSON array of template names.
  render <template>                                  Print the rendered Compose file to stdout.
  run <template>                                     Boot the template and wait for healthy.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib  # type: ignore[no-redef]


DEFAULT_TIMEOUT_SECONDS = 300
POLL_INTERVAL_SECONDS = 3
SMOKE_TMP_PLACEHOLDER = "${SMOKE_TMP_DIR}"
DOCKER_SOCKET = Path("/var/run/docker.sock")


class SmokeError(Exception):
    """Expected error in template selection, rendering, configuration, or container health."""


@dataclass(frozen=True)
class SmokeConfig:
    env: dict[str, str]
    timeout_seconds: int
    files: dict[str, str]


@dataclass(frozen=True)
class RenderContext:
    holo_bin: str
    repo_root: Path
    template: str
    tmp_dir: Path
    service_name: str | None = None


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def repo_root_from_script() -> Path:
    return Path(__file__).resolve().parents[2]


def discover_templates(repo_root: Path) -> list[str]:
    """Return sorted top-level template directories (non-hidden, with template.toml & compose.yml)."""
    templates: list[str] = []
    for entry in sorted(repo_root.iterdir(), key=lambda p: p.name):
        if entry.name.startswith(".") or entry.is_symlink() or not entry.is_dir():
            continue
        if (entry / "template.toml").is_file() and (entry / "compose.yml").is_file():
            templates.append(entry.name)
    return templates


def select_targets(
    repo_root: Path,
    base: str | None,
    head: str | None,
    template: str | None = None,
) -> list[str]:
    """Return templates to smoke-test based on an explicit name, PR diff, or full suite."""
    all_templates = discover_templates(repo_root)
    if template:
        if template not in all_templates:
            raise SmokeError(
                f"unknown template {template!r}; available: {', '.join(all_templates)}"
            )
        return [template]
    if not base and not head:
        return all_templates
    if not base or not head:
        raise SmokeError("both --base and --head must be given together")

    changed = changed_files_in_range(repo_root, base, head)
    template_set = set(all_templates)
    selected: set[str] = set()
    for path in changed:
        top = path.split("/", 1)[0]
        if top == ".github":
            return all_templates
        if top in template_set:
            selected.add(top)
    return sorted(selected)


def changed_files_in_range(repo_root: Path, base: str, head: str) -> list[str]:
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(repo_root),
            "diff",
            "--no-renames",
            "--name-only",
            "-z",
            f"{base}...{head}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise SmokeError(f"git diff failed: {proc.stderr.strip()}")
    return [path for path in proc.stdout.split("\0") if path]


def find_holo(explicit: str | None) -> str:
    candidate = explicit or os.environ.get("HOLO_BIN") or "holo"
    resolved = shutil.which(candidate)
    if not resolved:
        raise SmokeError(
            f"holo binary {candidate!r} not found (install holo >= v0.26.0 or set --holo / HOLO_BIN)"
        )
    return resolved


def load_toml_file(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except tomllib.TOMLDecodeError as exc:
        raise SmokeError(f"{path}: invalid TOML: {exc}") from exc


def load_smoke_config(repo_root: Path, template: str) -> SmokeConfig:
    """Load optional runner-only .github/smoke/<template>.smoke.toml settings."""
    path = repo_root / ".github" / "smoke" / f"{template}.smoke.toml"
    if not path.is_file():
        return SmokeConfig(env={}, timeout_seconds=DEFAULT_TIMEOUT_SECONDS, files={})

    parsed = load_toml_file(path)
    unknown = set(parsed) - {"env", "timeout_seconds", "files"}
    if unknown:
        raise SmokeError(f"{path}: unknown top-level key(s): {', '.join(sorted(unknown))}")

    env = parsed.get("env", {})
    if not isinstance(env, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in env.items()
    ):
        raise SmokeError(f"{path}: [env] must be a table of string values")

    files = parsed.get("files", {})
    if not isinstance(files, dict) or not all(isinstance(v, str) for v in files.values()):
        raise SmokeError(f"{path}: [files] must be a table of string values")

    timeout = parsed.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
        raise SmokeError(f"{path}: timeout_seconds must be a positive integer")

    return SmokeConfig(env=env, timeout_seconds=timeout, files=files)


def expand_placeholder(text: str, tmp_dir: Path) -> str:
    return text.replace(SMOKE_TMP_PLACEHOLDER, str(tmp_dir))


def placeholder_set_overrides(answers_path: Path, tmp_dir: Path) -> list[str]:
    """Return `--set key=value` overrides expanding ${SMOKE_TMP_DIR} in flat answers."""
    parsed = load_toml_file(answers_path)
    overrides: list[str] = []
    for key, val in parsed.items():
        if isinstance(val, str) and SMOKE_TMP_PLACEHOLDER in val:
            overrides.append(f"{key}={expand_placeholder(val, tmp_dir)}")
    return overrides


def render_with_holo(ctx: RenderContext, output_path: Path | None = None) -> str:
    """Render a local template folder using `holo docker templates render`."""
    template_dir = ctx.repo_root / ctx.template
    if not (template_dir / "template.toml").is_file() or not (template_dir / "compose.yml").is_file():
        raise SmokeError(f"template {ctx.template!r} not found under {ctx.repo_root}")

    service_name = ctx.service_name or f"smoke-{ctx.template}"
    cmd = [
        ctx.holo_bin,
        "docker",
        "templates",
        "render",
        str(template_dir),
        "--service",
        service_name,
    ]
    answers_path = ctx.repo_root / ".github" / "smoke" / f"{ctx.template}.toml"
    if answers_path.is_file():
        cmd.extend(["--answers", str(answers_path)])
        for override in placeholder_set_overrides(answers_path, ctx.tmp_dir):
            cmd.extend(["--set", override])
    if output_path is not None:
        cmd.extend(["--output", str(output_path)])

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise SmokeError(f"holo render failed for {ctx.template!r}:\n{detail}")
    if output_path is not None and proc.stderr.strip():
        log(proc.stderr.strip())
    return proc.stdout


def build_compose_env(config: SmokeConfig, tmp_dir: Path) -> dict[str, str]:
    """Build an isolated environment with deterministic HOLO_* defaults for smoke runs."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("HOLO_") and k != "PLEX_CLAIM"
    }
    env.update(
        {
            "HOLO_LAN_IP": "127.0.0.1",
            "HOLO_UID": str(os.getuid()),
            "HOLO_GID": str(os.getgid()),
            "HOLO_TIMEZONE": "UTC",
            "HOLO_DATA_DIR": str(tmp_dir / "data"),
            "SMOKE_TMP_DIR": str(tmp_dir),
        }
    )
    # holo detects this GID on a real host. Only templates that mount the socket need it.
    if DOCKER_SOCKET.exists():
        env["HOLO_DOCKER_GID"] = str(DOCKER_SOCKET.stat().st_gid)
    for key, val in config.env.items():
        env[key] = expand_placeholder(val, tmp_dir)
    return env


def compose_cmd(project: str, compose_file: Path, *args: str) -> list[str]:
    return [
        "docker",
        "compose",
        "--project-name",
        project,
        "-f",
        str(compose_file),
        *args,
    ]


def prepare_bind_dirs(
    project: str, compose_file: Path, env: dict[str, str], tmp_dir: Path
) -> list[str]:
    """Validate Compose config, create bind-mount dirs under tmp_dir, and return service images.

    Creating bind-mount directories before `docker compose up` matches holo's behavior
    so containers with CHANGE_CONFIG_DIR_OWNERSHIP=false see user-owned paths instead of
    root-owned directories auto-created by the Docker daemon.
    """
    proc = subprocess.run(
        compose_cmd(project, compose_file, "config", "--format", "json"),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise SmokeError(f"docker compose config failed:\n{proc.stderr.strip()}")

    parsed_config = json.loads(proc.stdout)
    tmp_root = tmp_dir.resolve()
    images: list[str] = []
    for service in (parsed_config.get("services") or {}).values():
        image = service.get("image")
        if isinstance(image, str) and image:
            images.append(image)
        for vol in service.get("volumes") or []:
            if not isinstance(vol, dict) or vol.get("type") != "bind":
                continue
            source = vol.get("source")
            if not source:
                continue
            source_path = Path(source).resolve()
            if source_path == tmp_root or tmp_root in source_path.parents:
                source_path.mkdir(parents=True, exist_ok=True)
    return images


def inspect_project_containers(
    project: str, compose_file: Path, env: dict[str, str]
) -> list[dict[str, Any]]:
    ps = subprocess.run(
        compose_cmd(project, compose_file, "ps", "-a", "-q"),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if ps.returncode != 0:
        raise SmokeError(f"docker compose ps failed: {ps.stderr.strip()}")
    ids = [line.strip() for line in ps.stdout.splitlines() if line.strip()]
    if not ids:
        raise SmokeError("no containers found for compose project after `docker compose up -d`")

    insp = subprocess.run(
        ["docker", "inspect", *ids],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if insp.returncode != 0:
        raise SmokeError(f"docker inspect failed: {insp.stderr.strip()}")
    return json.loads(insp.stdout)


def evaluate_container(container: dict[str, Any], elapsed: int) -> tuple[str, bool]:
    """Check one container's runtime state; return (status_summary, is_healthy)."""
    name = container.get("Name", "").lstrip("/")
    state = container.get("State") or {}
    status = state.get("Status", "unknown")
    health_obj = state.get("Health")
    health = health_obj.get("Status") if isinstance(health_obj, dict) else None
    restarts = int(container.get("RestartCount") or 0)
    exit_code = state.get("ExitCode")

    summary = f"{name}: status={status} health={health or 'none'} restarts={restarts}"
    if status in {"exited", "dead", "removing", "restarting"} or restarts > 0:
        raise SmokeError(
            f"container {name} failed (status={status}, exit_code={exit_code}, restarts={restarts})"
        )
    if health is None:
        raise SmokeError(f"container {name} has no Docker healthcheck configured")
    if health == "unhealthy":
        raise SmokeError(f"container {name} became unhealthy after {elapsed}s")
    return summary, (status == "running" and health == "healthy")


def wait_for_healthy(
    project: str, compose_file: Path, env: dict[str, str], timeout_seconds: int
) -> None:
    start = time.monotonic()
    deadline = start + timeout_seconds
    last_summary = ""

    while True:
        containers = inspect_project_containers(project, compose_file, env)
        elapsed = int(time.monotonic() - start)
        statuses = [evaluate_container(c, elapsed) for c in containers]
        summary = "; ".join(text for text, _ in statuses)
        if summary != last_summary:
            log(f"[{elapsed:>3}s] {summary}")
            last_summary = summary

        if all(healthy for _, healthy in statuses):
            log(f"PASS: all containers reached healthy in {elapsed}s")
            return
        if time.monotonic() >= deadline:
            raise SmokeError(
                f"timed out after {timeout_seconds}s waiting for healthy ({summary})"
            )
        time.sleep(POLL_INTERVAL_SECONDS)


def dump_diagnostics(project: str, compose_file: Path, env: dict[str, str]) -> None:
    log("\n=== Smoke failure diagnostics: docker compose ps -a ===")
    subprocess.run(compose_cmd(project, compose_file, "ps", "-a"), env=env, check=False)

    try:
        containers = inspect_project_containers(project, compose_file, env)
        log("\n=== Smoke failure diagnostics: container health ===")
        for container in containers:
            name = container.get("Name", "").lstrip("/")
            health = (container.get("State") or {}).get("Health")
            log(f"{name}: {json.dumps(health, indent=2)}")
    except SmokeError as exc:
        log(f"(could not inspect container health: {exc})")

    log("\n=== Smoke failure diagnostics: docker compose logs ===")
    subprocess.run(
        compose_cmd(project, compose_file, "logs", "--no-color", "--tail=200"),
        env=env,
        check=False,
    )


def cleanup_tmp_dir(tmp_dir: Path, cleanup_images: list[str]) -> str | None:
    """Remove tmp_dir, falling back to an already-pulled image if a container wrote root-owned dirs.

    Returns an error message if removal still fails, or None on success.
    """
    try:
        shutil.rmtree(tmp_dir)
        return None
    except PermissionError:
        pass

    for image in cleanup_images:
        wipe = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--user",
                "0:0",
                "--entrypoint",
                "sh",
                "-v",
                f"{tmp_dir}:/cleanup",
                image,
                "-c",
                "rm -rf /cleanup/* /cleanup/.[!.]* /cleanup/..?*",
            ],
            capture_output=True,
            check=False,
        )
        if wipe.returncode == 0:
            break

    try:
        shutil.rmtree(tmp_dir)
        return None
    except OSError as exc:
        return f"could not remove {tmp_dir}: {exc}"


def run_step(cmd: list[str], env: dict[str, str], label: str) -> None:
    log(f"==> {label}: {' '.join(cmd)}")
    proc = subprocess.run(cmd, env=env, check=False)
    if proc.returncode != 0:
        raise SmokeError(f"{label} failed with exit code {proc.returncode}")


def make_smoke_service_name(template: str, run_id: str) -> str:
    """Return a unique, lowercase DNS-label service name (<= 63 chars) for one smoke run."""
    max_template_len = 63 - len("smoke-") - len("-") - len(run_id)
    stem = template[:max_template_len].rstrip("-") or "app"
    return f"smoke-{stem}-{run_id}"


def run_smoke(holo_bin: str, repo_root: Path, template: str) -> None:
    run_id = secrets.token_hex(3)
    service_name = make_smoke_service_name(template, run_id)
    tmp_dir = Path(tempfile.mkdtemp(prefix=f"holo-smoke-{template}-"))
    os.chmod(tmp_dir, 0o755)
    project = f"holo-{service_name}"
    compose_file = tmp_dir / "compose.yml"
    started = False
    failed = False
    env: dict[str, str] | None = None
    images: list[str] = []

    def handle_sigterm(_signum: int, _frame: Any) -> None:
        raise SystemExit(143)

    prev_sigterm = signal.signal(signal.SIGTERM, handle_sigterm)
    try:
        config = load_smoke_config(repo_root, template)
        log(f"==> Rendering template {template!r} as {service_name!r} with {holo_bin}")
        ctx = RenderContext(
            holo_bin=holo_bin,
            repo_root=repo_root,
            template=template,
            tmp_dir=tmp_dir,
            service_name=service_name,
        )
        render_with_holo(ctx, output_path=compose_file)

        env = build_compose_env(config, tmp_dir)
        images = prepare_bind_dirs(project, compose_file, env, tmp_dir)
        for name, content in config.files.items():
            file_path = tmp_dir / "data" / service_name / name
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_text(content)

        run_step(compose_cmd(project, compose_file, "pull"), env, "docker compose pull")
        started = True
        run_step(compose_cmd(project, compose_file, "up", "-d"), env, "docker compose up -d")
        wait_for_healthy(project, compose_file, env, config.timeout_seconds)
    except BaseException:
        failed = True
        if started and env is not None:
            dump_diagnostics(project, compose_file, env)
        raise
    finally:
        cleanup_errors: list[str] = []
        if started and env is not None:
            log("==> Tearing down containers and volumes")
            teardown = subprocess.run(
                compose_cmd(project, compose_file, "down", "-v", "--remove-orphans"),
                env=env,
                check=False,
            )
            if teardown.returncode != 0:
                cleanup_errors.append(f"docker compose down exited with {teardown.returncode}")
        tmp_err = cleanup_tmp_dir(tmp_dir, images)
        if tmp_err is not None:
            cleanup_errors.append(tmp_err)
        signal.signal(signal.SIGTERM, prev_sigterm)
        if cleanup_errors:
            if failed:
                for err in cleanup_errors:
                    log(f"warning: {err}")
            else:
                raise SmokeError(f"cleanup failed: {'; '.join(cleanup_errors)}")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Smoke-test holo templates.")
    parser.add_argument(
        "--holo",
        help="Path to the holo binary (defaults to $HOLO_BIN or `holo` on PATH).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_targets = sub.add_parser("targets", help="Print JSON array of template names to test.")
    p_targets.add_argument("--base", help="Base commit SHA for PR diff.")
    p_targets.add_argument("--head", help="Head commit SHA for PR diff.")
    p_targets.add_argument("--template", help="Single template name to select.")

    p_render = sub.add_parser("render", help="Render a template Compose file to stdout.")
    p_render.add_argument("template", help="Template directory name.")
    p_render.add_argument(
        "--tmp-dir",
        default="/tmp/holo-smoke-preview",
        help="Path used to expand ${SMOKE_TMP_DIR} during render preview.",
    )

    p_run = sub.add_parser("run", help="Render, boot, wait for healthy, and tear down a template.")
    p_run.add_argument("template", help="Template directory name.")

    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    repo_root = repo_root_from_script()
    try:
        if args.command == "targets":
            targets = select_targets(repo_root, args.base, args.head, args.template)
            print(json.dumps(targets))
        elif args.command == "render":
            holo_bin = find_holo(args.holo)
            ctx = RenderContext(
                holo_bin=holo_bin,
                repo_root=repo_root,
                template=args.template,
                tmp_dir=Path(args.tmp_dir),
            )
            sys.stdout.write(render_with_holo(ctx))
        elif args.command == "run":
            holo_bin = find_holo(args.holo)
            run_smoke(holo_bin, repo_root, args.template)
        else:
            raise SmokeError(f"unknown command {args.command!r}")
    except SmokeError as exc:
        log(f"ERROR: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
