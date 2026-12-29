import hashlib
import re
import unicodedata

ENTITY_TYPES = dict(person=("PERSON", "people"), account=("ACC", "accounts"),
                    phone=("PHONE", "phones"), place=("PLACE", "places"), device=("DEVICE", "devices"))

def allowed(c):
    return c.isalnum() or unicodedata.category(c).startswith("M")

def slugify(value):
    value = unicodedata.normalize("NFC", value).lower()
    slug = re.sub("-+", "-", "".join(c if allowed(c) else "-" for c in value)).strip("-")
    return slug or hashlib.sha256(value.encode()).hexdigest()[:8]

def normalize_account(value):
    return "".join(c for c in value.upper() if c.isalnum())

def normalize_phone(value):
    digits = re.sub(r"\D", "", value)
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return "91" + digits if len(digits) == 10 else digits

def kind(t):
    if t not in ENTITY_TYPES:
        raise ValueError("unknown entity type")
    return ENTITY_TYPES[t]

def entity_folder(t):
    return kind(t)[1]

def entity_key(t, value):
    normalize = {"account": normalize_account, "phone": normalize_phone}.get(t, slugify)
    return validate_note_name(kind(t)[0] + "-" + normalize(value))

entity_note_name = entity_key

def validate_note_name(value):
    if not value:
        raise ValueError("cannot be empty")
    if len(value) > 120:
        raise ValueError("too long")
    if not all(allowed(c) or c in "-_" for c in value):
        raise ValueError("invalid character")
    return value

def identifier(prefix, minimum, label):
    def check(value):
        if not re.fullmatch(prefix + "-[0-9]{" + str(minimum) + ",}", value):
            raise ValueError("invalid " + label)
        return value
    return check

validate_case_id = identifier("CASE", 3, "case_id")
validate_file_id = identifier("EV", 4, "file_id")
validate_claim_id = identifier("CL", 4, "claim_id")
validate_flag_id = identifier("FLAG", 4, "flag_id")
