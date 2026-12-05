"""Tags on media files: one place for the rules, used by the API and tests."""
import re

MAX_TAGS = 20
MAX_LEN = 40
_SPACE = re.compile(r"\s+")


def clean(tag: str) -> str:
    """Trim, collapse spaces, lower-case (Arabic is unaffected), cut to MAX_LEN."""
    return _SPACE.sub(" ", str(tag)).strip().lower()[:MAX_LEN].strip()


def normalize(tags) -> list[str]:
    """Clean, drop empties and duplicates (keeping order). Raises ValueError
    when there are too many or one contains a comma."""
    if isinstance(tags, str):
        tags = tags.split(",")
    if not isinstance(tags, (list, tuple)):
        raise ValueError("A list of tags.")
    out: list[str] = []
    for t in tags:
        if "," in str(t):
            raise ValueError("Tags can't contain commas.")
        c = clean(t)
        if c and c not in out:
            out.append(c)
    if len(out) > MAX_TAGS:
        raise ValueError(f"At most {MAX_TAGS} tags per file.")
    return out
