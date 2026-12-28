# ADR-028 — Central do Colaborador: desligamento encerra o acesso local

**Status:** aceito nas entregas abaixo; o que não está descrito como decisão continua em discussão.
- **Entrega 1** (desligamento local seguro): autorizada em 2026-12-25.
- **Entrega 2** (ficha, cadastro ampliado e busca): autorizada em 2026-12-26.
- **Entrega 3** (desligamento operacional): autorizada em 2026-12-26.
**Data:** 2026-12-25
**Numeração:** provisória. O 027 fica preservado até se esclarecer a proposta anterior que o usa.
**Depende de:** ADR-002 (autenticação própria), ADR-016 (versão de sessão), ADR-023 (auditoria imutável).

## Contexto

`Employee` (a pessoa) e `UserAccount` (o login) são registros separados. Desligar o colaborador mudava só o primeiro:

- login novo e sessões abertas continuavam funcionando, nos três caminhos (excluir, desativar e mudar a situação);
- mudar a situação para `DESLIGADO` deixava o cadastro ativo, e o campo aceitava qualquer texto;
- nada ia para a auditoria, e `deactivated_at` nunca era gravado;
- a pessoa desligada ainda podia receber equipamento.

## Decisão (Entrega 1)

**Uma regra só.** `OrganizationService._offboard` e `_reactivate` são os únicos pontos que desligam ou reativam. Excluir,
`is_active=false` e `status=DESLIGADO` levam ao mesmo resultado. A situação aceita apenas `ATIVO`, `AFASTADO` e
`DESLIGADO`; situação e indicador de ativo contraditórios são recusados (422).

**O desligamento, numa transação só:**
1. trava o colaborador e depois a conta;
2. encerra a conta, incrementa `token_version` (derruba as sessões) e invalida links de recuperação de senha abertos;
3. grava a situação, `deleted_at` e `deactivated_at`;
4. audita `identity.user_deactivated` e `employee.offboarded`, na categoria de segurança e sem dados pessoais.

Se qualquer passo falhar, inclusive a auditoria, nada muda. Vínculo, perfis, chamados e equipamentos são preservados.

**Permissões:**

| Situação | Exigido |
|---|---|
| Colaborador com conta (aberta ou já encerrada) | `organization.employees.update` **e** `identity.users.update` |
| Colaborador sem conta | `organization.employees.update` |

Continuam valendo as travas de contas: quem não é administrador não desliga administrador nem quem tem mais permissões,
e o último administrador ativo não pode ser desligado (409). As saídas de administradores são serializadas: duas
simultâneas não deixam o sistema sem nenhum.

**Autodesligamento:** permitido, como já era a desativação da própria conta, exceto para o último administrador.

**Repetição:** não altera datas nem sessões e não audita de novo. Exceção útil: se a pessoa já constava como desligada mas a
conta ficou aberta (caso anterior a esta decisão), a repetição encerra a conta.

**Reativação em dois atos:**
- reativar o cadastro **não** reabre a conta;
- reativar a conta é feito em *Usuários* (`identity.users.update`), só com o cadastro já reativado (senão, 409);
- perfis precisam ser informados no pedido, e `is_admin` também se a conta era administradora (senão, 422);
- permissões críticas são retiradas e precisam ser concedidas de novo;
- o ato gera `identity.user_reactivated`;
- colaborador e conta são travados nessa ordem e a decisão usa o estado relido sob as travas: um desligamento simultâneo
  nunca termina com a conta aberta.

As exigências sobre perfis e críticas valem para **toda** reativação de conta, pois o banco não distingue a conta encerrada
por desligamento da suspensa por outro motivo. Também não se cria conta para colaborador desligado.

**Afastamento:** não altera acessos. **Equipamentos:** desligado não recebe nem reserva (nem o que estava reservado antes
para a própria pessoa); o que já está com a pessoa continua
registrado até a devolução. **Acessos externos** não são tocados.

### Cadastros anteriores

A atualização **não** encerra contas de quem já constava como desligado: fazer isso em lote poderia bloquear um
administrador. Esta consulta, só de leitura, lista os casos (inclusive a situação gravada em minúsculas, de quando o campo
era livre); para cada um, repita o desligamento ou reative o cadastro:

```sql
SELECT e.id AS colaborador, u.id AS conta, u.is_admin
FROM employees e JOIN user_accounts u ON u.employee_id = e.id
WHERE u.is_active AND (upper(trim(e.status)) = 'DESLIGADO' OR NOT e.is_active OR e.deleted_at IS NOT NULL);
```

## Decisão (Entrega 2): ficha individual

**A ficha só consulta.** `app/employee_center` compõe a resposta na hora, a partir dos módulos donos dos dados. Nada é
copiado: a posse atual vem do ativo; os períodos de posse, das movimentações. Reserva não é posse. Posse anterior ao
histórico aparece "sem registro", sem data inventada.

**Cadastro.** Seis campos opcionais em `employees`: e-mail corporativo, ramal, local de trabalho, tipo de vínculo, admissão
e fim previsto. O e-mail corporativo é **independente do login**: mudar um não muda o outro, e a migration não copia nada. Ele
pode se repetir (caixas compartilhadas). O fim previsto é informativo e não desliga ninguém. Ciclo de gestores é recusado,
inclusive quando duas alterações simultâneas o fechariam juntas (trocas de gestor são feitas uma por vez).

**Quem vê o quê:**

| Parte | Permissão |
|---|---|
| Cadastro, gestor e lista | `organization.employees.read` |
| Equipamentos e movimentações | a anterior **e** `assets.read` |
| Conta de acesso (login e situação) | a anterior **e** `identity.users.read` |
| Chamados | só os que a pessoa já poderia abrir no Service Desk; os outros não aparecem nem no total |

A busca segue a mesma regra: procurar por patrimônio, série ou login só encontra algo para quem vê esses dados.

**Auditoria:** `employee.updated` guarda os nomes dos campos alterados, nunca os valores.

Ficam fora: observações livres (risco de dado sensível sem regra de visibilidade), foto, documentos pessoais e a visão da
própria pessoa sobre a sua ficha.

## Decisão (Entrega 3): desligamento operacional

**Um processo por saída.** `offboarding_processes` guarda colaborador, data prevista, responsável, abertura e encerramento;
`offboarding_tasks`, o checklist. Há no máximo um processo aberto por colaborador, garantido também por índice no banco.

**Abrir não desliga ninguém.** A data prevista é só organização. Desligar é um botão à parte, que chama a regra da
Entrega 1 e exige as permissões dela **além** da permissão do processo.

**O que o sistema sabe, ele confere sozinho.** Colaborador desligado, conta encerrada e equipamentos (com a pessoa ou
reservados) são lidos na hora e ninguém os marca à mão. As tarefas são só o que está fora do sistema: e-mail, acessos
externos, licenças, arquivos e acessórios. Dispensar uma tarefa exige justificativa.

**Concluir exige zero pendência.** Senão, a resposta é 409 com a lista do que falta. Encerrado, o processo não muda mais.
Cancelar exige motivo e não reativa cadastro nem conta.

**Confidencialidade:**

- Permissão própria, `organization.offboarding.manage`. No catálogo, só o perfil *Administrador* a recebe; incluir em outro
  perfil é decisão de quem administra. Editar colaboradores ou ler a auditoria não dá acesso.
- Ninguém vê o próprio processo: para a pessoa, ele não existe (404).
- Só pode ser responsável quem tem essa permissão, porque ser responsável revela quem está saindo.
- A auditoria (`offboarding.*`, categoria segurança) leva só identificadores do processo e da tarefa, sem nome, motivo ou
  observação. O histórico legível fica na tela do processo. O evento `employee.offboarded`, da Entrega 1, segue igual.
- O motivo do desligamento não é pedido nem guardado. Nenhuma notificação é enviada.

Ficam fora: abertura automática pelo RH, desligamento agendado, modelos de checklist por cargo e integração com e-mail/AD.

## Alternativas consideradas

- **Usar um chamado com chamados vinculados (ADR-026) como processo:** reaproveitaria telas, mas o chamado é visível a
  solicitante, setor e gestores, e o encerramento não conheceria a posse de equipamentos.
- **Gravar os equipamentos pendentes no processo:** viraria uma segunda fonte de posse, sujeita a divergir.

- **Tabela com o resumo da ficha:** consulta mais rápida, mas criaria divergência de posse. Reavaliar só com medição.

- **Consultar o colaborador em cada login e requisição:** fecharia também os casos antigos, mas poderia bloquear de surpresa
  um administrador vinculado a um cadastro desligado, sem registro. Descartada.
- **Evento assíncrono para encerrar a conta:** abriria uma janela com a pessoa desligada e o acesso aberto. Descartada.
- **Apagar os perfis no desligamento:** perderia o histórico do que a pessoa acessava. Descartada.

## Consequências

- Quem cuida só de colaboradores passa a receber 403 ao desligar alguém com conta.
- Clientes da API que gravavam situação livre ou reativavam conta só com `is_active` precisam se ajustar.
- A Entrega 1 não tem migration; a Entrega 2 só acrescenta colunas opcionais (`a7e8f9a0b1c2d`); a
  Entrega 3 só acrescenta duas tabelas (`b8f9a0b1c2d3e`).
- **Rollback:** reverter o PR. Desfazer a migration da Entrega 2 apaga o que foi preenchido nos campos novos; a da
  Entrega 3 apaga os processos (a auditoria permanece). Contas encerradas continuam encerradas e podem ser reabertas em *Usuários*.

## Direcionamento das próximas entregas (não autorizado para implementação)

- Contas externas, acessos e licenças: cadastro manual, **antes** da CMDB (ver abaixo).
- Fora do escopo inicial: custos (DEC-010 mantida), telefonia, PDFs versionados, painel gerencial e perfis por cargo.
- Etapa própria: sigilo do desligamento, visibilidade por perfil e retenção de evidências.
- Evolução futura: suspensão temporária de acesso configurável por tipo de afastamento.

### Proposta de alteração do Plano de Evolução (não efetivada)

O [plano](../plans/plano-evolucao.md) adia a *Gestão de acessos (sem senhas)* para depois da CMDB e fixa a ordem PoC → SLA →
CMDB (A5). A proposta é antecipar só o **registro manual** de contas externas, acessos e licenças.

| Impacto | Avaliação |
|---|---|
| Prazo | adia o início da CMDB pelo tempo da entrega, ainda não estimado |
| Retrabalho | o serviço cadastrado à mão terá de ser ligado ao item de configuração quando a CMDB existir |
| Sobreposição | o catálogo de serviços não pode virar uma CMDB paralela; precisa ser compatível com o ADR-020, reservado |
| Qualidade | registro manual envelhece; exige responsável e revisão periódica |
| Ganho | saber o que encerrar no desligamento sem esperar as integrações |

O plano só muda depois de aprovação específica.
