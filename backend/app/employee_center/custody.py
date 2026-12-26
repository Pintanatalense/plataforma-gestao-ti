"""
Períodos de posse a partir das movimentações, que são a origem do dado: nada é copiado para a ficha.

Reserva não é posse: o equipamento reservado ainda está com a TI.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from app.assets.models import AssetStatus
from app.movements.models import AssetMovement

RESERVED = AssetStatus.RESERVED.value


@dataclass
class Custody:
    asset_id: uuid.UUID
    start: AssetMovement | None
    end: AssetMovement | None = None


def _held_before(movement: AssetMovement, employee_id: uuid.UUID) -> bool:
    return movement.from_employee_id == employee_id and movement.status_from != RESERVED


def _held_after(movement: AssetMovement, employee_id: uuid.UUID) -> bool:
    return movement.to_employee_id == employee_id and movement.status_to != RESERVED


def direction(movement: AssetMovement, employee_id: uuid.UUID) -> str:
    before, after = _held_before(movement, employee_id), _held_after(movement, employee_id)
    if after and not before:
        return "received"
    if before and not after:
        return "released"
    return "other"


def custody_periods(movements: Iterable[AssetMovement], employee_id: uuid.UUID) -> list[Custody]:
    """Do mais antigo para o mais novo. ``end`` nulo: ainda com a pessoa; ``start`` nulo: entrega sem registro."""
    open_by_asset: dict[uuid.UUID, Custody] = {}
    periods: list[Custody] = []
    for movement in movements:
        way = direction(movement, employee_id)
        if way == "received":
            period = Custody(movement.asset_id, start=movement)
            open_by_asset[movement.asset_id] = period
            periods.append(period)
        elif way == "released":
            period = open_by_asset.pop(movement.asset_id, None)
            if period is None:
                period = Custody(movement.asset_id, start=None)
                periods.append(period)
            period.end = movement
    return periods
