"""Job sources. Each module exposes a fetch(config) -> list[Job] function."""
from dataclasses import dataclass


@dataclass
class Job:
    id: str
    title: str
    company: str
    location: str
    remote: bool
    url: str
    description: str
    source: str
    posted_date: str = ""
    salary: str = ""

    @property
    def dedupe_key(self):
        return f"{self.source}:{self.id}"
