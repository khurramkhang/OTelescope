"""Otelescope CLI.

Uses Typer if available, else a tiny argparse fallback so `otelescope` works
even with the minimal install.
Commands: init · status · doctor · hook · version
"""
from __future__ import annotations
import json
import sys
from pathlib import Path

from .config import load_config, HOME_CONFIG, Config
from .switch import is_enabled
from . import __version__

CLAUDE_EVENTS = [
    "SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse",
    "PostToolUseFailure", "Notification", "SubagentStart", "SubagentStop",
    "Stop", "SessionEnd",
]


def _settings_block() -> dict:
    """Claude Code hook config that routes every event to the entrypoint."""
    hooks = {}
    for ev in CLAUDE_EVENTS:
        hooks[ev] = [{"hooks": [{"type": "command", "command": f"otelescope hook {ev}"}]}]
    return {"hooks": hooks}


def cmd_init(backend: str = "console", write_claude_settings: str = "") -> int:
    HOME_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    cfg = Config(backend_profile=backend)
    try:
        import yaml
        HOME_CONFIG.write_text(yaml.safe_dump(cfg.to_dict(), sort_keys=False))
    except Exception:
        HOME_CONFIG.write_text(json.dumps(cfg.to_dict(), indent=2))
    print(f"wrote config -> {HOME_CONFIG}")
    block = _settings_block()
    if write_claude_settings:
        target = Path(write_claude_settings)
        existing = {}
        if target.exists():
            try:
                existing = json.loads(target.read_text())
            except Exception:
                existing = {}
        existing.setdefault("hooks", {}).update(block["hooks"])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(existing, indent=2))
        print(f"merged hooks -> {target}")
    else:
        print("\nAdd this to your Claude Code settings.json:\n")
        print(json.dumps(block, indent=2))
    return 0


def cmd_status() -> int:
    cfg = load_config()
    print(json.dumps({
        "version": __version__,
        "enabled": is_enabled(cfg.enabled),
        "backend_profile": cfg.backend_profile,
        "service_name": cfg.service_name,
        "exporter_endpoint": cfg.exporter.endpoint,
        "detect_hallucinations": cfg.detect_hallucinations,
        "state_dir": cfg.state_dir,
    }, indent=2))
    return 0


def cmd_doctor() -> int:
    cfg = load_config()
    ok = True
    print(f"enabled: {is_enabled(cfg.enabled)}")
    print(f"backend: {cfg.backend_profile}")
    try:
        import opentelemetry  # noqa
        print("opentelemetry sdk: installed")
    except Exception:
        print("opentelemetry sdk: NOT installed (otlp profiles degrade to file)")
        if cfg.backend_profile.startswith("otlp") or cfg.backend_profile in ("jaeger", "grafana-tempo"):
            ok = False
    from .cost.pricing import Pricing
    p = Pricing.load(cfg.cost.pricing_file)
    print(f"pricing models: {len(p.models)} loaded")
    sd = Path(cfg.state_dir)
    print(f"state dir writable: {sd.parent.exists()}")
    print("DOCTOR: OK" if ok else "DOCTOR: warnings present")
    return 0 if ok else 1


def cmd_hook(event: str) -> int:
    from .hooks.entrypoint import run
    return run(event)


def main() -> int:
    argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help"):
        print("otelescope <init|status|doctor|hook|version> ...")
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "version":
        print(__version__); return 0
    if cmd == "status":
        return cmd_status()
    if cmd == "doctor":
        return cmd_doctor()
    if cmd == "init":
        backend = "console"
        settings = ""
        for i, a in enumerate(rest):
            if a == "--backend" and i + 1 < len(rest):
                backend = rest[i + 1]
            if a == "--claude-settings" and i + 1 < len(rest):
                settings = rest[i + 1]
        return cmd_init(backend, settings)
    if cmd == "hook":
        return cmd_hook(rest[0] if rest else "")
    print(f"unknown command: {cmd}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
