"""Allowed values for constrained columns. One place, reused by DB checks,
validation schemas, the classifier and the UI."""
from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    AGENT = "agent"


class Status(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    WAITING = "waiting"
    RESOLVED = "resolved"
    CLOSED = "closed"


class Category(StrEnum):
    BILLING = "billing"
    TECHNICAL = "technical"
    SECURITY = "security"
    ACCOUNT = "account"
    OTHER = "other"


class Urgency(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class Language(StrEnum):
    ENGLISH = "english"
    HINDI = "hindi"
    BANGLA = "bangla"
    HINGLISH = "hinglish"
    BANGLISH = "banglish"
    MIXED = "mixed"
    UNKNOWN = "unknown"


class Script(StrEnum):
    LATIN = "latin"
    DEVANAGARI = "devanagari"
    BENGALI = "bengali"
    MIXED = "mixed"
    UNKNOWN = "unknown"


class MessageKind(StrEnum):
    CUSTOMER = "customer"
    AGENT_REPLY = "agent_reply"
    INTERNAL_NOTE = "internal_note"


class Channel(StrEnum):
    WEB = "web"
    IMPORT = "import"


class CorrectionField(StrEnum):
    QUEUE = "queue"
    CATEGORY = "category"
    URGENCY = "urgency"


# Queue slugs. "triage" is where low-confidence tickets wait for a human.
QUEUE_SLUGS = ["billing", "technical", "security", "account", "other", "triage"]
