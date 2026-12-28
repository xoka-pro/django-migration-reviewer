"""Prices from pricing.toml."""

import tomllib
from functools import cache
from importlib import resources


@cache
def _models() -> dict[str, dict[str, float]]:
    text = resources.files("migrev").joinpath("pricing.toml").read_text(encoding="utf-8")
    models: dict[str, dict[str, float]] = tomllib.loads(text)["models"]
    return models


def check_model(model: str) -> None:
    if model not in _models():
        known = ", ".join(_models())
        raise ValueError(f"no price for model {model!r} in pricing.toml; known models: {known}")


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    price = _models()[model]
    prefix = "long_" if input_tokens > price.get("long_prompt_tokens", float("inf")) else ""
    tokens = input_tokens * price[f"{prefix}input"] + output_tokens * price[f"{prefix}output"]
    return tokens / 1_000_000
