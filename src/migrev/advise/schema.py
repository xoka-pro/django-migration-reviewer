"""What the model returns, and what is left of it after checking."""

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class MigrationStep(_Strict):
    name: str
    code: str = Field(description="Python, or an empty string when the step needs no code")
    when: str = Field(description="when to deploy it and what to check first")


class Advice(_Strict):
    summary: str = Field(description="at most two sentences")
    steps: list[MigrationStep]
    additional_notes: list[str] = Field(description="at most three")


class Usage(_Strict):
    input_tokens: int
    output_tokens: int
    # List price. With a subscription nothing is billed, but limits are used up.
    cost_usd: float
    latency_s: float


class Reply(_Strict):
    advice: Advice
    usage: Usage


class CheckedAdvice(_Strict):
    summary: str
    steps: list[MigrationStep]
    # Why the generated steps were thrown away; the rule templates remain.
    steps_rejected: str | None
    additional_notes: list[str]
    model: str
    prompt_version: str
    usage: Usage
