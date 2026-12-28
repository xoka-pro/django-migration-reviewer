"""Body of the pull request comment."""

from migrev.report import Review, markdown

# Finds the comment from the previous push, so that a PR only ever has one.
MARKER = "<!-- migrev -->"
_MAX_COMMENT = 65_536  # GitHub rejects longer comments


def render(review: Review) -> str:
    body = markdown.render(review, max_length=_MAX_COMMENT - len(MARKER) - 1)
    if len(body) + len(MARKER) + 1 > _MAX_COMMENT:
        # Only errors or suppressions can still be too long; the totals always fit.
        body = f"{body.splitlines()[0]}\n\nThe report is too long for a comment.\n"
    return f"{MARKER}\n{body}"
