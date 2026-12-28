/** Rótulos em português da situação e das movimentações de equipamentos. */
export const ASSET_STATUS_LABELS: Record<string, string> = {
  IN_STOCK: 'Em estoque',
  RESERVED: 'Reservado',
  IN_USE: 'Em uso',
  PENDING_INSPECTION: 'Aguardando inspeção',
  MAINTENANCE: 'Em manutenção',
  DECOMMISSIONED: 'Baixado'
};

export const MOVEMENT_LABELS: Record<string, string> = {
  INITIAL_STOCK: 'Cadastro em estoque',
  RESERVATION: 'Reserva',
  RESERVATION_CANCEL: 'Reserva cancelada',
  ASSIGNMENT: 'Entrega',
  RETURN: 'Devolução',
  INSPECTION_RELEASE: 'Liberação para estoque',
  TRANSFER: 'Transferência',
  MAINTENANCE: 'Manutenção',
  DECOMMISSION: 'Baixa'
};

/** Como o equipamento voltou (só em devoluções). */
export const CONDITION_LABELS: Record<string, string> = {
  GOOD: 'Em bom estado',
  DAMAGED: 'Com dano',
  INCOMPLETE: 'Incompleto'
};

export const TICKET_STATUS_LABELS: Record<string, string> = {
  OPENED: 'Aberto',
  IN_PROGRESS: 'Em atendimento',
  PENDING: 'Pendente',
  RESOLVED: 'Resolvido',
  CLOSED: 'Encerrado',
  CANCELED: 'Cancelado'
};
