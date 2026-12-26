import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.assets.models import AssetStatus
from app.movements.models import MovementType, ReturnCondition

MAX_BATCH = 50


class AssetMovementCreate(BaseModel):
    asset_id: uuid.UUID
    movement_type: MovementType
    to_unit_id: uuid.UUID | None = None
    to_employee_id: uuid.UUID | None = None
    status_to: AssetStatus | None = None
    ticket_id: uuid.UUID | None = None
    notes: str | None = None
    condition: ReturnCondition | None = None


class AssetMovementResponse(BaseModel):
    id: uuid.UUID
    asset_id: uuid.UUID
    movement_type: str
    from_unit_id: uuid.UUID | None = None
    to_unit_id: uuid.UUID | None = None
    from_employee_id: uuid.UUID | None = None
    to_employee_id: uuid.UUID | None = None
    status_from: str | None = None
    status_to: str | None = None
    ticket_id: uuid.UUID | None = None
    notes: str | None = None
    condition: str | None = None
    author_id: uuid.UUID
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AssetMovementDetail(AssetMovementResponse):
    """Com os nomes, para o histórico continuar legível depois que alguém é desligado."""

    from_employee_name: str | None = None
    to_employee_name: str | None = None
    author_name: str | None = None


class AssetReserveRequest(BaseModel):
    employee_id: uuid.UUID | None = None
    ticket_id: uuid.UUID | None = None
    notes: str | None = None


class AssetDeliveryRequest(BaseModel):
    employee_id: uuid.UUID
    ticket_id: uuid.UUID | None = None
    notes: str | None = None


class AssetTransferRequest(BaseModel):
    employee_id: uuid.UUID
    ticket_id: uuid.UUID | None = None
    notes: str | None = None


class ReturnDetails(BaseModel):
    notes: str | None = None
    condition: ReturnCondition | None = None

    @model_validator(mode="after")
    def _explain_problem(self):
        if self.condition in (ReturnCondition.DAMAGED, ReturnCondition.INCOMPLETE) and not (self.notes or "").strip():
            raise ValueError("Descreva nas observações o dano ou o que está faltando.")
        return self


class AssetReturnRequest(ReturnDetails):
    ticket_id: uuid.UUID | None = None


class ReturnItem(ReturnDetails):
    asset_id: uuid.UUID


class BatchReturnRequest(BaseModel):
    """``employee_id`` é com quem se espera que os equipamentos estejam: se algum mudou de mãos, nada é gravado."""

    employee_id: uuid.UUID
    ticket_id: uuid.UUID | None = None
    items: list[ReturnItem] = Field(min_length=1, max_length=MAX_BATCH)

    @field_validator("items")
    @classmethod
    def _no_duplicates(cls, items: list[ReturnItem]) -> list[ReturnItem]:
        if len({i.asset_id for i in items}) != len(items):
            raise ValueError("Há equipamento repetido na lista.")
        return items


class BatchDeliveryRequest(BaseModel):
    employee_id: uuid.UUID
    ticket_id: uuid.UUID | None = None
    notes: str | None = None
    asset_ids: list[uuid.UUID] = Field(min_length=1, max_length=MAX_BATCH)

    @field_validator("asset_ids")
    @classmethod
    def _no_duplicates(cls, ids: list[uuid.UUID]) -> list[uuid.UUID]:
        if len(set(ids)) != len(ids):
            raise ValueError("Há equipamento repetido na lista.")
        return ids


class AssetInspectionRequest(BaseModel):
    approved: bool
    send_to_maintenance: bool = False
    notes: str | None = None
