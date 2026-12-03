#!/usr/bin/env bash
#
# seed-db.sh — Aplica o seed de demonstração (seeds/demo-2026-1/seed.sql) no
# PostgreSQL de staging ou production.
#
# Uso:
#   ./scripts/seed-db.sh <staging|production> [--dry-run]
#
#   --dry-run  executa o seed inteiro, com pré e pós-checagens, dentro de uma
#              transação que termina em ROLLBACK: mostra o que seria inserido
#              e não grava nada. Não faz backup (nada é alterado).
#
# Fluxo:
#   1. confere que o container gini-<env>-db está healthy e que o backend
#      gini-<env>-backend também está healthy (o Flyway do backend precisa ter
#      aplicado as migrations até a 1.0.9);
#   2. roda scripts/backup-db.sh <env> — se o backup falhar, o seed não roda;
#   3. aplica o seed.sql via `docker exec -i ... psql -v ON_ERROR_STOP=1`
#      (uma transação; qualquer erro desfaz tudo);
#   4. imprime as contagens por tabela.
#
# O seed é idempotente: rodar de novo não duplica nada. Ele NÃO roda em dev.
# Detalhes: seeds/demo-2026-1/README.md e docs/runbook.md (Seed de demonstração).
#
# Variáveis de ambiente opcionais:
#   GINI_ROOT  padrão /opt/gini
#
set -euo pipefail

GINI_ROOT="${GINI_ROOT:-/opt/gini}"
AMBIENTES_VALIDOS=(staging production)
RAIZ_REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARQUIVO_SEED="${RAIZ_REPO}/seeds/demo-2026-1/seed.sql"
VERSAO_FLYWAY_MINIMA="1.0.9"

log()   { printf '\033[0;34m[INFO ]\033[0m %s\n' "$*"; }
ok()    { printf '\033[0;32m[ OK  ]\033[0m %s\n' "$*"; }
aviso() { printf '\033[0;33m[AVISO]\033[0m %s\n' "$*"; }
erro()  { printf '\033[0;31m[ERRO ]\033[0m %s\n' "$*" >&2; }
morrer() { erro "$1"; exit 1; }

# --------------------------------------------------------------------------- #
# Lê uma única variável de um arquivo no formato KEY=VALUE.
# Preferimos isso a `source`: o .env não é código e não deve ser executado.
# Uso: ler_variavel_env <arquivo> <CHAVE>
# --------------------------------------------------------------------------- #
ler_variavel_env() {
  local arquivo="$1" chave="$2" valor
  valor="$(grep -E "^[[:space:]]*${chave}=" "${arquivo}" | tail -n1 | cut -d= -f2-)" || true
  # Remove espaços nas pontas e aspas simples/duplas envolventes.
  valor="${valor#"${valor%%[![:space:]]*}"}"
  valor="${valor%"${valor##*[![:space:]]}"}"
  valor="${valor%\"}"; valor="${valor#\"}"
  valor="${valor%\'}"; valor="${valor#\'}"
  printf '%s' "${valor}"
}

# Estado do healthcheck de um container: healthy, unhealthy, starting,
# sem-healthcheck ou ausente.
saude_container() {
  docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}sem-healthcheck{{end}}' "$1" \
    2>/dev/null || printf 'ausente'
}

# --------------------------------------------------------------------------- #
# Argumentos e validações
# --------------------------------------------------------------------------- #
ENV_NAME=""
DRY_RUN=0
for argumento in "$@"; do
  case "${argumento}" in
    --dry-run) DRY_RUN=1 ;;
    -*) morrer "Opção desconhecida: '${argumento}'. Uso: $0 <staging|production> [--dry-run]" ;;
    *)
      [[ -z "${ENV_NAME}" ]] || morrer "Informe um único ambiente. Uso: $0 <staging|production> [--dry-run]"
      ENV_NAME="${argumento}"
      ;;
  esac
done

[[ -n "${ENV_NAME}" ]] || morrer "Informe o ambiente: $0 <staging|production> [--dry-run]"

if [[ "${ENV_NAME}" == "dev" ]]; then
  morrer "O seed de demonstração não roda em dev (só staging e production)."
fi
if ! printf '%s\n' "${AMBIENTES_VALIDOS[@]}" | grep -qx -- "${ENV_NAME}"; then
  morrer "Ambiente inválido: '${ENV_NAME}'. Use um de: ${AMBIENTES_VALIDOS[*]}"
fi

DIRETORIO_AMBIENTE="${GINI_ROOT}/${ENV_NAME}"
ARQUIVO_ENV="${DIRETORIO_AMBIENTE}/.env"
CONTAINER_DB="gini-${ENV_NAME}-db"
CONTAINER_BACKEND="gini-${ENV_NAME}-backend"

[[ -f "${ARQUIVO_ENV}" ]] || morrer "${ARQUIVO_ENV} não encontrado. Veja docs/runbook.md."
[[ -f "${ARQUIVO_SEED}" ]] || morrer "${ARQUIVO_SEED} não encontrado."
command -v docker >/dev/null || morrer "docker não encontrado no PATH."

POSTGRES_USER="$(ler_variavel_env "${ARQUIVO_ENV}" POSTGRES_USER)"
POSTGRES_DB="$(ler_variavel_env "${ARQUIVO_ENV}" POSTGRES_DB)"
[[ -n "${POSTGRES_USER}" ]] || morrer "POSTGRES_USER ausente em ${ARQUIVO_ENV}."
[[ -n "${POSTGRES_DB}"   ]] || morrer "POSTGRES_DB ausente em ${ARQUIVO_ENV}."

# psql dentro do container do banco: o host não precisa ter cliente do
# PostgreSQL, e a versão do psql é a mesma do servidor.
# -X: ignora ~/.psqlrc do container; ON_ERROR_STOP: primeiro erro encerra.
psql_ambiente() {
  docker exec -i "${CONTAINER_DB}" \
    psql -X -v ON_ERROR_STOP=1 -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" "$@"
}

if [[ "${DRY_RUN}" -eq 1 ]]; then
  log "Modo --dry-run: o seed roda inteiro e termina em ROLLBACK."
fi

# --------------------------------------------------------------------------- #
# 1. Banco e backend de pé (o Flyway roda no startup do backend)
# --------------------------------------------------------------------------- #
log "Verificando o container ${CONTAINER_DB}..."
ESTADO_DB="$(saude_container "${CONTAINER_DB}")"
[[ "${ESTADO_DB}" == "healthy" ]] \
  || morrer "${CONTAINER_DB} não está healthy (estado: ${ESTADO_DB}). Suba o ambiente antes do seed."
ok "${CONTAINER_DB} healthy"

log "Verificando o container ${CONTAINER_BACKEND}..."
ESTADO_BACKEND="$(saude_container "${CONTAINER_BACKEND}")"
[[ "${ESTADO_BACKEND}" == "healthy" ]] \
  || morrer "${CONTAINER_BACKEND} não está healthy (estado: ${ESTADO_BACKEND}). O backend precisa ter subido para o Flyway aplicar as migrations."
ok "${CONTAINER_BACKEND} healthy"

log "Conferindo a migration ${VERSAO_FLYWAY_MINIMA} em flyway_schema_history..."
MIGRATION_OK="$(psql_ambiente -At -c \
  "SELECT count(*) FROM flyway_schema_history WHERE version = '${VERSAO_FLYWAY_MINIMA}' AND success" 2>/dev/null)" \
  || MIGRATION_OK=""
[[ "${MIGRATION_OK}" == "1" ]] \
  || morrer "a migration ${VERSAO_FLYWAY_MINIMA} não está aplicada em ${POSTGRES_DB}. Confira o deploy do backend."
ok "schema na versão ${VERSAO_FLYWAY_MINIMA} ou posterior"

# --------------------------------------------------------------------------- #
# 2. Backup (só quando o seed vai gravar)
# --------------------------------------------------------------------------- #
if [[ "${DRY_RUN}" -eq 1 ]]; then
  log "Backup dispensado no --dry-run (a transação termina em ROLLBACK)."
else
  log "Gerando backup antes do seed (scripts/backup-db.sh ${ENV_NAME})..."
  if ! GINI_ROOT="${GINI_ROOT}" "${RAIZ_REPO}/scripts/backup-db.sh" "${ENV_NAME}"; then
    morrer "o backup falhou; seed abortado sem alterar o banco."
  fi
  ok "backup concluído"
fi

# --------------------------------------------------------------------------- #
# 3. Seed
# --------------------------------------------------------------------------- #
log "Aplicando ${ARQUIVO_SEED#"${RAIZ_REPO}/"} em ${POSTGRES_DB}..."
ARGS_SEED=()
[[ "${DRY_RUN}" -eq 1 ]] && ARGS_SEED=(-v seed_dry_run=1)
if ! psql_ambiente "${ARGS_SEED[@]+"${ARGS_SEED[@]}"}" < "${ARQUIVO_SEED}"; then
  morrer "o seed falhou e a transação foi desfeita; o banco não foi alterado. Leia a mensagem acima."
fi

if [[ "${DRY_RUN}" -eq 1 ]]; then
  ok "dry-run concluído: nada foi gravado."
else
  ok "seed aplicado"
fi

# --------------------------------------------------------------------------- #
# 4. Contagens por tabela (estado atual do banco, depois do COMMIT/ROLLBACK)
# --------------------------------------------------------------------------- #
log "Contagens por tabela em ${POSTGRES_DB}:"
psql_ambiente -P footer=off <<'SQL'
SELECT tabela, registros FROM (
              SELECT  1 AS o, 'curso' AS tabela, count(*) AS registros FROM curso
    UNION ALL SELECT  2, 'tipo_sala', count(*) FROM tipo_sala
    UNION ALL SELECT  3, 'sala', count(*) FROM sala
    UNION ALL SELECT  4, 'tipo_recurso', count(*) FROM tipo_recurso
    UNION ALL SELECT  5, 'recurso', count(*) FROM recurso
    UNION ALL SELECT  6, 'recurso_sala', count(*) FROM recurso_sala
    UNION ALL SELECT  7, 'bloco_horario', count(*) FROM bloco_horario
    UNION ALL SELECT  8, 'professor', count(*) FROM professor
    UNION ALL SELECT  9, 'disciplina', count(*) FROM disciplina
    UNION ALL SELECT 10, 'professor_disciplina', count(*) FROM professor_disciplina
    UNION ALL SELECT 11, 'disponibilidade_professor', count(*) FROM disponibilidade_professor
    UNION ALL SELECT 12, 'turma', count(*) FROM turma
    UNION ALL SELECT 13, 'periodo_atividade_quadro', count(*) FROM periodo_atividade_quadro
    UNION ALL SELECT 14, 'quadro_horario', count(*) FROM quadro_horario
    UNION ALL SELECT 15, 'alocacao', count(*) FROM alocacao
    UNION ALL SELECT 16, 'historico_versao_alocacao', count(*) FROM historico_versao_alocacao
    UNION ALL SELECT 17, 'usuario', count(*) FROM usuario
) t ORDER BY o;
SQL

printf '\n'
if [[ "${DRY_RUN}" -eq 1 ]]; then
  ok "Dry-run do seed em '${ENV_NAME}' concluído. Rode sem --dry-run para gravar."
else
  ok "Seed de demonstração aplicado em '${ENV_NAME}'. Coordenadores: seeds/demo-2026-1/dados/coordenadores.csv (senha 12345678)."
fi
