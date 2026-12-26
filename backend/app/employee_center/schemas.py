"""Central do Colaborador (Schemas): respostas da ficha individual."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.organization.schemas import EmployeeOut


class PersonRef(BaseModel):
    id: uuid.UUID
    name: str
    registration_number: str

    model_config = ConfigDict(from_attributes=True)


class AccountRef(BaseModel):
    """Conta de acesso local. Só para quem vê usuários; o e-mail do login é independente do corporativo."""

    id: uuid.UUID
    email: str
    is_active: bool


class Sections(BaseModel):
    """Partes da ficha que quem pede pode abrir. A tela esconde o resto; o servidor recusa mesmo assim."""

    account: bool
    assets: bool


class EmployeeRecord(BaseModel):
    employee: EmployeeOut
    manager: PersonRef | None = None
    subordinates_count: int
    account: AccountRef | None = None
    sections: Sections
    # Nulos quando quem pede não vê ativos.
    assets_in_custody: int | None = None
    assets_reserved: int | None = None


class CustodyOut(BaseModel):
    """Um período em que o equipamento ficou sob responsabilidade do colaborador."""

    asset_id: uuid.UUID
    tag: str
    name: str
    serial_number: str | None = None
    category: str | None = None
    status: str
    # Nulo: equipamento anterior ao histórico de movimentações.
    received_at: datetime | None = None
    received_ticket_id: uuid.UUID | None = None
    returned_at: datetime | None = None
    returned_ticket_id: uuid.UUID | None = None
    # RETURN, TRANSFER, DECOMMISSION... como o período terminou
    ended_by: str | None = None
    # Só em devoluções: GOOD, DAMAGED, INCOMPLETE
    condition: str | None = None


class EmployeeAssets(BaseModel):
    current: list[CustodyOut]
    reserved: list[CustodyOut]
    returned: list[CustodyOut]


class EmployeeMovementOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    movement_type: str
    # received: chegou à pessoa; released: saiu dela; other: continuou com ela (manutenção, troca de unidade) ou reserva
    direction: str
    asset_id: uuid.UUID
    asset_tag: str
    asset_name: str
    from_employee: str | None = None
    to_employee: str | None = None
    status_from: str | None = None
    status_to: str | None = None
    ticket_id: uuid.UUID | None = None
    notes: str | None = None
    condition: str | None = None
    author: str | None = None


class EmployeeTicketOut(BaseModel):
    id: uuid.UUID
    title: str
    status: str
    priority: str
    category: str | None = None
    created_at: datetime
    # requester: a pessoa é a solicitante; equipment: o chamado movimentou equipamento dela
    relation: str
