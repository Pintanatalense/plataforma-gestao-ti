# Runbook: VM de desenvolvimento (Debian 13 + Docker + Claude Code + pilha)

Prepara uma VM isolada para desenvolver e validar o sistema com dados fictícios. **Não serve para produção**: nela a
porta HTTP fica sem TLS e o usuário de trabalho tem acesso equivalente a root.

Troque as variáveis pelos valores do seu ambiente; não grave os valores reais neste documento.

| Variável | Significado |
|---|---|
| `$VM_USER` | usuário comum da VM, com `sudo` |
| `$VM_IP` | endereço da VM na rede interna |
| `$REPO_URL` | endereço do repositório |
| `$HTTP_PORT` | porta HTTP publicada (padrão 80) |

## 1. Referência validada

| Item | Valor |
|---|---|
| Sistema | Debian 13 (trixie), x86_64 |
| Recursos | 4 vCPUs, 8 GB de RAM, disco de 42 GB |
| Docker | Engine 29.10, Compose 5.8, Buildx 0.39 (repositório oficial da Docker, pacotes `trixie`) |
| No host | `git`, `curl`, `openssl`, `python3` (já vinham na VM) |

Node, pip, uv, `build-essential` e `shellcheck` **não** são instalados no host: rodam em contêiner. O `python3` do
sistema é usado só pelo teste de fumaça (biblioteca padrão, sem pacotes).

## 2. Docker e Claude Code

Na VM de referência os dois já estavam instalados; os comandos abaixo são os oficiais e **não foram reexecutados** ao
escrever este runbook.

- **Docker:** siga <https://docs.docker.com/engine/install/debian/> (pacotes `docker-ce`, `docker-ce-cli`,
  `containerd.io`, `docker-buildx-plugin`, `docker-compose-plugin`). O serviço deve iniciar com a VM:
  `sudo systemctl enable --now docker`.
- **Rotação de logs:** a VM usa este `/etc/docker/daemon.json`, para os logs não encherem o disco:

  ```json
  {
    "log-driver": "local",
    "log-opts": { "max-size": "10m", "max-file": "3", "compress": "true" }
  }
  ```

- **Claude Code:** instalador nativo, na conta `$VM_USER`, sem Node: <https://code.claude.com/docs/en/setup>.
  O executável fica em `~/.local/bin`, que precisa estar no `PATH`.

## 3. Acesso ao Docker sem `sudo`

`scripts/ci-local.sh` e os scripts que ele chama usam `docker` direto. Um agente também não tem terminal para digitar a
senha do `sudo`. A solução, a mesma que o `scripts/install.sh` aplica quando instala o Docker, é o grupo `docker`:

```bash
sudo usermod -aG docker "$VM_USER"
```

> **Decisão de segurança.** O grupo `docker` equivale a root na VM, sem senha, para a conta e para qualquer agente que
> rode nela. Só é aceitável em VM isolada e sem dados reais, e quem decide é o responsável pela VM. Para desfazer:
> `sudo gpasswd -d "$VM_USER" docker`.

O grupo só vale em um novo login. Numa sessão já aberta, use `sg docker -c '<comando>'`.

Uma regra `NOPASSWD` no `sudoers` para o `docker` foi descartada: o risco é o mesmo e o `sudo` remove as variáveis de
ambiente (`COMPOSE_*`, `SMOKE_*`) de que o teste de fumaça depende.

## 4. Clone e pilha

```bash
git clone "$REPO_URL" plataforma-gestao-ti && cd plataforma-gestao-ti
scripts/dev-vm-bootstrap.sh                       # ou: --port "$HTTP_PORT"
```

O script pode ser repetido. Ele confere o acesso ao Docker (`--add-docker-group` executa a seção 3), roda
`install.sh --check` e `--env-only`, grava `COMPOSE_FILE=docker-compose.yml:docker-compose.dev.yml` no `.env`, sobe a
pilha e espera API, banco, worker e agenda ficarem saudáveis. Mantém um `.env` existente e não imprime segredos.

Com o `COMPOSE_FILE` no `.env`, `docker compose …` e os alvos do `make` já usam a sobreposição de desenvolvimento:

| Serviço | Acesso |
|---|---|
| Nginx (sistema) | `http://$VM_IP:$HTTP_PORT`, em todas as interfaces |
| API (documentação em `/api/v1/docs`) | `127.0.0.1:8000`, só na VM |
| PostgreSQL | `127.0.0.1:5432`, só na VM |

As portas publicadas pelo Docker **não passam pelas regras do `ufw`**: limite o acesso na rede ou no hipervisor.

**Integrações externas desligadas:** nenhum canal (e-mail, WhatsApp, Telegram, Slack) vem configurado, e a Evolution só
sobe com o perfil `whatsapp`. Não cadastre credenciais reais nesta VM.

## 5. Primeiro acesso

Abra `http://$VM_IP:$HTTP_PORT` e escolha **Modelo de exemplo** (dados fictícios). Se guardar a senha do administrador
de desenvolvimento na VM, use um arquivo `.env.*` na raiz do clone (ignorado pelo Git) com permissão `600`.

## 6. Verificação

```bash
docker compose ps -a                                   # db-init "Exited (0)"; os demais "healthy"
curl -s "http://$VM_IP:$HTTP_PORT/api/v1/health"       # status, database, worker e scheduler "healthy"
docker compose exec -T backend alembic current         # termina com "(head)"
docker compose down && docker compose up -d --wait     # recria os contêineres; os dados devem continuar
```

`docker compose down` mantém os volumes. **`down -v` apaga banco, anexos e backups.**

A API de login (`POST /api/v1/identity/login`) recebe formulário (`username`, `password`), não JSON.

## 7. Portão (`ci-local`)

```bash
bash scripts/ci-local.sh          # áreas alteradas
bash scripts/ci-local.sh --all    # tudo
```

As dependências são baixadas em contêineres e ficam em volumes de cache. O portão usa projetos Compose próprios
(`gti-ci-local`, `gti-smoke`) e não toca na pilha de desenvolvimento, que pode continuar no ar.

Não rode duas instâncias no mesmo clone: elas dividem o projeto Compose e o resumo em `.ci-local/`, e a primeira a
terminar derruba os contêineres da outra. Para rodar partes em paralelo, use um clone por parte, cada um com seu
`COMPOSE_PROJECT_NAME`.

## 8. Disco

```bash
docker system df
docker image prune -f        # imagens sem nome
docker builder prune -f      # cache de build não usado; o próximo build demora mais
```

Não use `docker system prune --volumes`: pode apagar os dados de desenvolvimento.
