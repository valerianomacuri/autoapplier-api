from dataclasses import dataclass

from autoapplier.domain.entities.interview import Interview


@dataclass(frozen=True, slots=True)
class InterviewView:
    interview: Interview
    status: str
