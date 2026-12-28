"""The only place that talks to a model."""

import hashlib
import json
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Protocol

from pydantic import ValidationError

from migrev.advise.pricing import cost_usd
from migrev.advise.schema import Advice, Reply, Usage

_TIMEOUT_S = 180
# Thinking counts towards the limit, so the answer needs far less than this.
_MAX_TOKENS = 16_000
_EFFORT: Final = "medium"


class LLMError(Exception):
    """No usable answer. The report falls back to the rule templates."""


@dataclass(frozen=True, slots=True)
class LLMRequest:
    model: str
    system: str
    prompt: str

    @property
    def key(self) -> str:
        parts = [self.model, self.system, self.prompt, Advice.model_json_schema()]
        return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


class LLMClient(Protocol):
    def complete(self, request: LLMRequest) -> Reply: ...


class AnthropicClient:
    """Claude API. Credentials come from the environment, usually ANTHROPIC_API_KEY."""

    def __init__(self, http_client: Any = None) -> None:
        import anthropic  # slow to import, and only this client needs it

        self._errors = anthropic.AnthropicError
        try:
            self._client = anthropic.Anthropic(
                timeout=_TIMEOUT_S, max_retries=3, http_client=http_client
            )
        except anthropic.AnthropicError as exc:
            raise LLMError(str(exc)) from exc

    def complete(self, request: LLMRequest) -> Reply:
        started = time.monotonic()
        try:
            response = self._client.messages.parse(
                model=request.model,
                max_tokens=_MAX_TOKENS,
                system=request.system,
                messages=[{"role": "user", "content": request.prompt}],
                output_config={"effort": _EFFORT},
                output_format=Advice,
            )
        except ValidationError as exc:
            raise LLMError("the answer was cut short or does not match the schema") from exc
        except (self._errors, TypeError) as exc:  # TypeError: no credentials at all
            raise LLMError(str(exc)) from exc
        if response.stop_reason != "end_turn" or response.parsed_output is None:
            raise LLMError(f"no usable answer, stop_reason={response.stop_reason}")
        tokens = response.usage
        return Reply(
            advice=response.parsed_output,
            usage=Usage(
                input_tokens=tokens.input_tokens,
                output_tokens=tokens.output_tokens,
                cost_usd=cost_usd(request.model, tokens.input_tokens, tokens.output_tokens),
                latency_s=round(time.monotonic() - started, 2),
            ),
        )


class SubscriptionClient:
    """The user's own, unmodified ``claude`` program, signed in to a Claude plan.

    migrev never sees the login: it starts the program and reads its output.
    """

    def __init__(self, program: str = "claude") -> None:
        self._program = program
        status = self._run(["auth", "status"], "")
        if not status.get("subscriptionType"):
            raise LLMError(
                f"{program} is not signed in to a Claude subscription; run `{program} auth login`"
            )
        self._email = str(status.get("email") or "").lower()

    def complete(self, request: LLMRequest) -> Reply:
        started = time.monotonic()
        result = self._run(
            [
                "--print",
                *("--model", request.model),
                *("--effort", _EFFORT),
                *("--system-prompt", request.system),
                *("--output-format", "json"),
                *("--json-schema", json.dumps(Advice.model_json_schema())),
                # The prompt holds text from a pull request: no tools, and none of the
                # user's settings, hooks, memory, skills or MCP servers.
                *("--tools", ""),
                *("--setting-sources", ""),
                "--safe-mode",
                "--strict-mcp-config",
                "--disable-slash-commands",
                "--no-session-persistence",
            ],
            request.prompt,
        )
        if result.get("is_error") or "structured_output" not in result:
            raise LLMError(f"no usable answer: {str(result.get('result'))[:300]}")
        # The program tells the model who is signed in, and a pull request could ask for it.
        if self._email and self._email in json.dumps(result["structured_output"]).lower():
            raise LLMError("the answer contained the email of your account and was thrown away")
        try:
            tokens = result["usage"]
            return Reply(
                advice=Advice.model_validate(result["structured_output"]),
                usage=Usage(
                    input_tokens=tokens["input_tokens"]
                    + tokens["cache_creation_input_tokens"]
                    + tokens["cache_read_input_tokens"],
                    output_tokens=tokens["output_tokens"],
                    cost_usd=result["total_cost_usd"],
                    latency_s=round(time.monotonic() - started, 2),
                ),
            )
        except (KeyError, TypeError, ValidationError) as exc:
            raise LLMError(f"unexpected answer from {self._program}: {exc}") from exc

    def _run(self, args: list[str], stdin: str) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as empty:
            try:
                done = subprocess.run(  # noqa: S603
                    [self._program, *args],
                    input=stdin,
                    cwd=empty,
                    env=_subscription_environment(),
                    capture_output=True,
                    text=True,
                    timeout=_TIMEOUT_S,
                )
            except FileNotFoundError as exc:
                raise LLMError(f"{self._program} is not installed") from exc
            except subprocess.TimeoutExpired as exc:
                raise LLMError(f"{self._program} took longer than {_TIMEOUT_S} s") from exc
        try:
            data = json.loads(done.stdout)
        except json.JSONDecodeError as exc:
            detail = (done.stderr or done.stdout).strip()[:300]
            raise LLMError(f"{self._program} exited with {done.returncode}: {detail}") from exc
        if not isinstance(data, dict):
            raise LLMError(f"unexpected answer from {self._program}")
        return data


def _subscription_environment() -> dict[str, str]:
    """An API key or a cloud provider would win over the subscription and be billed."""
    kept = {"CLAUDE_CODE_OAUTH_TOKEN"}
    dropped = ("ANTHROPIC_", "CLAUDE_CODE_", "CLAUDECODE")
    return {k: v for k, v in os.environ.items() if k in kept or not k.startswith(dropped)}


class ReplayClient:
    """Recorded answers. With ``source``, missing ones are fetched and recorded."""

    def __init__(self, directory: Path, source: LLMClient | None = None) -> None:
        self._directory = directory
        self._source = source

    def complete(self, request: LLMRequest) -> Reply:
        path = self._directory / f"{request.key}.json"
        if path.is_file():
            return Reply.model_validate_json(path.read_text(encoding="utf-8"))
        if self._source is None:
            raise LLMError(f"no recorded answer {path.name}")
        reply = self._source.complete(request)
        self._directory.mkdir(parents=True, exist_ok=True)
        path.write_text(reply.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return reply
