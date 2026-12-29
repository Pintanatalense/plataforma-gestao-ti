# ADR-029 — Transferência direta, condição na devolução e movimentação em lote

**Status:** regra de reserva (item 4) aprovada pelo proprietário em 2026-12-27; demais itens implementados em
`feat/movimentacao-de-equipamentos`, aguardando revisão e integração.

## Contexto

- Passar um equipamento de uma pessoa para outra exigia devolver, inspecionar e entregar de novo, ou editar o cadastro do
  ativo, sem registro claro do motivo.
- A devolução não dizia como o equipamento voltou.
- Admissões e desligamentos envolvem vários equipamentos, registrados um a um.
- A rota genérica de movimentação aceitava combinações incoerentes, como transferir para uma pessoa um ativo que continuava
  "em estoque". Também era possível entregar a outra pessoa um ativo reservado.
- O histórico do ativo mostrava "Colaborador" no lugar do nome de quem já tinha sido desligado.

## Decisão

1. **Transferência direta** (`POST /movements/{id}/transfer`): só de ativo em uso com alguém, para outra pessoa não
   desligada. Não passa por estoque nem inspeção. Quem precisa conferir o equipamento usa a devolução.
2. **Condição na devolução:** coluna opcional `asset_movements.condition` (`GOOD`, `DAMAGED`, `INCOMPLETE`). Dano ou falta
   exige descrição. É opcional na API, para não quebrar quem já a usa. A condição é o relato de quem recebeu; a inspeção
   técnica continua sendo a etapa que libera o ativo.
3. **Lotes** (`POST /movements/deliveries` e `/returns`): até 50 ativos de uma pessoa, **tudo ou nada**. A recusa diz qual
   patrimônio a causou. Na devolução, informa-se com quem os ativos deveriam estar; se algum mudou de mãos, nada é gravado.
4. **Coerência:** ativo em estoque, aguardando inspeção ou baixado não tem responsável, em nenhuma movimentação. Ativo
   reservado para alguém só é entregue a essa pessoa. Para mudar o destinatário, cancela-se a reserva e registra-se a nova
   destinação, ficando as duas no histórico. A regra vale para entrega, lote, chamado, movimentação genérica e edição do
   ativo. Reserva sem destinatário (só do chamado) pode ser entregue a qualquer pessoa.
   **A reserva só termina por cancelamento ou por entrega.** Manutenção, devolução, inspeção e baixa de um ativo reservado são
   recusadas até o cancelamento (decisão do proprietário em 2026-12-29, issue #118): reserva não é posse, e essas operações
   criariam uma posse ou uma devolução que não existiu. Pela edição do ativo, o histórico recebe o mesmo nome da rota própria:
   voltar ao estoque é *Cancelamento de reserva*, colocar em uso com a pessoa indicada é *Entrega*, mudar só a unidade é
   *Transferência*.
   **Transporte não é entrega:** levar o equipamento a outra unidade ou obra troca a unidade e mantém o destinatário. Quem
   transporta não vira responsável (pode constar na observação); a entrega é registrada quando a pessoa recebe,
   e uma transferência não a substitui (409).
5. O histórico do ativo traz os nomes gravados no cadastro, inclusive de desligados, e quem registrou.

Tudo usa a permissão existente `assets.movements.write` e o mesmo serviço, com as mesmas travas.

## Alternativas consideradas

- **Lote parcial (grava o que der):** exigiria uma tela de reconciliação e deixaria a dúvida sobre o que foi feito.
- **Dano manda direto para manutenção:** tiraria da inspeção a decisão que hoje é dela.

## Consequências

- **Mudança de comportamento:** entregar a outra pessoa um ativo reservado passa a responder 409, inclusive a partir do
  chamado. Transferir pela rota genérica um ativo que não está em uso passa a responder 400.
- **Mudança de comportamento:** enviar para manutenção, devolver ou baixar um ativo reservado, por movimentação ou edição,
  passa a responder 409 até a reserva ser cancelada.
- O termo de responsabilidade é gerado com o responsável atual: depois de transferir, é preciso gerar e assinar um novo. O
  termo antigo continua anexado ao ativo.
- **Migration:** `c9a0b1c2d3e4f`, só acrescenta a coluna. Voltar apaga as condições registradas; o resto do histórico fica.
