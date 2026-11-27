"""Selected OpenCAM read-only objective-delta APIs; see VENDOR_NOTES.md."""

from __future__ import annotations

from dataclasses import dataclass

from .binary import VuId
from .obd_parser import ObjectiveDeltaRecord


@dataclass
class ObjectiveDelta:
    """Convenience API for one parsed objective-delta record."""

    record: ObjectiveDeltaRecord
    record_index: int

    def get(self, name: str) -> object:
        return self.record.get(name)

    @property
    def objective_id(self) -> VuId:
        return self.record.objective_id

    @property
    def owner(self) -> int:
        return int(self.get("owner"))
