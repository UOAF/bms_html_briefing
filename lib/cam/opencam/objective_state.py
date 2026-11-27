"""Selected OpenCAM objective state without feature layouts; see VENDOR_NOTES.md."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .binary import VuId
from .obd_parser import ObjectiveDeltaRecord
from .obd_wrappers import ObjectiveDelta
from .obj_parser import ObjectiveRecord
from .obj_wrappers import Objective
from .support_files import SupportData


class ObjectiveMergeError(RuntimeError):
    """Raised when objective deltas cannot be merged deterministically."""


@dataclass
class CurrentObjective:
    """Objective state with immutable base data and optional current delta."""

    base: Objective
    delta: ObjectiveDelta | None = None

    @property
    def objective_id(self) -> VuId:
        return self.base.objective_id

    @property
    def objective_type(self) -> int:
        return self.base.objective_type

    @property
    def name(self) -> str:
        return self.base.name

    @property
    def camp_id(self) -> int:
        return self.base.camp_id

    @property
    def owner(self) -> int:
        return self.delta.owner if self.delta is not None else int(self.base.get("owner"))


def merge_objective_deltas(
    base_records: Sequence[ObjectiveRecord],
    delta_records: Sequence[ObjectiveDeltaRecord],
    *,
    support: SupportData | None = None,
) -> tuple[CurrentObjective, ...]:
    """Overlay deltas by objective ID without loading feature layouts."""

    deltas_by_id: dict[VuId, ObjectiveDelta] = {}
    for index, record in enumerate(delta_records):
        delta = ObjectiveDelta(record, index)
        if delta.objective_id in deltas_by_id:
            raise ObjectiveMergeError(f"duplicate objective delta id {delta.objective_id}")
        deltas_by_id[delta.objective_id] = delta

    merged: list[CurrentObjective] = []
    for index, record in enumerate(base_records):
        base = Objective(record, index, support)
        delta = deltas_by_id.pop(base.objective_id, None)
        merged.append(CurrentObjective(base=base, delta=delta))

    if deltas_by_id:
        sample = next(iter(deltas_by_id))
        raise ObjectiveMergeError(
            f"{len(deltas_by_id)} objective deltas do not exist in base objectives; "
            f"first missing id {sample}"
        )

    return tuple(merged)
