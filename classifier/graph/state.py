"""The graph's state and the result of one run (PIPE-001.1, R-PIPE-1)."""

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TypedDict

from classifier.graph.caption import CaptionResult
from classifier.graph.classify import ClassifyResult
from classifier.graph.ingest import IngestResult
from classifier.graph.name import NameResult
from classifier.graph.sanitize import SanitizeResult


class GraphState(TypedDict):
    """What flows between nodes. `counts` holds each finished node's summary by node name."""

    run_id: str
    dry_run: bool
    counts: dict[str, object]


@dataclass(frozen=True)
class RunResult:
    """What one `run` did: the summary counts per node, in the order the nodes ran."""

    run_id: str
    dry_run: bool
    counts: "MappingProxyType[str, object]" = field(default_factory=lambda: MappingProxyType({}))
    record_id: int | None = None  # PIPE-002.1: this run's `runs.id`

    @property
    def ingest(self) -> IngestResult:
        """The ingest node's counts (CLI-002 and gate 1 read these)."""
        found = self.counts["ingest"]
        if not isinstance(found, IngestResult):
            raise TypeError(f"counts['ingest'] is {type(found).__name__}, not an IngestResult")
        return found

    @property
    def sanitize(self) -> SanitizeResult:
        """The sanitize node's counts (CLI-003 and gate 2 read these)."""
        found = self.counts["sanitize"]
        if not isinstance(found, SanitizeResult):
            raise TypeError(f"counts['sanitize'] is {type(found).__name__}, not a SanitizeResult")
        return found

    @property
    def classify(self) -> ClassifyResult:
        """The classify node's counts (CLI-005 and gate 3 read these)."""
        found = self.counts["classify"]
        if not isinstance(found, ClassifyResult):
            raise TypeError(f"counts['classify'] is {type(found).__name__}, not a ClassifyResult")
        return found

    @property
    def caption(self) -> CaptionResult:
        """The caption node's counts (CLI-011 reads these)."""
        found = self.counts["caption"]
        if not isinstance(found, CaptionResult):
            raise TypeError(f"counts['caption'] is {type(found).__name__}, not a CaptionResult")
        return found

    @property
    def name(self) -> NameResult:
        """The name node's counts (CLI-005 and gate 5 read these)."""
        found = self.counts["name"]
        if not isinstance(found, NameResult):
            raise TypeError(f"counts['name'] is {type(found).__name__}, not a NameResult")
        return found
