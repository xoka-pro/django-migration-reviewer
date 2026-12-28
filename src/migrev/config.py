"""``[tool.migrev]`` in the project's pyproject.toml."""

import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from migrev.advise.pricing import check_model
from migrev.errors import MigrevError
from migrev.model import Severity
from migrev.rules.engine import RULE_IDS


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    settings_module: str | None = None
    postgres_version: int = Field(default=17, ge=12)
    fail_on: Severity = Severity.BLOCK
    disable: frozenset[str] = frozenset()
    # Warnings about a single one of these tables become blocking.
    large_tables: frozenset[str] = frozenset()
    model: str = "claude-sonnet-5-6"

    @field_validator("disable")
    @classmethod
    def _known_rules(cls, value: frozenset[str]) -> frozenset[str]:
        if unknown := value - set(RULE_IDS):
            raise ValueError(f"unknown rules: {', '.join(sorted(unknown))}")
        return value

    @field_validator("model")
    @classmethod
    def _has_a_price(cls, value: str) -> str:
        check_model(value)
        return value

    @field_validator("fail_on")
    @classmethod
    def _can_fail(cls, value: Severity) -> Severity:
        if value is Severity.INFO:
            raise ValueError("must be 'block' or 'warn'")
        return value


def load_config(project_dir: Path) -> Config:
    path = project_dir / "pyproject.toml"
    if not path.is_file():
        return Config()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        return Config.model_validate(data.get("tool", {}).get("migrev", {}))
    except (tomllib.TOMLDecodeError, ValidationError) as exc:
        raise MigrevError(f"invalid configuration in {path}: {exc}") from exc
