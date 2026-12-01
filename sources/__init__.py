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
        """Stable across sources and days.

        The old key was f"{source}:{id}", so the same role seen on Adzuna on
        Monday and on the employer's Greenhouse board on Wednesday counted as
        two different jobs — it would be re-scored, re-tailored, and could be
        applied to twice. Keying on title+company+city fixes that.
        """
        import re as _re

        def norm(v):
            return _re.sub(r"[^a-z0-9]+", " ", (v or "").lower()).strip()

        # Keep only the city-ish part of the location so "Chennai, TN, India"
        # and "Chennai" collapse to the same key. Split before normalizing —
        # norm() strips commas.
        loc = norm((self.location or "").split(",")[0])
        return f"{norm(self.title)}|{norm(self.company)}|{loc}"

    @property
    def source_key(self):
        return f"{self.source}:{self.id}"
