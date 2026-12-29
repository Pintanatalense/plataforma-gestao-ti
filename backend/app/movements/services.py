import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from app.assets.models import Asset, AssetStatus
from app.assets.repository import AssetRepository
from app.core.exceptions import (
    AppException,
    BusinessRuleException,
    ConflictException,
    NotFoundException,
    ValidationException,
)
from app.movements.models import AssetMovement, MovementType, ReturnCondition
from app.movements.repository import AssetMovementRepository
from app.movements.schemas import (
    AssetMovementCreate,
    AssetMovementDetail,
    AssetMovementResponse,
    BatchDeliveryRequest,
    BatchReturnRequest,
)
from app.organization.services import ensure_can_receive_assets


# Situações em que o equipamento está com a TI ou fora de uso: não combinam com um responsável.
WITHOUT_HOLDER = (AssetStatus.IN_STOCK.value, AssetStatus.PENDING_INSPECTION.value, AssetStatus.DECOMMISSIONED.value)


def ensure_reservation_respected(
    status_from: str, holder: uuid.UUID | None, status_to: str, target: uuid.UUID | None, movement_type: str
) -> None:
    """Reserva só termina por cancelamento ou por entrega a quem ela indica (ADR-029). Vale para toda movimentação e para
    a edição do ativo; continuar reservado para a mesma pessoa (transporte) é livre."""
    if status_from != AssetStatus.RESERVED.value:
        return
    if holder is not None and target is not None and target != holder:
        raise ConflictException(
            "Ativo reservado para outro colaborador. Cancele a reserva antes de mudar o destinatário.",
            {"rule": "asset.reserved"},
        )
    if movement_type == MovementType.RESERVATION_CANCEL.value:
        return
    # Transporte continua reservado; só a entrega põe em uso. Reserva não é posse: não há o que devolver, e mandar para
    # manutenção criaria uma posse que não existiu.
    kept = (MovementType.TRANSFER.value, MovementType.RESERVATION.value)  # RESERVATION: a edição indica quem faltava
    still_reserved = movement_type in kept and status_to == AssetStatus.RESERVED.value
    delivered = movement_type == MovementType.ASSIGNMENT.value and status_to == AssetStatus.IN_USE.value
    if not (still_reserved and (target is not None or holder is None)) and not (delivered and target is not None):
        raise ConflictException(
            "Ativo reservado. Cancele a reserva antes de registrar esta operação.", {"rule": "asset.reserved"}
        )


class AssetMovementService:
    def __init__(self, repo: AssetMovementRepository, asset_repo: AssetRepository):
        self.repo = repo
        self.asset_repo = asset_repo

    async def list_movements_by_asset(self, asset_id: uuid.UUID) -> list[AssetMovementDetail]:
        return [
            AssetMovementDetail(
                **AssetMovementResponse.model_validate(m).model_dump(),
                from_employee_name=m.from_employee.name if m.from_employee else None,
                to_employee_name=m.to_employee.name if m.to_employee else None,
                author_name=(m.author.employee.name if m.author.employee else m.author.email) if m.author else None,
            )
            for m in await self.repo.list_movements_by_asset(asset_id)
        ]

    async def create_movement(self, data: AssetMovementCreate, author_id: uuid.UUID) -> AssetMovement:
        # Usa lock transacional para impedir concorrência em operações de movimentação
        asset = await self.asset_repo.get_asset_for_update(data.asset_id)
        if not asset:
            raise NotFoundException("Ativo", data.asset_id)

        if asset.status == AssetStatus.DECOMMISSIONED.value:
            raise BusinessRuleException("Ativo baixado não pode sofrer novas movimentações.")

        movement_type = data.movement_type
        movement_type_str = movement_type.value if isinstance(movement_type, MovementType) else str(movement_type)

        from_unit_id = asset.unit_id
        to_unit_id = data.to_unit_id or asset.unit_id
        from_employee_id = asset.employee_id
        status_from = asset.status
        ticket_id = data.ticket_id

        # Regras da Máquina de Estados por tipo de movimentação
        if movement_type_str == MovementType.RESERVATION.value:
            # Reserva: apenas ativos disponíveis em estoque podem ser reservados
            if asset.status == AssetStatus.RESERVED.value:
                raise ConflictException("Ativo já se encontra reservado.")
            if asset.status == AssetStatus.IN_USE.value or asset.employee_id is not None:
                raise ConflictException("Ativo já está em uso / atribuído a um colaborador.")
            if asset.status == AssetStatus.PENDING_INSPECTION.value:
                raise BusinessRuleException("Ativo aguarda conferência/inspeção técnica pós-devolução e não pode ser reservado.")
            if asset.status == AssetStatus.MAINTENANCE.value:
                raise BusinessRuleException("Ativo em manutenção não pode ser reservado.")

            to_employee_id = data.to_employee_id
            status_to = AssetStatus.RESERVED.value

        elif movement_type_str == MovementType.RESERVATION_CANCEL.value:
            # Cancelamento de reserva: retorna ao estoque
            if asset.status != AssetStatus.RESERVED.value:
                raise BusinessRuleException(f"Não é possível cancelar reserva: ativo está com status {asset.status}.")

            to_employee_id = None
            status_to = AssetStatus.IN_STOCK.value

        elif movement_type_str == MovementType.ASSIGNMENT.value:
            # Prevenção de conflito: entrega duplicada em ativo em uso
            if asset.status == AssetStatus.IN_USE.value or (asset.employee_id is not None and asset.status != AssetStatus.RESERVED.value):
                raise ConflictException("Ativo já está em uso / atribuído a um colaborador.")
            if asset.status == AssetStatus.PENDING_INSPECTION.value:
                raise BusinessRuleException("Ativo aguarda conferência/inspeção técnica pós-devolução antes de ser entregue.")
            if asset.status == AssetStatus.MAINTENANCE.value:
                raise BusinessRuleException("Ativo em manutenção não pode ser entregue.")
            if not data.to_employee_id:
                raise ValidationException("Atribuição de ativo exige o colaborador responsável (to_employee_id).")

            to_employee_id = data.to_employee_id
            status_to = (
                data.status_to.value if isinstance(data.status_to, AssetStatus) else data.status_to
            ) or AssetStatus.IN_USE.value

        elif movement_type_str == MovementType.RETURN.value:
            # Devolução física: transiciona por padrão para PENDING_INSPECTION (aguardando conferência)
            # A devolução não deve significar liberação automática para nova entrega.
            if asset.status not in (AssetStatus.IN_USE.value, AssetStatus.RESERVED.value):
                if not data.status_to:
                    raise BusinessRuleException(f"Não é possível registrar devolução para ativo com status {asset.status}.")

            to_employee_id = None
            status_to = (
                data.status_to.value if isinstance(data.status_to, AssetStatus) else data.status_to
            ) or AssetStatus.PENDING_INSPECTION.value

        elif movement_type_str == MovementType.INSPECTION_RELEASE.value:
            # Liberação pós-inspeção: equipamento conferido com sucesso e liberado para estoque
            if asset.status not in (AssetStatus.PENDING_INSPECTION.value, AssetStatus.MAINTENANCE.value):
                raise BusinessRuleException(
                    f"Apenas ativos aguardando inspeção ou em manutenção podem ser liberados para estoque (status atual: {asset.status})."
                )

            to_employee_id = None
            status_to = (
                data.status_to.value if isinstance(data.status_to, AssetStatus) else data.status_to
            ) or AssetStatus.IN_STOCK.value

        elif movement_type_str == MovementType.TRANSFER.value:
            to_employee_id = data.to_employee_id if data.to_employee_id is not None else asset.employee_id
            if to_employee_id != asset.employee_id and (
                asset.employee_id is None or asset.status != AssetStatus.IN_USE.value
            ):
                raise BusinessRuleException(
                    f"Só é possível transferir um ativo que está em uso com alguém (status atual: {asset.status}).",
                    rule="asset.transfer",
                )
            status_to = (
                data.status_to.value if isinstance(data.status_to, AssetStatus) else data.status_to
            ) or asset.status

        elif movement_type_str == MovementType.MAINTENANCE.value:
            # Preserva a posse se to_employee_id não for informado explicitamente
            to_employee_id = data.to_employee_id if data.to_employee_id is not None else asset.employee_id
            status_to = (
                data.status_to.value if isinstance(data.status_to, AssetStatus) else data.status_to
            ) or AssetStatus.MAINTENANCE.value

        elif movement_type_str == MovementType.DECOMMISSION.value:
            to_employee_id = None
            status_to = AssetStatus.DECOMMISSIONED.value

        elif movement_type_str == MovementType.INITIAL_STOCK.value:
            to_employee_id = None
            status_to = AssetStatus.IN_STOCK.value

        else:
            raise ValidationException(f"Tipo de movimentação inválido: {movement_type_str}")

        ensure_reservation_respected(status_from, from_employee_id, status_to, to_employee_id, movement_type_str)
        if to_employee_id is not None and status_to in WITHOUT_HOLDER:
            raise ValidationException(f"Ativo com status {status_to} não pode possuir colaborador atribuído.")
        if data.condition is not None and movement_type_str != MovementType.RETURN.value:
            raise ValidationException("A condição do equipamento só é registrada na devolução.")

        # Quem já está com o ativo pode mantê-lo (manutenção, transferência de unidade); novo destinatário, não.
        # Reserva não é posse: entregar o que estava reservado para a própria pessoa também conta como receber.
        receives = to_employee_id != from_employee_id or status_from == AssetStatus.RESERVED.value
        if to_employee_id is not None and receives:
            await ensure_can_receive_assets(self.asset_repo.session, to_employee_id)

        # Cria registro de movimentação com auditoria e vínculo de ticket
        movement = AssetMovement(
            asset_id=asset.id,
            movement_type=movement_type_str,
            from_unit_id=from_unit_id,
            to_unit_id=to_unit_id,
            from_employee_id=from_employee_id,
            to_employee_id=to_employee_id,
            status_from=status_from,
            status_to=status_to,
            ticket_id=ticket_id,
            notes=data.notes,
            condition=data.condition.value if data.condition else None,
            author_id=author_id,
        )
        movement = await self.repo.create_movement(movement)

        # Atualiza o ativo atomicamente
        asset.unit_id = to_unit_id
        asset.employee_id = to_employee_id
        asset.status = status_to

        await self.asset_repo.update_asset(asset)

        return movement

    async def reserve_asset(
        self,
        asset_id: uuid.UUID,
        author_id: uuid.UUID,
        employee_id: uuid.UUID | None = None,
        ticket_id: uuid.UUID | None = None,
        notes: str | None = None,
    ) -> AssetMovement:
        data = AssetMovementCreate(
            asset_id=asset_id,
            movement_type=MovementType.RESERVATION,
            to_employee_id=employee_id,
            ticket_id=ticket_id,
            notes=notes or "Reserva de equipamento efetuada.",
        )
        return await self.create_movement(data, author_id)

    async def cancel_reservation(
        self,
        asset_id: uuid.UUID,
        author_id: uuid.UUID,
        notes: str | None = None,
    ) -> AssetMovement:
        data = AssetMovementCreate(
            asset_id=asset_id,
            movement_type=MovementType.RESERVATION_CANCEL,
            notes=notes or "Cancelamento de reserva.",
        )
        return await self.create_movement(data, author_id)

    async def deliver_asset(
        self,
        asset_id: uuid.UUID,
        author_id: uuid.UUID,
        employee_id: uuid.UUID,
        ticket_id: uuid.UUID | None = None,
        notes: str | None = None,
    ) -> AssetMovement:
        data = AssetMovementCreate(
            asset_id=asset_id,
            movement_type=MovementType.ASSIGNMENT,
            to_employee_id=employee_id,
            ticket_id=ticket_id,
            notes=notes or "Entrega efetiva de equipamento ao colaborador.",
        )
        return await self.create_movement(data, author_id)

    async def transfer_asset(
        self,
        asset_id: uuid.UUID,
        author_id: uuid.UUID,
        employee_id: uuid.UUID,
        ticket_id: uuid.UUID | None = None,
        notes: str | None = None,
    ) -> AssetMovement:
        """Passa o equipamento em uso direto para outra pessoa, sem voltar para a TI."""
        asset = await self.asset_repo.get_asset_for_update(asset_id)
        if asset and asset.employee_id == employee_id:
            raise ConflictException("O ativo já está com este colaborador.")
        data = AssetMovementCreate(
            asset_id=asset_id,
            movement_type=MovementType.TRANSFER,
            to_employee_id=employee_id,
            ticket_id=ticket_id,
            notes=notes or "Transferência direta entre colaboradores.",
        )
        return await self.create_movement(data, author_id)

    async def deliver_batch(self, data: BatchDeliveryRequest, author_id: uuid.UUID) -> list[AssetMovement]:
        """Tudo ou nada: a primeira recusa desfaz a operação inteira e diz qual equipamento a causou."""
        movements = []
        for asset_id in sorted(data.asset_ids):  # mesma ordem de travas em qualquer lote
            with self._naming(await self.asset_repo.get_asset_for_update(asset_id)):
                movements.append(
                    await self.deliver_asset(asset_id, author_id, data.employee_id, data.ticket_id, data.notes)
                )
        return movements

    async def return_batch(self, data: BatchReturnRequest, author_id: uuid.UUID) -> list[AssetMovement]:
        """Devolução de vários equipamentos da mesma pessoa. Tudo ou nada."""
        movements = []
        for item in sorted(data.items, key=lambda i: i.asset_id):
            asset = await self.asset_repo.get_asset_for_update(item.asset_id)
            with self._naming(asset):
                if asset and (asset.employee_id != data.employee_id or asset.status != AssetStatus.IN_USE.value):
                    raise ConflictException("O ativo não está mais em uso com este colaborador.")
                movements.append(
                    await self.return_asset(item.asset_id, author_id, data.ticket_id, item.notes, item.condition)
                )
        return movements

    @staticmethod
    @contextmanager
    def _naming(asset: Asset | None) -> Iterator[None]:
        try:
            yield
        except AppException as exc:
            if asset is not None:
                exc.message = f"{asset.tag}: {exc.message}"
            raise

    async def return_asset(
        self,
        asset_id: uuid.UUID,
        author_id: uuid.UUID,
        ticket_id: uuid.UUID | None = None,
        notes: str | None = None,
        condition: ReturnCondition | None = None,
    ) -> AssetMovement:
        data = AssetMovementCreate(
            asset_id=asset_id,
            movement_type=MovementType.RETURN,
            ticket_id=ticket_id,
            notes=notes or "Devolução física do equipamento registrada (aguarda inspeção técnica).",
            condition=condition,
        )
        return await self.create_movement(data, author_id)

    async def inspect_asset(
        self,
        asset_id: uuid.UUID,
        author_id: uuid.UUID,
        approved: bool,
        ticket_id: uuid.UUID | None = None,
        notes: str | None = None,
        send_to_maintenance: bool = False,
    ) -> AssetMovement:
        if approved:
            data = AssetMovementCreate(
                asset_id=asset_id,
                movement_type=MovementType.INSPECTION_RELEASE,
                ticket_id=ticket_id,
                notes=notes or "Conferência técnica aprovada. Equipamento liberado para estoque.",
            )
        elif send_to_maintenance:
            data = AssetMovementCreate(
                asset_id=asset_id,
                movement_type=MovementType.MAINTENANCE,
                ticket_id=ticket_id,
                notes=notes or "Conferência técnica identificou defeitos. Equipamento encaminhado para manutenção.",
            )
        else:
            raise ValidationException("Se a conferência não foi aprovada, informe 'send_to_maintenance=True'.")

        return await self.create_movement(data, author_id)
