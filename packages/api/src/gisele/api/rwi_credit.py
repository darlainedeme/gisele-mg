"""The Relative Wealth Index's credit, in the words, from this one constant wherever the server
serves or writes it: every download that holds a value read from the index, the report, and the map
layer's source line.

The pages read the same words from `packages/web/src/content/licences.ts`."""

from __future__ import annotations

from collections.abc import Mapping
from html import escape
from typing import Any

CREDIT = (
    "Relative Wealth Index: Data for Good at Meta; Chi, Fang, Chatterjee and Blumenstock "
    "(2022), PNAS 119(3), e2113658119. CC BY-NC 4.0. Modified by GISEle-L (aggregated and "
    "used as a demand input). Non-commercial use only."
)
DATA_URL = "https://data.humdata.org/dataset/relative-wealth-index"
LICENCE_URL = "https://creativecommons.org/licenses/by-nc/4.0/legalcode"
# in files, the two links follow the credit on the same line
FILE_LINE = f"{CREDIT} {DATA_URL} {LICENCE_URL}"
# a file of many sites: the credit for each site whose households read the index, which is every
# site where the index exists, since block 3's default wealth source is the index
WHERE = f"For each site whose households read the index: {FILE_LINE}"

OLD_FORMS = (
    "Relative Wealth Index by Meta and CIESIN, CC BY-NC 4.0 (non-commercial use only)",
    "relative wealth index by Meta and CIESIN, CC BY-NC 4.0 (non-commercial use only)",
    "CC BY-NC 4.0: fine for research, not for commercial use",
)


def credited(text: str) -> str:
    """`text` with any earlier wording replaced by the credit."""
    for old in OLD_FORMS:
        if old in text:
            # the credit ends in its own full stop, so a stop after the old form goes
            text = text.replace(old + ".", CREDIT).replace(old, CREDIT)
    return text


def credited_json(value: Any) -> Any:
    """A served JSON value with every string's older wording replaced by the credit; a value
    holding none comes back as the same object."""
    if isinstance(value, str):
        return credited(value)
    if isinstance(value, Mapping):
        out = {k: credited_json(v) for k, v in value.items()}
        return value if all(out[k] is value[k] for k in value) else out
    if isinstance(value, list):
        items = [credited_json(v) for v in value]
        return value if all(a is b for a, b in zip(items, value, strict=True)) else items
    return value


def credited_bytes(body: bytes) -> bytes:
    """A stored JSON file's bytes, served."""
    for old in OLD_FORMS:
        raw = old.encode()
        if raw in body:
            body = body.replace(raw + b".", CREDIT.encode()).replace(raw, CREDIT.encode())
    return body


ZIP_NOTE = "relative-wealth-index-credit.txt"


def with_zip_note(data: bytes) -> bytes:
    """A kept portfolio zip with the credit added as a text file, so a zip built before the credit
    carries it too; a zip that has it, or bytes that are not a zip, come back unchanged."""
    import io
    import zipfile

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if ZIP_NOTE in z.namelist():
                return data
        buf = io.BytesIO(data)
        with zipfile.ZipFile(buf, "a", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr(ZIP_NOTE, WHERE + "\n")
        return buf.getvalue()
    except zipfile.BadZipFile:
        return data


def comment_line() -> str:
    """The credit as a file's first line, for a CSV whose readers skip lines starting `#`."""
    return f"# {FILE_LINE}\n"


def without_comments(text: str) -> str:
    """A CSV's text without its leading lines that start `#` (the credit, and any other
    header comment), so a file this server wrote reads back as it was written."""
    lines = text.splitlines(keepends=True)
    k = 0
    while k < len(lines) and lines[k].lstrip("\ufeff").startswith("#"):
        k += 1
    return "".join(lines[k:])


def html() -> str:
    """The credit for an HTML page: "Relative Wealth Index" links to the data, "CC BY-NC 4.0"
    to the licence's legal code."""
    text = escape(CREDIT)
    text = text.replace(
        "Relative Wealth Index",
        f'<a href="{DATA_URL}" rel="noreferrer">Relative Wealth Index</a>',
        1,
    )
    return text.replace(
        "CC BY-NC 4.0", f'<a href="{LICENCE_URL}" rel="noreferrer">CC BY-NC 4.0</a>', 1
    )


def reads_index(block3: Mapping[str, Any] | None) -> bool:
    """Whether a study's households read the index (block 3's stored wealth source), the
    rule the pages show the notice by (`demand.wealth.source === "rwi"`)."""
    return ((block3 or {}).get("wealth") or {}).get("source") == "rwi"
