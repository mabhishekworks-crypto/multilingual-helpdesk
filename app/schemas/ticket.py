"""Validation for incoming tickets. The public form and the JSON import endpoint
both go through this one model, so the rules cannot drift apart."""
import re

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, ValidationError, field_validator

# Deliberately simple: one "@", no spaces, a dot in the domain. Real verification
# happens by sending mail, which is out of scope here.
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class TicketIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    # AliasChoices lets the import endpoint accept friendlier names too
    # ("name", "email", "body") while the form uses the canonical ones.
    customer_name: str = Field(min_length=1, max_length=120,
                               validation_alias=AliasChoices("customer_name", "name"))
    customer_email: str = Field(max_length=254,
                                validation_alias=AliasChoices("customer_email", "email"))
    subject: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=5000,
                         validation_alias=AliasChoices("message", "body"))

    @field_validator("customer_name", "subject", "message")
    @classmethod
    def no_null_bytes(cls, v: str) -> str:
        return v.replace("\x00", "")

    @field_validator("customer_email")
    @classmethod
    def check_email(cls, v: str) -> str:
        v = v.lower()
        if not EMAIL_RE.match(v):
            raise ValueError("Enter a valid email address, like name@example.com.")
        return v


def friendly_errors(exc: ValidationError) -> dict[str, str]:
    """Turn pydantic errors into one short message per field for the form."""
    out: dict[str, str] = {}
    for e in exc.errors():
        field = str(e["loc"][0]) if e["loc"] else "form"
        kind = e["type"]
        if kind in ("string_too_short", "missing"):
            msg = "This field is required."
        elif kind == "string_too_long":
            msg = f"Too long (maximum {e['ctx']['max_length']} characters)."
        else:
            msg = e["msg"].removeprefix("Value error, ")
        out.setdefault(field, msg)
    return out
