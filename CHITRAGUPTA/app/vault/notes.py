import re
import yaml
from .naming import validate_note_name

class NoteParseError(ValueError):
    pass

def clean_text(text, max_len=2000):
    value = " ".join(re.sub(r"([\[\]#])", r" \1 ", text).split())
    return value if len(value) <= max_len else value[:max_len-1] + "…"

def wikilink(name):
    return "[[" + validate_note_name(name) + "]]"

def render_note(fm, body):
    return "---\n" + yaml.safe_dump(fm, allow_unicode=True, sort_keys=False) + "---\n" + body

def parse_note(text):
    if not text.startswith("---\n"):
        raise NoteParseError("must start with frontmatter")
    header, sep, body = text[4:].partition("\n---\n")
    if not sep:
        raise NoteParseError("Missing closing delimiter")
    try:
        fm = yaml.safe_load(header)
    except yaml.YAMLError as exc:
        raise NoteParseError("Invalid YAML") from exc
    if not isinstance(fm, dict):
        raise NoteParseError("frontmatter must be a dictionary")
    return fm, body
