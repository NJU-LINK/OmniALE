"""Shared CLI harness registry and non-interactive command builders for OmniALE."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

HARNESS_MANIFEST_PATH = Path(__file__).with_name("agent-harnesses.json")
PI_DIR = Path(__file__).with_name("pi")
PI_RECIPES_PATH = PI_DIR / "recipes.json"

DEFAULT_TASK_PROMPT = (
    "Read /workspace/ENVIRONMENT.md and /workspace/instruction.md carefully, then solve "
    "the task and write all required deliverables under /workspace/output/. "
    "Verify every generated output file before finishing. "
    "Optional reference for preinstalled local models: /workspace/MODEL_CATALOG.md."
)

DEFAULT_SMOKE_PROMPT = (
    "Read /workspace/ENVIRONMENT.md and /workspace/instruction.md. List the top-level "
    "names in /workspace/materials, then write /workspace/output/launch-smoke.txt "
    "containing the output of ffmpeg -version (first line). End the turn there."
)

_HARNESS_SPECS: dict[str, dict] = {
    "codex": {
        "canonical": "codex",
        "binary": "codex",
        "home_subdir": ".codex",
        "env_file_names": (".env.codex",),
        "default_env": {"CODEX_HOME": "/home/omniale/.codex"},
        "dir_candidates": ("codex-cli", "codex"),
    },
    "claude_code": {
        "canonical": "claude_code",
        "binary": "claude",
        "home_subdir": ".claude",
        "env_file_names": (".env.claude", ".env.claude_code"),
        "default_env": {},
        "dir_candidates": ("claude-cli", "claude_code", "claude"),
    },
    "antigravity_cli": {
        "canonical": "antigravity_cli",
        "binary": "agy",
        "home_subdir": ".gemini",
        "env_file_names": (".env.agy", ".env.antigravity_cli"),
        "default_env": {},
        "dir_candidates": ("agy-cli", "antigravity_cli", "agy"),
    },
    "qwen_code": {
        "canonical": "qwen_code",
        "binary": "qwen",
        "home_subdir": ".qwen",
        "env_file_names": (".env.qwen", ".env.qwen_code"),
        "default_env": {},
        "dir_candidates": ("qwen-cli", "qwen_code", "qwen"),
    },
    "opencode": {
        "canonical": "opencode",
        "binary": "opencode",
        "home_subdir": ".config/opencode",
        "env_file_names": (".env.opencode",),
        "default_env": {"OPENCODE_PERMISSION": '{"*":"allow"}'},
        "dir_candidates": ("opencode-cli", "opencode"),
    },
    "pi": {
        "canonical": "pi",
        "binary": "pi",
        "home_subdir": ".pi/agent",
        "env_file_names": (".env.pi", ".env.codex"),
        "default_env": {},
        "dir_candidates": ("pi-cli", "pi"),
    },
}

_ALIASES: dict[str, str] = {
    "codex": "codex",
    "claude": "claude_code",
    "claude_code": "claude_code",
    "agy": "antigravity_cli",
    "antigravity_cli": "antigravity_cli",
    "qwen": "qwen_code",
    "qwen_code": "qwen_code",
    "opencode": "opencode",
    "pi": "pi",
    "pi_agent": "pi",
}

HARNESS_CHOICES: tuple[str, ...] = tuple(_ALIASES.keys())


def load_harness_manifest() -> dict:
    if not HARNESS_MANIFEST_PATH.is_file():
        return {}
    return json.loads(HARNESS_MANIFEST_PATH.read_text(encoding="utf-8")).get("harnesses", {})


def load_pi_recipes() -> dict:
    if not PI_RECIPES_PATH.is_file():
        return {}
    return json.loads(PI_RECIPES_PATH.read_text(encoding="utf-8"))


def resolve_pi_recipe(recipe_name: str) -> dict:
    """Resolve a Pi harness recipe from environment/pi/recipes.json."""
    recipes = load_pi_recipes()
    if recipe_name not in recipes:
        supported = ", ".join(sorted(recipes)) or "(none)"
        raise ValueError(f"Unsupported Pi recipe {recipe_name!r}; expected one of: {supported}")
    meta = dict(recipes[recipe_name])
    entry_rel = meta.get("entry")
    extension_dir = None
    extension_file = None
    extension_sha256 = None
    environment_doc = None
    examples_dir = None
    tools_dir = None
    if entry_rel:
        entry_path = (PI_DIR / entry_rel).resolve(strict=True)
        if not entry_path.is_file() or not entry_path.is_relative_to(PI_DIR.resolve()):
            raise ValueError(f"Invalid Pi recipe entry: {entry_rel}")
        extension_dir = entry_path.parent
        extension_file = entry_path.name
        digest = hashlib.sha256()
        for source in sorted(extension_dir.glob("*.ts")):
            digest.update(source.name.encode("utf-8") + b"\0" + hashlib.sha256(source.read_bytes()).digest())
        extension_sha256 = digest.hexdigest()
        env_candidate = extension_dir / "ENVIRONMENT.md"
        if env_candidate.is_file():
            environment_doc = env_candidate
        ex_candidate = extension_dir / "model_examples"
        if ex_candidate.is_dir():
            examples_dir = ex_candidate
        tools_candidate = extension_dir / "tools"
        if tools_candidate.is_dir():
            tools_dir = tools_candidate
    return {
        "name": recipe_name,
        "pi_version": meta.get("pi_version"),
        "requires_api": meta.get("requires_api"),
        "extension_dir": extension_dir,
        "extension_file": extension_file,
        "extension_sha256": extension_sha256,
        "environment_doc": environment_doc,
        "examples_dir": examples_dir,
        "tools_dir": tools_dir,
    }


def resolve_harness(name: str) -> dict:
    """Normalize a harness name or alias and attach its pinned manifest metadata."""
    key = name.strip().lower()
    if key not in _ALIASES:
        supported = ", ".join(HARNESS_CHOICES)
        raise ValueError(f"Unsupported harness {name!r}; expected one of: {supported}")
    canonical = _ALIASES[key]
    spec = dict(_HARNESS_SPECS[canonical])
    manifest = load_harness_manifest().get(canonical, {})
    spec["manifest"] = manifest
    spec["expected_output"] = manifest.get("expected_output")
    return spec


def build_harness_command(
    name: str,
    cli_bin: str | None = None,
    prompt: str | None = None,
    model: str | None = None,
    effort: str | None = None,
    extra_args: list[str] | tuple[str, ...] | None = None,
    provider: str | None = None,
    pi_extension: str | None = None,
) -> list[str]:
    """Build the non-interactive highest-permission CLI argv for a given harness."""
    spec = resolve_harness(name)
    canonical = spec["canonical"]
    cli = cli_bin or spec["binary"]
    task_prompt = prompt if prompt is not None else DEFAULT_TASK_PROMPT
    extras = list(extra_args or [])

    if canonical == "codex":
        argv = [cli, "exec", "--yolo", "--skip-git-repo-check", "--json"]
        if model:
            argv.extend(["-m", model])
        if effort:
            argv.extend(["-c", f'model_reasoning_effort="{effort}"'])
        argv.extend(extras)
        argv.append(task_prompt)
        return argv

    if canonical == "claude_code":
        argv = [cli, "--dangerously-skip-permissions", "--output-format", "stream-json", "--verbose"]
        if model:
            argv.extend(["--model", model])
        if effort:
            argv.extend(["--effort", effort])
        argv.extend(extras)
        argv.extend(["-p", task_prompt])
        return argv

    if canonical == "antigravity_cli":
        argv = [cli, "--dangerously-skip-permissions", "--output-format", "stream-json"]
        if model:
            argv.extend(["--model", model])
        argv.extend(extras)
        argv.extend(["-p", task_prompt])
        return argv

    if canonical == "qwen_code":
        argv = [cli, "--approval-mode=yolo", "--sandbox=false"]
        if model:
            argv.extend(["-m", model])
        argv.extend(extras)
        argv.extend(["-p", task_prompt])
        return argv

    if canonical == "opencode":
        argv = [cli, "run", "--auto"]
        if model:
            argv.extend(["-m", model])
        argv.extend(extras)
        argv.append(task_prompt)
        return argv

    if canonical == "pi":
        argv = [cli, "--print", "--mode", "json"]
        if provider:
            argv.extend(["--provider", provider])
        if model:
            argv.extend(["--model", model])
        if effort:
            argv.extend(["--thinking", effort])
        if pi_extension:
            argv.extend(["--extension", pi_extension])
        argv.extend(extras)
        argv.append(task_prompt)
        return argv

    raise AssertionError(f"Unhandled canonical harness: {canonical}")
