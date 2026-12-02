from enum import StrEnum


class DocumentKind(StrEnum):
    CV = "cv"
    PROJECTS = "projects"
    EXPERIENCE = "experience"
    OTHER = "other"


class DocumentStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"
