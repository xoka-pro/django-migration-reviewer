"""``[tool.migrev]`` in the project's pyproject.toml."""

import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from migrev.errors import MigrevError


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    settings_module: str | None = None


def load_config(project_dir: Path) -> Config:
    path = project_dir / "pyproject.toml"
    if not path.is_file():
        return Config()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        return Config.model_validate(data.get("tool", {}).get("migrev", {}))
    except (tomllib.TOMLDecodeError, ValidationError) as exc:
        raise MigrevError(f"invalid configuration in {path}: {exc}") from exc
