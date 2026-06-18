"""Configuration management.

Layered resolution (later overrides earlier):
  packaged defaults -> ~/.otelescope/config.yaml -> ./.otelescope.yaml -> env vars
Pure stdlib + pyyaml, no pydantic dependency so the core stays light.
"""
from __future__ import annotations
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None

HOME_CONFIG = Path.home() / ".otelescope" / "config.yaml"
PROJECT_CONFIG = Path(".otelescope.yaml")
STATE_DIR = Path(os.environ.get("OTELESCOPE_HOME", str(Path.home() / ".otelescope")))


@dataclass
class ExporterConfig:
    endpoint: str = "http://localhost:4317"
    protocol: str = "grpc"               # grpc | http/protobuf
    headers: Dict[str, str] = field(default_factory=dict)
    timeout_seconds: int = 10


@dataclass
class SamplingConfig:
    strategy: str = "parent_based_traceid_ratio"
    ratio: float = 1.0


@dataclass
class CostConfig:
    pricing_file: str = ""               # empty -> packaged data/pricing.yaml
    unknown_model_fallback: str = "estimate"   # estimate | zero | error


@dataclass
class RedactionConfig:
    enabled: bool = True
    rules: list = field(default_factory=lambda: ["api_keys", "emails", "absolute_paths"])


@dataclass
class ThresholdConfig:
    tool_timeout_seconds: Dict[str, float] = field(default_factory=lambda: {"default": 60.0, "Bash": 120.0})
    cost_spike_factor: float = 3.0
    retry_window_seconds: float = 120.0


@dataclass
class Config:
    enabled: bool = True
    service_name: str = "otelescope"
    backend_profile: str = "console"     # console | file | otlp-generic | jaeger | grafana-tempo
    detect_hallucinations: bool = False  # opt-in only
    state_dir: str = str(STATE_DIR)
    exporter: ExporterConfig = field(default_factory=ExporterConfig)
    sampling: SamplingConfig = field(default_factory=SamplingConfig)
    cost: CostConfig = field(default_factory=CostConfig)
    redaction: RedactionConfig = field(default_factory=RedactionConfig)
    thresholds: ThresholdConfig = field(default_factory=ThresholdConfig)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _load_yaml(path: Path) -> dict:
    if yaml is None or not path.exists():
        return {}
    try:
        return yaml.safe_load(path.read_text()) or {}
    except Exception:
        return {}


def _from_dict(d: dict) -> Config:
    c = Config()
    for k, v in d.items():
        if k == "exporter":
            c.exporter = ExporterConfig(**{**asdict(c.exporter), **v})
        elif k == "sampling":
            c.sampling = SamplingConfig(**{**asdict(c.sampling), **v})
        elif k == "cost":
            c.cost = CostConfig(**{**asdict(c.cost), **v})
        elif k == "redaction":
            c.redaction = RedactionConfig(**{**asdict(c.redaction), **v})
        elif k == "thresholds":
            c.thresholds = ThresholdConfig(**{**asdict(c.thresholds), **v})
        elif hasattr(c, k):
            setattr(c, k, v)
    return c


def _apply_env(c: Config) -> Config:
    env = os.environ
    if "OTELESCOPE_SERVICE_NAME" in env:
        c.service_name = env["OTELESCOPE_SERVICE_NAME"]
    if "OTELESCOPE_BACKEND" in env:
        c.backend_profile = env["OTELESCOPE_BACKEND"]
    if "OTEL_EXPORTER_OTLP_ENDPOINT" in env:
        c.exporter.endpoint = env["OTEL_EXPORTER_OTLP_ENDPOINT"]
    if "OTELESCOPE_DETECT_HALLUCINATIONS" in env:
        c.detect_hallucinations = env["OTELESCOPE_DETECT_HALLUCINATIONS"].lower() in ("1", "true", "yes", "on")
    return c


def load_config(extra: Dict[str, Any] | None = None) -> Config:
    merged: dict = {}
    merged = _deep_merge(merged, _load_yaml(HOME_CONFIG))
    merged = _deep_merge(merged, _load_yaml(PROJECT_CONFIG))
    if extra:
        merged = _deep_merge(merged, extra)
    cfg = _from_dict(merged)
    cfg = _apply_env(cfg)
    return cfg
