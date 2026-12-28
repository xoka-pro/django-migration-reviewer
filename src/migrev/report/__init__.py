"""Render the result of a review."""

from dataclasses import dataclass, field

from migrev.advise.schema import CheckedAdvice
from migrev.model import Bundle, Finding, Severity


@dataclass(frozen=True, slots=True)
class Review:
    bundle: Bundle
    findings: list[Finding]
    # By "app.name". Only ever displayed: counts and the exit code ignore it.
    advice: dict[str, CheckedAdvice] = field(default_factory=dict)

    @property
    def active(self) -> list[Finding]:
        return [f for f in self.findings if f.suppressed is None]

    @property
    def suppressed(self) -> list[Finding]:
        return [f for f in self.findings if f.suppressed is not None]

    @property
    def errors(self) -> list[tuple[str, str]]:
        """Path and reason for each migration that could not be collected."""
        return [(m.path, m.collect_error) for m in self.bundle.migrations if m.collect_error]

    def count(self, severity: Severity) -> int:
        return sum(f.severity is severity for f in self.active)
