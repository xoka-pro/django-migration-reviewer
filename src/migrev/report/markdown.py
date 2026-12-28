"""Human-readable report. Every value from the bundle is escaped: a PR author wrote it."""

import re
from dataclasses import replace

from migrev.advise.schema import CheckedAdvice
from migrev.model import Finding, Severity
from migrev.report import Review

_MAX_TEXT = 300
_MAX_PROSE = 700
_ZERO_WIDTH = "\u200b"
_ORDER = list(Severity)


def escape(text: str, limit: int = _MAX_TEXT) -> str:
    """Plain text that cannot format, mention, reference or link anything on GitHub."""
    text = _one_line(text, limit)
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r"([\\`*_{}\[\]()|~!])", r"\\\1", text)
    # Backslashes do not stop GitHub from linking these, so break the pattern itself.
    text = re.sub(r"([@#])", rf"\1{_ZERO_WIDTH}", text)
    return re.sub(r"(?i)(:)(?=//)|(www)(?=\.)", rf"\1\2{_ZERO_WIDTH}", text)


def code(text: str) -> str:
    """An inline code span; GitHub does not process mentions or links inside it."""
    return f"`{_one_line(text).replace('`', chr(39)) or '?'}`"


def _prose(text: str) -> str:
    """Text from the model: escaped, except that its inline code stays inline code."""
    parts = _one_line(text, _MAX_PROSE).split("`")
    if len(parts) % 2 == 0:  # an unpaired backtick
        return escape(text, _MAX_PROSE)
    return "".join(
        code(part) if index % 2 else _escape_part(part) for index, part in enumerate(parts)
    )


def _escape_part(text: str) -> str:
    """Like ``escape``, but keeps the spaces next to inline code."""
    head = " " if text[:1] == " " else ""
    tail = " " if text[-1:] == " " and text.strip() else ""
    return head + escape(text, _MAX_PROSE) + tail


def _one_line(text: str, limit: int = _MAX_TEXT) -> str:
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _fenced(text: str) -> str:
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}python\n{text}\n{fence}"


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _headline(review: Review) -> str:
    if review.errors:
        return f"## migrev: {_plural(len(review.errors), 'migration')} could not be analysed"
    parts = [
        _plural(count, noun)
        for severity, noun in (
            (Severity.BLOCK, "blocking problem"),
            (Severity.WARN, "warning"),
            (Severity.INFO, "note"),
        )
        if (count := review.count(severity))
    ]
    return "## migrev: " + (", ".join(parts) or "no problems found")


def _finding(finding: Finding) -> str:
    lock = f" Lock: {code(finding.lock)}." if finding.lock else ""
    return "\n".join(
        [
            f"**{finding.severity.upper()} {finding.rule_id}** {escape(finding.title)}  ",
            f"{code(f'{finding.path}:{finding.line}')}",
            "",
            f"{escape(finding.impact)}{lock} [Documentation]({finding.docs})",
            "",
            "<details><summary>Safe way</summary>",
            "",
            _fenced(finding.fix_template),
            "",
            "</details>",
        ]
    )


def _advice(advice: CheckedAdvice) -> str:
    parts = [f"**Explanation by {code(advice.model)}** {_prose(advice.summary)}"]
    if advice.steps_rejected:
        parts.append(
            f"The generated steps were thrown away because {escape(advice.steps_rejected)}. "
            "Use the safe way listed under each finding."
        )
    if advice.steps:
        steps = [
            f"{number}. **{_prose(step.name)}** {_prose(step.when)}"
            + (f"\n\n{_fenced(step.code.strip())}" if step.code.strip() else "")
            for number, step in enumerate(advice.steps, 1)
        ]
        parts.append(
            "<details><summary>Suggested steps (generated, review before use)</summary>\n\n"
            + "\n\n".join(steps)
            + "\n\n</details>"
        )
    if advice.additional_notes:
        notes = "\n".join(f"- {_prose(note)}" for note in advice.additional_notes)
        parts.append(f"**Additional notes** (from the model, not verified, never block)\n\n{notes}")
    return "\n\n".join(parts)


def render(review: Review, max_length: int | None = None) -> str:
    """``max_length`` drops explanations, then the last findings, but never cuts markup in half."""
    if max_length is not None and review.advice:
        text = render(review)
        return text if len(text) <= max_length else render(replace(review, advice={}), max_length)

    blocks = [_headline(review)]
    if review.errors:
        blocks.append("These files were **not** checked, so the result below is incomplete:")
        blocks.append("\n".join(f"- {code(p)}: {escape(e)}" for p, e in review.errors))

    details: list[str] = []
    ordered = sorted(review.active, key=lambda f: _ORDER.index(f.severity))
    for name in dict.fromkeys(f.migration for f in ordered):
        heading = f"### {code(name)}\n\n"
        for finding in (f for f in ordered if f.migration == name):
            details.append(heading + _finding(finding))
            heading = ""
        if name in review.advice:
            details.append(_advice(review.advice[name]))

    footer = []
    if review.suppressed:
        lines = [
            f"- {f.rule_id} {code(f'{f.path}:{f.line}')} {escape(f.title)}. "
            f"Reason: {escape(f.suppressed or '')}"
            for f in review.suppressed
        ]
        summary = f"{_plural(len(lines), 'finding')} suppressed in the code"
        footer.append(
            f"<details><summary>{summary}</summary>\n\n" + "\n".join(lines) + "\n\n</details>"
        )
    checked = len(review.bundle.migrations) - len(review.errors)
    footer.append(f"{_plural(checked, 'migration')} checked.")

    if max_length is not None:
        size = sum(len(b) + 2 for b in blocks + footer) + 100
        kept = 0
        for block in details:
            size += len(block) + 2
            if size > max_length:
                break
            kept += 1
        if omitted := len(details) - kept:
            details = [*details[:kept], f"_{_plural(omitted, 'more finding')} not shown._"]
    return "\n\n".join(blocks + details + footer) + "\n"
