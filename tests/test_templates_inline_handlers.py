"""Templates carry no inline event handlers, which a Content Security Policy without 'unsafe-inline' blocks."""

import re
from pathlib import Path

import micboard

TEMPLATE_ROOTS = (Path(micboard.__file__).parent,)
# A handler attribute such as onclick= or onchange=, not a name that merely contains "on" (data-on=, hx-on:).
INLINE_HANDLER = re.compile(r"""[\s"']on[a-z]{3,}\s*=""", re.IGNORECASE)


def test_no_template_uses_an_inline_event_handler() -> None:
    offenders = [
        f"{path.relative_to(root)}:{number}"
        for root in TEMPLATE_ROOTS
        for path in root.rglob("*.html")
        if "templates" in path.parts
        for number, line in enumerate(path.read_text().splitlines(), start=1)
        if INLINE_HANDLER.search(line)
    ]

    assert offenders == []
