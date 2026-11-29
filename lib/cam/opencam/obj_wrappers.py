"""Selected OpenCAM read-only objective APIs; see VENDOR_NOTES.md."""

from __future__ import annotations

from dataclasses import dataclass

from .binary import VuId
from .obj_parser import ObjectiveRecord
from .support_files import ClassTableEntry, SupportData


DOMAIN_LAND = 3
CLASS_OBJECTIVE = 4
TYPE_AIRBASE = 1
TYPE_AIRSTRIP = 2
TYPE_ARMYBASE = 3
SPECIFIC_CARRIER = 7


@dataclass
class Objective:
    """Convenience API for one parsed objective record."""

    record: ObjectiveRecord
    record_index: int
    support: SupportData | None = None

    def get(self, name: str) -> object:
        return self.record.get(name)

    @property
    def objective_type(self) -> int:
        return self.record.objective_type

    @property
    def objective_id(self) -> VuId:
        return self.record.objective_id

    @property
    def name(self) -> str:
        return _fixed_string(self.record.objective_name_raw)

    @property
    def support_ct_number(self) -> int:
        return self.objective_type - 100

    @property
    def camp_id(self) -> int:
        value = self.get("camp_id")
        if not isinstance(value, int):
            raise TypeError("objective camp_id is not an integer")
        return value

    @property
    def x(self) -> int:
        return int(self.get("x"))

    @property
    def y(self) -> int:
        return int(self.get("y"))

    @property
    def class_table_entry(self) -> ClassTableEntry | None:
        if self.support is None:
            return None
        return self.support.ct_by_number.get(self.support_ct_number)

    @property
    def airfield_kind(self) -> str | None:
        ct_entry = self.class_table_entry
        if ct_entry is None:
            return None
        if ct_entry.domain != DOMAIN_LAND or ct_entry.class_ != CLASS_OBJECTIVE:
            return None
        if ct_entry.type_ == TYPE_AIRBASE and ct_entry.specific == SPECIFIC_CARRIER:
            return "carrier"
        if ct_entry.type_ == TYPE_AIRBASE:
            return "airbase"
        if ct_entry.type_ == TYPE_AIRSTRIP:
            return "airstrip"
        if ct_entry.type_ == TYPE_ARMYBASE:
            return "armybase"
        return None


def _fixed_string(value: bytes) -> str:
    return value.split(b"\x00", 1)[0].decode("latin-1", errors="replace")
