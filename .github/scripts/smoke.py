#!/usr/bin/env python3
"""Render and run container smoke tests for holo community templates.

Subcommands:
  targets [--base SHA --head SHA | --template NAME]  Print JSON array of template names.
  render <template>                                  Print the rendered Compose file to stdout.
  run <template>                                     Boot the template and wait for healthy.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib  # type: ignore[no-redef]


DEFAULT_TIMEOUT_SECONDS = 300
POLL_INTERVAL_SECONDS = 3
SMOKE_TMP_PLACEHOLDER = "${SMOKE_TMP_DIR}"

PLACEHOLDER_RE = re.compile(r"\[\[\s*([A-Za-z_][A-Za-z0-9_]*)\s*\]\]")
TAG_LINE_RE = re.compile(r"^\s*\[%\s*(.*?)\s*%\]\s*$")
TOKEN_RE = re.compile(
    r"""
    \s*(?:
        (?P<lparen>\()
      | (?P<rparen>\))
      | (?P<op>==|!=)
      | (?P<string>'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")
      | (?P<ident>[A-Za-z_][A-Za-z0-9_]*)
    )
    """,
    re.VERBOSE,
)

ExprNode = Callable[[dict[str, Any]], Any]


class SmokeError(Exception):
    """Expected error in template rendering, configuration, or container health."""


@dataclass(frozen=True)
class Fixture:
    answers: dict[str, Any]
    env: dict[str, str]
    timeout_seconds: int


@dataclass
class IfFrame:
    parent_active: bool
    branch_matched: bool
    current_active: bool
    saw_else: bool = False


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
        ["git", "-C", str(repo_root), "diff", "--name-only", f"{base}...{head}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise SmokeError(f"git diff failed: {proc.stderr.strip()}")
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def load_fixture(repo_root: Path, template: str) -> Fixture:
    """Load optional .github/smoke/<template>.toml overrides."""
    path = repo_root / ".github" / "smoke" / f"{template}.toml"
    if not path.is_file():
        return Fixture(answers={}, env={}, timeout_seconds=DEFAULT_TIMEOUT_SECONDS)

    with path.open("rb") as fh:
        parsed_fixture = tomllib.load(fh)

    unknown = set(parsed_fixture) - {"answers", "env", "timeout_seconds"}
    if unknown:
        raise SmokeError(f"{path}: unknown top-level key(s): {', '.join(sorted(unknown))}")

    answers = parsed_fixture.get("answers", {})
    if not isinstance(answers, dict):
        raise SmokeError(f"{path}: [answers] must be a table")

    env = parsed_fixture.get("env", {})
    if not isinstance(env, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in env.items()
    ):
        raise SmokeError(f"{path}: [env] must be a table of string values")

    timeout = parsed_fixture.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
        raise SmokeError(f"{path}: timeout_seconds must be a positive integer")

    return Fixture(answers=answers, env=env, timeout_seconds=timeout)


def expand_placeholder(text: str, tmp_dir: Path) -> str:
    return text.replace(SMOKE_TMP_PLACEHOLDER, str(tmp_dir))


def resolve_answers(
    template: str,
    manifest: dict[str, Any],
    fixture_answers: dict[str, Any],
    tmp_dir: Path,
) -> dict[str, Any]:
    """Merge template.toml defaults with smoke fixture answers, respecting `when`."""
    remaining = dict(fixture_answers)
    resolved: dict[str, Any] = {}

    for question in manifest.get("questions", []):
        answer = _resolve_question(template, question, resolved, remaining, tmp_dir)
        if answer is not None:
            resolved[question["name"]] = answer

    if remaining:
        raise SmokeError(
            f"template {template}: unknown answer(s) in .github/smoke/{template}.toml: "
            f"{', '.join(sorted(remaining))}"
        )
    return resolved


def _resolve_question(
    template: str,
    question: dict[str, Any],
    resolved: dict[str, Any],
    remaining: dict[str, Any],
    tmp_dir: Path,
) -> Any | None:
    name = question["name"]
    kind = question["type"]
    when = question.get("when") or {}
    if not all(resolved.get(k) == v for k, v in when.items()):
        if name in remaining:
            raise SmokeError(f"template {template}: fixture answers inactive question {name!r}")
        return None

    if kind == "variable":
        if name in remaining:
            raise SmokeError(
                f"template {template}: {name!r} is a variable question; "
                f"set it under [env] in .github/smoke/{template}.toml"
            )
        return None

    if name in remaining:
        answer = remaining.pop(name)
        if isinstance(answer, str):
            answer = expand_placeholder(answer, tmp_dir)
    elif "default" in question:
        answer = question["default"]
    else:
        raise SmokeError(
            f"template {template}: missing smoke answer for question {name!r}; "
            f"add it to .github/smoke/{template}.toml"
        )

    validate_answer(template, question, answer)
    return answer


def validate_answer(template: str, question: dict[str, Any], answer: Any) -> None:
    name = question["name"]
    kind = question["type"]
    if kind == "yes-no":
        if not isinstance(answer, bool):
            raise SmokeError(f"template {template}: question {name!r} expects a boolean")
    elif kind == "choice":
        choices = [c["value"] for c in question.get("choices", [])]
        if not isinstance(answer, str) or answer not in choices:
            raise SmokeError(
                f"template {template}: question {name!r} got {answer!r}, expected one of {choices}"
            )
    elif kind == "text":
        if not isinstance(answer, str):
            raise SmokeError(f"template {template}: question {name!r} expects a string")
    else:
        raise SmokeError(f"template {template}: unsupported question type {kind!r}")


class ConditionParser:
    """Recursive-descent parser producing short-circuiting evaluators for holo [% if %]."""

    def __init__(self, expr: str, line_no: int) -> None:
        self.line_no = line_no
        self.tokens = self._tokenize(expr, line_no)
        self.pos = 0

    @staticmethod
    def _tokenize(expr: str, line_no: int) -> list[tuple[str, str]]:
        tokens: list[tuple[str, str]] = []
        idx = 0
        while idx < len(expr):
            if expr[idx].isspace():
                idx += 1
                continue
            match = TOKEN_RE.match(expr, idx)
            if not match or match.lastgroup is None:
                raise SmokeError(
                    f"line {line_no}: unexpected token in condition near {expr[idx:]!r}"
                )
            tokens.append((match.lastgroup, match.group(match.lastgroup)))
            idx = match.end()
        return tokens

    def _peek(self) -> tuple[str, str] | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def _consume(self) -> tuple[str, str]:
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def parse(self) -> ExprNode:
        node = self._parse_or()
        if self._peek() is not None:
            raise SmokeError(
                f"line {self.line_no}: unexpected token {self._peek()!r} in condition"
            )
        return node

    def _parse_or(self) -> ExprNode:
        node = self._parse_and()
        while self._peek() == ("ident", "or"):
            self._consume()
            right = self._parse_and()
            left = node
            node = lambda ctx, l=left, r=right: bool(l(ctx)) or bool(r(ctx))
        return node

    def _parse_and(self) -> ExprNode:
        node = self._parse_not()
        while self._peek() == ("ident", "and"):
            self._consume()
            right = self._parse_not()
            left = node
            node = lambda ctx, l=left, r=right: bool(l(ctx)) and bool(r(ctx))
        return node

    def _parse_not(self) -> ExprNode:
        if self._peek() == ("ident", "not"):
            self._consume()
            operand = self._parse_not()
            return lambda ctx, op=operand: not bool(op(ctx))
        return self._parse_cmp()

    def _parse_cmp(self) -> ExprNode:
        left = self._parse_primary()
        tok = self._peek()
        if tok is not None and tok[0] == "op":
            _, op = self._consume()
            right = self._parse_primary()
            if op == "==":
                return lambda ctx, l=left, r=right: l(ctx) == r(ctx)
            return lambda ctx, l=left, r=right: l(ctx) != r(ctx)
        return left

    def _parse_primary(self) -> ExprNode:
        tok = self._peek()
        if tok is None:
            raise SmokeError(f"line {self.line_no}: unexpected end of condition")
        kind, text = self._consume()
        if kind == "lparen":
            inner = self._parse_or()
            if self._peek() != ("rparen", ")"):
                raise SmokeError(f"line {self.line_no}: missing closing ')' in condition")
            self._consume()
            return inner
        if kind == "string":
            literal = _unescape_string(text)
            return lambda _ctx, s=literal: s
        if kind == "ident":
            return self._ident_node(text)
        raise SmokeError(f"line {self.line_no}: unexpected token {text!r} in condition")

    def _ident_node(self, ident: str) -> ExprNode:
        if ident == "true":
            return lambda _ctx: True
        if ident == "false":
            return lambda _ctx: False
        line_no = self.line_no

        def lookup(ctx: dict[str, Any]) -> Any:
            if ident not in ctx:
                raise SmokeError(
                    f"line {line_no}: undefined template name {ident!r} in condition"
                )
            return ctx[ident]

        return lookup


def _unescape_string(literal: str) -> str:
    body = literal[1:-1]
    chars: list[str] = []
    idx = 0
    while idx < len(body):
        if body[idx] == "\\" and idx + 1 < len(body):
            chars.append(body[idx + 1])
            idx += 2
        else:
            chars.append(body[idx])
            idx += 1
    return "".join(chars)


def _format_placeholder(answer: Any) -> str:
    if isinstance(answer, bool):
        return "true" if answer else "false"
    return str(answer)


def _apply_block_tag(
    tag: str, line_no: int, ctx: dict[str, Any], if_stack: list[IfFrame]
) -> bool:
    """Update if_stack for a block tag. Returns True if entering a [% raw %] block."""
    keyword, _, rest = tag.partition(" ")
    rest = rest.strip()
    parent_active = all(frame.current_active for frame in if_stack)

    if keyword == "raw" and not rest:
        return True
    if keyword == "if":
        if not rest:
            raise SmokeError(f"line {line_no}: empty [% if %] condition")
        expr = ConditionParser(rest, line_no).parse()
        matched = bool(expr(ctx)) if parent_active else False
        if_stack.append(IfFrame(parent_active, matched, parent_active and matched))
        return False
    if keyword == "elif":
        if not if_stack or if_stack[-1].saw_else:
            raise SmokeError(f"line {line_no}: unexpected [% elif %]")
        if not rest:
            raise SmokeError(f"line {line_no}: empty [% elif %] condition")
        expr = ConditionParser(rest, line_no).parse()
        frame = if_stack[-1]
        if frame.parent_active and not frame.branch_matched:
            matched = bool(expr(ctx))
            frame.branch_matched = matched
            frame.current_active = matched
        else:
            frame.current_active = False
        return False
    if keyword == "else" and not rest:
        if not if_stack or if_stack[-1].saw_else:
            raise SmokeError(f"line {line_no}: unexpected [% else %]")
        frame = if_stack[-1]
        frame.saw_else = True
        frame.current_active = frame.parent_active and not frame.branch_matched
        frame.branch_matched = True
        return False
    if keyword == "endif" and not rest:
        if not if_stack:
            raise SmokeError(f"line {line_no}: unexpected [% endif %]")
        if_stack.pop()
        return False
    raise SmokeError(f"line {line_no}: unsupported template tag [% {tag} %]")


def render_compose(source: str, service_name: str, answers: dict[str, Any]) -> str:
    """Render a holo compose.yml template using holo's [[ ]] and [% %] syntax."""
    ctx: dict[str, Any] = {"name": service_name, **answers}
    rendered_lines: list[str] = []
    if_stack: list[IfFrame] = []
    in_raw = False

    for line_no, line in enumerate(source.splitlines(keepends=True), start=1):
        match = TAG_LINE_RE.match(line)
        if in_raw:
            if match and match.group(1) == "endraw":
                in_raw = False
            elif all(frame.current_active for frame in if_stack):
                rendered_lines.append(line)
            continue

        if match:
            in_raw = _apply_block_tag(match.group(1), line_no, ctx, if_stack)
            continue

        if not all(frame.current_active for frame in if_stack):
            continue

        def replace_placeholder(m: re.Match[str]) -> str:
            var = m.group(1)
            if var not in ctx:
                raise SmokeError(f"line {line_no}: undefined template name {var!r}")
            return _format_placeholder(ctx[var])

        rendered_lines.append(PLACEHOLDER_RE.sub(replace_placeholder, line))

    if in_raw:
        raise SmokeError("unclosed [% raw %] block")
    if if_stack:
        raise SmokeError("unclosed [% if %] block")
    return "".join(rendered_lines)


def render_template(
    repo_root: Path, template: str, tmp_dir: Path
) -> tuple[str, Fixture, dict[str, Any]]:
    template_dir = repo_root / template
    manifest_path = template_dir / "template.toml"
    compose_path = template_dir / "compose.yml"
    if not manifest_path.is_file() or not compose_path.is_file():
        raise SmokeError(f"template {template!r} not found under {repo_root}")

    with manifest_path.open("rb") as fh:
        manifest = tomllib.load(fh)
    fixture = load_fixture(repo_root, template)
    answers = resolve_answers(template, manifest, fixture.answers, tmp_dir)
    service_name = f"smoke-{template}"
    rendered = render_compose(compose_path.read_text(encoding="utf-8"), service_name, answers)
    return rendered, fixture, answers


def build_compose_env(fixture: Fixture, tmp_dir: Path) -> dict[str, str]:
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
        }
    )
    for k, v in fixture.env.items():
        env[k] = expand_placeholder(v, tmp_dir)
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

    config = json.loads(proc.stdout)
    tmp_root = tmp_dir.resolve()
    images: list[str] = []
    for service in (config.get("services") or {}).values():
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


def cleanup_tmp_dir(tmp_dir: Path, cleanup_images: list[str]) -> None:
    """Remove tmp_dir, falling back to an already-pulled image if a container wrote root-owned dirs."""
    try:
        shutil.rmtree(tmp_dir)
        return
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
    except OSError as exc:
        log(f"warning: could not remove {tmp_dir}: {exc}")


def run_step(cmd: list[str], env: dict[str, str], label: str) -> None:
    log(f"==> {label}: {' '.join(cmd)}")
    proc = subprocess.run(cmd, env=env, check=False)
    if proc.returncode != 0:
        raise SmokeError(f"{label} failed with exit code {proc.returncode}")


def run_smoke(repo_root: Path, template: str) -> None:
    tmp_dir = Path(tempfile.mkdtemp(prefix=f"holo-smoke-{template}-"))
    os.chmod(tmp_dir, 0o755)
    project = f"holo-smoke-{template}"
    compose_file = tmp_dir / "compose.yml"
    started = False
    env: dict[str, str] | None = None
    images: list[str] = []

    def handle_sigterm(_signum: int, _frame: Any) -> None:
        raise SystemExit(143)

    prev_sigterm = signal.signal(signal.SIGTERM, handle_sigterm)
    try:
        rendered, fixture, answers = render_template(repo_root, template, tmp_dir)
        compose_file.write_text(rendered, encoding="utf-8")
        log(f"==> Smoke testing template {template!r} (answers: {json.dumps(answers, sort_keys=True)})")

        env = build_compose_env(fixture, tmp_dir)
        images = prepare_bind_dirs(project, compose_file, env, tmp_dir)

        run_step(compose_cmd(project, compose_file, "pull"), env, "docker compose pull")
        started = True
        run_step(compose_cmd(project, compose_file, "up", "-d"), env, "docker compose up -d")
        wait_for_healthy(project, compose_file, env, fixture.timeout_seconds)
    except BaseException:
        if started and env is not None:
            dump_diagnostics(project, compose_file, env)
        raise
    finally:
        signal.signal(signal.SIGTERM, prev_sigterm)
        if started and env is not None:
            log("==> Tearing down containers and volumes")
            teardown = subprocess.run(
                compose_cmd(project, compose_file, "down", "-v", "--remove-orphans"),
                env=env,
                check=False,
            )
            if teardown.returncode != 0:
                log(f"warning: docker compose down exited with {teardown.returncode}")
        cleanup_tmp_dir(tmp_dir, images)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Smoke-test holo templates.")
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
            rendered, _, _ = render_template(repo_root, args.template, Path(args.tmp_dir))
            sys.stdout.write(rendered)
        elif args.command == "run":
            run_smoke(repo_root, args.template)
        else:
            raise SmokeError(f"unknown command {args.command!r}")
    except SmokeError as exc:
        log(f"ERROR: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
