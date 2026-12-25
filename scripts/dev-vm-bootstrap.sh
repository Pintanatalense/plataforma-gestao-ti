#!/usr/bin/env bash
# =============================================================================
# Prepara uma VM de DESENVOLVIMENTO (Debian com Docker já instalado) e sobe a pilha. Pode ser repetido.
# Passo a passo e decisões: docs/runbooks/vm-desenvolvimento.md. NÃO use em produção.
#
# Uso (como usuário comum, na VM):
#   scripts/dev-vm-bootstrap.sh                       # confere acesso ao Docker, gera o .env e sobe a pilha
#   scripts/dev-vm-bootstrap.sh --port 8080           # outra porta HTTP (padrão 80)
#   scripts/dev-vm-bootstrap.sh --add-docker-group    # põe o usuário no grupo docker (pede a senha do sudo).
#                                                     # ATENÇÃO: o grupo docker equivale a root na VM
#   scripts/dev-vm-bootstrap.sh --check               # só confere os requisitos; não altera nada
#
# Não faz: instalar pacotes no host, criar o administrador (assistente no navegador), apagar volumes, publicar
# código. Um .env existente é mantido; só entram as chaves que faltarem. Nenhum segredo é impresso.
# =============================================================================
set -euo pipefail

cd "$(dirname "$0")/.."
SELF="scripts/dev-vm-bootstrap.sh"
DEV_COMPOSE_FILE="docker-compose.yml:docker-compose.dev.yml"

port=""
check_only=0
add_group=0
args=("$@")

say()  { printf '==> %s\n' "$*"; }
fail() { printf 'ERRO: %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --port) port="${2:-}"; [[ "$port" =~ ^[0-9]+$ ]] || fail "--port precisa de um número."; shift ;;
    --check) check_only=1 ;;
    --add-docker-group) add_group=1 ;;
    -h|--help) sed -n '2,/^# ====.*$/{/^# ====/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;;
    *) echo "Opção desconhecida: $1 (use --help)" >&2; exit 2 ;;
  esac
  shift
done

[ "$(id -u)" -ne 0 ] || fail "Rode como usuário comum, não como root (os arquivos do clone ficariam do root)."
command -v docker >/dev/null || fail "Docker não encontrado. Instale antes (docs/runbooks/vm-desenvolvimento.md, seção 2)."

# --- 1. Acesso ao Docker sem sudo --------------------------------------------------------------------
user="$(id -un)"
in_group_db() { id -nG "$user" | tr ' ' '\n' | grep -qx docker; }

if ! docker info >/dev/null 2>&1; then
  if ! in_group_db && [ "$add_group" -eq 1 ] && [ "$check_only" -eq 0 ]; then
    say "Colocando '$user' no grupo docker (equivale a root nesta VM)..."
    sudo usermod -aG docker "$user"
  fi
  if in_group_db && [ -z "${DEV_VM_REEXEC:-}" ]; then
    # O grupo só vale em um novo login; o sg abre um shell que já o tem.
    say "O grupo docker ainda não vale nesta sessão: continuando com 'sg docker'."
    export DEV_VM_REEXEC=1
    exec sg docker -c "$(printf '%q ' bash "$SELF" "${args[@]}")"
  fi
  fail "Sem acesso ao Docker. Confira 'systemctl status docker'; se for permissão, rode de novo com --add-docker-group."
fi

# --- 2. Requisitos ------------------------------------------------------------------------------------
# python3 e git são usados no host pelo ci-local e pelo teste de fumaça (o Debian 13 costuma trazer o python3).
for tool in git python3; do command -v "$tool" >/dev/null || fail "$tool não encontrado no host."; done
port_args=()
[ -z "$port" ] || port_args=(--port "$port")
bash scripts/install.sh --check "${port_args[@]}"
[ "$check_only" -eq 0 ] || exit 0

# --- 3. .env de desenvolvimento -----------------------------------------------------------------------
bash scripts/install.sh --env-only "${port_args[@]}"
if ! grep -q '^COMPOSE_FILE=' .env; then
  # Com isto, "docker compose ..." e os alvos do make já usam a sobreposição de desenvolvimento.
  printf 'COMPOSE_PATH_SEPARATOR=:\nCOMPOSE_FILE=%s\n' "$DEV_COMPOSE_FILE" >> .env
  say "COMPOSE_FILE de desenvolvimento gravado no .env."
elif ! grep -qx "COMPOSE_FILE=$DEV_COMPOSE_FILE" .env; then
  say "Aviso: o .env já define outro COMPOSE_FILE; mantido como está."
fi

# --- 4. Pilha -----------------------------------------------------------------------------------------
say "Construindo e subindo a pilha (a primeira vez demora alguns minutos)..."
docker compose up -d --build --wait --wait-timeout 240 \
  || fail "A pilha não ficou saudável. Veja: docker compose ps -a && docker compose logs --tail=80"

http_port="$(sed -n 's/^HTTP_PORT=//p' .env | tail -n1)"
base="http://localhost:${http_port:-80}"
health=""
for _ in $(seq 1 30); do
  health="$(curl -fsS "$base/api/v1/health" 2>/dev/null || true)"
  if grep -q '"status":"healthy"' <<< "$health" && grep -q '"worker":"healthy"' <<< "$health" \
     && grep -q '"scheduler":"healthy"' <<< "$health"; then
    say "Pronto: API, banco, worker e agenda saudáveis em $base (na rede: http://IP_DA_VM:${http_port:-80})."
    say "Primeiro acesso: abra o endereço e escolha 'Modelo de exemplo' (dados fictícios)."
    exit 0
  fi
  sleep 2
done
fail "A API não informou todos os componentes saudáveis. Última resposta: ${health:-<nenhuma>}"
