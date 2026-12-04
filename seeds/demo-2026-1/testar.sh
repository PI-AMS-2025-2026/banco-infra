#!/usr/bin/env bash
#
# testar.sh — Teste local do seed de demonstração, com Docker. Não toca em
# nenhum ambiente real: sobe um PostgreSQL descartável e apaga tudo no fim.
#
# Uso (na raiz do repositório):
#   bash seeds/demo-2026-1/testar.sh
#
# O que é testado:
#    1. validar_dados.py: 0 violações nos CSVs, e testes de mutação (os CSVs
#       alterados numa cópia temporária PRECISAM ser reprovados);
#    2. gerar_seed.py --verificar: seed.sql versionado = o que os CSVs geram;
#    3. postgres:17-alpine descartável + migrations da branch dev do backend
#       aplicadas pela imagem oficial flyway/flyway (flyway_schema_history real);
#    4. seed-db.sh: recusa dev, recusa backend fora do ar e faz --dry-run
#       num ambiente simulado (sem gravar nada);
#    5. seed.sql aplicado duas vezes: contagens idênticas e só "INSERT 0 0"
#       na segunda;
#    6. seed-db.sh staging de verdade (backup + seed) no ambiente simulado;
#       com o backup quebrado, o seed não roda;
#    7. consultas de verificação: zero conflitos de sala/professor/turma por
#       sobreposição de horário, todas as alocações com disponibilidade, um
#       único quadro ATIVO por turma/período, senha BCrypt válida, admin intacto,
#       disciplinas com cor da paleta do sistema;
#    8. pré-checagens: banco sem Flyway, conflito com alocação de outra origem
#       e quadro de outra versão ATIVO abortam o seed sem gravar nada.
#
# Variáveis opcionais:
#   BACKEND_DIR     clone do backend-java   (padrão: ../backend-java ao lado deste repo)
#   BACKEND_REF     ref das migrations      (padrão: origin/dev)
#   MIGRATIONS_DIR  usa este diretório de migrations em vez de BACKEND_DIR/BACKEND_REF
#   FRONTEND_DIR    clone do frontend-nextjs (padrão: ../frontend-nextjs ao lado deste repo);
#                   se existir, confere que a paleta de cores do seed é a do frontend
#   FRONTEND_REF    ref da paleta           (padrão: origin/dev)
#   POSTGRES_IMAGE  padrão postgres:17-alpine
#   FLYWAY_IMAGE    padrão flyway/flyway:11
#
# Sai com 0 se todos os casos passarem.
set -euo pipefail

DIRETORIO_SEED="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RAIZ_REPO="$(cd "${DIRETORIO_SEED}/../.." && pwd)"
BACKEND_DIR="${BACKEND_DIR:-${RAIZ_REPO}/../backend-java}"
BACKEND_REF="${BACKEND_REF:-origin/dev}"
FRONTEND_DIR="${FRONTEND_DIR:-${RAIZ_REPO}/../frontend-nextjs}"
FRONTEND_REF="${FRONTEND_REF:-origin/dev}"
POSTGRES_IMAGE="${POSTGRES_IMAGE:-postgres:17-alpine}"
FLYWAY_IMAGE="${FLYWAY_IMAGE:-flyway/flyway:11}"
ARQUIVO_SEED="${DIRETORIO_SEED}/seed.sql"

FALHAS=0
TOTAL=0
TMP="$(mktemp -d "${TMPDIR:-/tmp}/gini-seed-teste.XXXXXX")"
CONTAINER_PG="gini-seed-teste-$$"

limpar() {
  docker rm -f "${CONTAINER_PG}" >/dev/null 2>&1 || true
  rm -rf "${TMP}"
}
trap limpar EXIT

secao() { printf '\n== %s\n' "$*"; }

conferir() {
  local descricao="$1" esperado="$2" obtido="$3"
  TOTAL=$((TOTAL + 1))
  if [[ "${obtido}" == "${esperado}" ]]; then
    printf '  ok    %s\n' "${descricao}"
  else
    printf '  FALHA %s\n        esperado: %s\n        obtido:   %s\n' \
      "${descricao}" "${esperado}" "${obtido}"
    FALHAS=$((FALHAS + 1))
  fi
}

# Confere que um arquivo de saída contém um trecho (grep -F).
conferir_contem() {
  local descricao="$1" arquivo="$2" trecho="$3"
  if grep -qF -- "${trecho}" "${arquivo}"; then
    conferir "${descricao}" "contém" "contém"
  else
    conferir "${descricao}" "contém '${trecho}'" "não contém (saída em ${arquivo##*/}):"
    sed 's/^/        | /' "${arquivo}" | tail -n 15
  fi
}

psql_teste() {
  docker exec -i "${CONTAINER_PG}" psql -X -v ON_ERROR_STOP=1 -U gini -d gini "$@"
}
sql_valor() { psql_teste -At -c "$1"; }

contagens() {
  sql_valor "SELECT concat_ws(' ',
    'curso=' || (SELECT count(*) FROM curso), 'tipo_sala=' || (SELECT count(*) FROM tipo_sala),
    'sala=' || (SELECT count(*) FROM sala), 'tipo_recurso=' || (SELECT count(*) FROM tipo_recurso),
    'recurso=' || (SELECT count(*) FROM recurso), 'recurso_sala=' || (SELECT count(*) FROM recurso_sala),
    'bloco=' || (SELECT count(*) FROM bloco_horario), 'professor=' || (SELECT count(*) FROM professor),
    'disciplina=' || (SELECT count(*) FROM disciplina), 'prof_disc=' || (SELECT count(*) FROM professor_disciplina),
    'disponib=' || (SELECT count(*) FROM disponibilidade_professor), 'turma=' || (SELECT count(*) FROM turma),
    'periodo=' || (SELECT count(*) FROM periodo_atividade_quadro), 'quadro=' || (SELECT count(*) FROM quadro_horario),
    'alocacao=' || (SELECT count(*) FROM alocacao), 'historico=' || (SELECT count(*) FROM historico_versao_alocacao),
    'usuario=' || (SELECT count(*) FROM usuario))"
}

command -v docker >/dev/null || { echo "docker não encontrado"; exit 1; }
command -v python3 >/dev/null || { echo "python3 não encontrado"; exit 1; }
docker info >/dev/null 2>&1 || { echo "o daemon do Docker não está rodando"; exit 1; }
DOCKER_REAL="$(command -v docker)"

# --------------------------------------------------------------------------- #
secao "1. validar_dados.py"
# --------------------------------------------------------------------------- #
set +e
python3 "${DIRETORIO_SEED}/validar_dados.py" > "${TMP}/validar.txt" 2>&1
CODIGO=$?
set -e
sed 's/^/  | /' "${TMP}/validar.txt"
conferir "validar_dados.py sai com 0" "0" "${CODIGO}"
conferir_contem "0 violações" "${TMP}/validar.txt" "Total de violações: 0"

# Mutações: cada uma PRECISA ser reprovada pela regra indicada.
mutar() {  # mutar <nome> <codigo-python que altera as linhas de 'aulas'/'turmas'>
  local nome="$1" codigo="$2" dir="${TMP}/mutacao-$1"
  cp -R "${DIRETORIO_SEED}/dados" "${dir}"
  python3 - "${dir}" "${codigo}" <<'PY'
import csv, sys
from pathlib import Path
d = Path(sys.argv[1])
def ler(n):
    with (d / n).open(encoding="utf-8", newline="") as f:
        r = csv.DictReader(f); return r.fieldnames, list(r)
def gravar(n, campos, linhas):
    with (d / n).open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, campos); w.writeheader(); w.writerows(linhas)
campos_a, aulas = ler("aulas.csv")
campos_t, turmas = ler("turmas.csv")
exec(sys.argv[2])
gravar("aulas.csv", campos_a, aulas)
gravar("turmas.csv", campos_t, turmas)
PY
  set +e
  python3 "${DIRETORIO_SEED}/validar_dados.py" "${dir}" > "${TMP}/mutacao-${nome}.txt" 2>&1
  CODIGO=$?
  set -e
}

# (a) aula duplicada no bloco de 45 min 07:50-08:35, que SOBREPÕE o de 50 min
#     07:40-08:30 (ids de bloco diferentes): turma, sala e professor em conflito.
mutar sobreposicao '
a = next(x for x in aulas if x["inicio"] == "07:40" and x["fim"] == "08:30")
b = dict(a); b["inicio"], b["fim"] = "07:50", "08:35"
aulas.append(b)'
conferir "mutação 45x50 min: validar_dados.py sai com 1" "1" "${CODIGO}"
conferir_contem "mutação 45x50 min: conflito de turma (R02)" "${TMP}/mutacao-sobreposicao.txt" "FALHA R02"
conferir_contem "mutação 45x50 min: conflito de sala (R03)" "${TMP}/mutacao-sobreposicao.txt" "FALHA R03"
conferir_contem "mutação 45x50 min: conflito de professor (R04)" "${TMP}/mutacao-sobreposicao.txt" "FALHA R04"

# (b) professor com aula na sexta até 22:30 recebe aula no sábado às 07:40.
mutar interjornada '
a = next(x for x in aulas if x["dia"] == "SEXTA" and x["fim"] == "22:30")
b = dict(a); b["dia"], b["inicio"], b["fim"] = "SÁBADO", "07:40", "08:30"
aulas.append(b)'
conferir "mutação sexta 22:30 -> sábado 07:40: sai com 1" "1" "${CODIGO}"
conferir_contem "mutação sexta -> sábado: interjornada (R08)" "${TMP}/mutacao-interjornada.txt" "FALHA R08"

# (c) turma maior que as salas que usa.
mutar capacidade '
turmas[0]["numero_alunos"] = "99"'
conferir "mutação 99 alunos: sai com 1" "1" "${CODIGO}"
conferir_contem "mutação 99 alunos: capacidade (R06)" "${TMP}/mutacao-capacidade.txt" "FALHA R06"

# --------------------------------------------------------------------------- #
secao "2. gerar_seed.py --verificar (seed.sql atualizado e determinístico)"
# --------------------------------------------------------------------------- #
set +e
python3 "${DIRETORIO_SEED}/gerar_seed.py" --verificar > "${TMP}/verificar.txt" 2>&1
CODIGO=$?
set -e
sed 's/^/  | /' "${TMP}/verificar.txt"
conferir "seed.sql corresponde aos CSVs" "0" "${CODIGO}"

# --------------------------------------------------------------------------- #
secao "3. PostgreSQL descartável + migrations do backend (${BACKEND_REF})"
# --------------------------------------------------------------------------- #
if [[ -n "${MIGRATIONS_DIR:-}" ]]; then
  cp -R "${MIGRATIONS_DIR}" "${TMP}/migrations"
else
  [[ -d "${BACKEND_DIR}/.git" ]] || { echo "backend-java não encontrado em ${BACKEND_DIR} (defina BACKEND_DIR)"; exit 1; }
  mkdir -p "${TMP}/backend"
  git -C "${BACKEND_DIR}" archive "${BACKEND_REF}" src/main/resources/db/migration | tar -x -C "${TMP}/backend"
  mv "${TMP}/backend/src/main/resources/db/migration" "${TMP}/migrations"
fi
printf '  migrations: %s\n' "$(find "${TMP}/migrations" -name '*.sql' -exec basename {} \; | sort | tr '\n' ' ')"

docker run -d --name "${CONTAINER_PG}" \
  -e POSTGRES_DB=gini -e POSTGRES_USER=gini -e POSTGRES_PASSWORD=gini \
  -e POSTGRES_INITDB_ARGS="--encoding=UTF8 --locale=C" \
  --health-cmd 'pg_isready -U gini -d gini -q' --health-interval 2s --health-retries 30 \
  "${POSTGRES_IMAGE}" >/dev/null
for _ in $(seq 1 60); do
  [[ "$(docker inspect -f '{{.State.Health.Status}}' "${CONTAINER_PG}")" == "healthy" ]] && break
  sleep 1
done
conferir "postgres descartável healthy" "healthy" "$(docker inspect -f '{{.State.Health.Status}}' "${CONTAINER_PG}")"

docker run --rm --network "container:${CONTAINER_PG}" \
  -v "${TMP}/migrations:/flyway/sql:ro" "${FLYWAY_IMAGE}" \
  -url=jdbc:postgresql://localhost:5432/gini -user=gini -password=gini migrate \
  > "${TMP}/flyway.txt" 2>&1 || { cat "${TMP}/flyway.txt"; exit 1; }
grep -E 'Successfully applied|Schema .* is up to date' "${TMP}/flyway.txt" | sed 's/^/  | /'
conferir "flyway_schema_history com 1.0.9 aplicada" "1" \
  "$(sql_valor "SELECT count(*) FROM flyway_schema_history WHERE version = '1.0.9' AND success")"
CONTAGEM_INICIAL="$(contagens)"
printf '  contagens iniciais: %s\n' "${CONTAGEM_INICIAL}"
ADMIN_ANTES="$(sql_valor "SELECT id_usuario || ':' || email || ':' || senha || ':' || tipo_usuario FROM usuario WHERE tipo_usuario = 'ADMINISTRADOR'")"

# --------------------------------------------------------------------------- #
# Ambiente simulado para o seed-db.sh: GINI_ROOT temporário e um `docker`
# falso à frente do PATH que redireciona gini-staging-db (docker exec,
# docker inspect, docker compose ps/exec do backup-db.sh) para o container
# descartável e responde o healthcheck do backend com $BACKEND_SIMULADO.
# --------------------------------------------------------------------------- #
GINI_ROOT_TESTE="${TMP}/gini"
mkdir -p "${GINI_ROOT_TESTE}/staging" "${GINI_ROOT_TESTE}/backups/staging" "${TMP}/bin"
cat > "${GINI_ROOT_TESTE}/staging/.env" <<'ENV'
ENV_NAME=staging
POSTGRES_DB=gini
POSTGRES_USER=gini
POSTGRES_PASSWORD=gini
BACKUP_RETENTION_DAYS=7
ENV
: > "${GINI_ROOT_TESTE}/staging/images.env"
: > "${GINI_ROOT_TESTE}/staging/docker-compose.yml"

cat > "${TMP}/bin/docker" <<SHIM
#!/usr/bin/env bash
# docker simulado do testar.sh
REAL='${DOCKER_REAL}'
ALVO='${CONTAINER_PG}'
case "\${1:-}" in
  inspect)
    ultimo="\${*: -1}"
    case "\${ultimo}" in
      gini-staging-db) exec "\${REAL}" "\${@:1:\$#-1}" "\${ALVO}" ;;
      gini-staging-backend) printf '%s\n' "\${BACKEND_SIMULADO:-healthy}"; exit 0 ;;
    esac ;;
  exec)
    novos=()
    for a in "\$@"; do [[ "\${a}" == gini-staging-db ]] && novos+=("\${ALVO}") || novos+=("\${a}"); done
    exec "\${REAL}" "\${novos[@]}" ;;
  compose)
    shift
    while [[ \$# -gt 0 ]]; do
      case "\$1" in -p|--env-file|-f) shift 2 ;; *) break ;; esac
    done
    case "\${1:-}" in
      ps) "\${REAL}" inspect -f '{{.Id}}' "\${ALVO}"; exit 0 ;;
      exec)
        shift; [[ "\${1:-}" == -T ]] && shift; shift   # remove -T e o serviço (db)
        exec "\${REAL}" exec -i "\${ALVO}" "\$@" ;;
    esac
    echo "docker simulado: compose \$* não suportado" >&2; exit 99 ;;
esac
exec "\${REAL}" "\$@"
SHIM
chmod +x "${TMP}/bin/docker"

seed_db() {  # executa o seed-db.sh real no ambiente simulado
  PATH="${TMP}/bin:${PATH}" GINI_ROOT="${GINI_ROOT_TESTE}" bash "${RAIZ_REPO}/scripts/seed-db.sh" "$@"
}

# --------------------------------------------------------------------------- #
secao "4. seed-db.sh: guardas e --dry-run"
# --------------------------------------------------------------------------- #
set +e
seed_db dev > "${TMP}/seed-dev.txt" 2>&1; CODIGO=$?
set -e
conferir "seed-db.sh dev é recusado" "1" "${CODIGO}"
conferir_contem "mensagem ao recusar dev" "${TMP}/seed-dev.txt" "não roda em dev"

set +e
BACKEND_SIMULADO=starting seed_db staging > "${TMP}/seed-backend.txt" 2>&1; CODIGO=$?
set -e
conferir "seed-db.sh recusa backend fora do ar" "1" "${CODIGO}"
conferir_contem "mensagem do backend fora do ar" "${TMP}/seed-backend.txt" "gini-staging-backend não está healthy"

set +e
seed_db staging --dry-run > "${TMP}/seed-dry.txt" 2>&1; CODIGO=$?
set -e
sed 's/^/  | /' "${TMP}/seed-dry.txt"
conferir "seed-db.sh staging --dry-run sai com 0" "0" "${CODIGO}"
conferir_contem "dry-run termina em ROLLBACK" "${TMP}/seed-dry.txt" "DRY-RUN: ROLLBACK"
conferir "dry-run não grava nada" "${CONTAGEM_INICIAL}" "$(contagens)"
conferir "dry-run não faz backup" "0" "$(find "${GINI_ROOT_TESTE}/backups/staging" -name '*.dump' | wc -l | tr -d ' ')"

# --------------------------------------------------------------------------- #
secao "5. seed.sql duas vezes (idempotência)"
# --------------------------------------------------------------------------- #
psql_teste < "${ARQUIVO_SEED}" > "${TMP}/seed-1.txt" 2>&1 || { cat "${TMP}/seed-1.txt"; exit 1; }
CONTAGEM_1="$(contagens)"
printf '  após a 1ª execução: %s\n' "${CONTAGEM_1}"
psql_teste < "${ARQUIVO_SEED}" > "${TMP}/seed-2.txt" 2>&1 || { cat "${TMP}/seed-2.txt"; exit 1; }
CONTAGEM_2="$(contagens)"
printf '  após a 2ª execução: %s\n' "${CONTAGEM_2}"
conferir "1ª execução inseriu as 756 alocações" "INSERT 0 756" "$(grep -A1 '^alocacao$' "${TMP}/seed-1.txt" | tail -n1)"
conferir "contagens iguais na 2ª execução" "${CONTAGEM_1}" "${CONTAGEM_2}"
conferir "2ª execução: todos os 16 INSERT gravaram 0 linhas" "16 INSERT 0 0" \
  "$(grep -E '^INSERT ' "${TMP}/seed-2.txt" | sort | uniq -c | awk '{$1=$1; print}')"

# --------------------------------------------------------------------------- #
secao "6. seed-db.sh staging (backup + seed) no ambiente simulado"
# --------------------------------------------------------------------------- #
set +e
seed_db staging > "${TMP}/seed-real.txt" 2>&1; CODIGO=$?
set -e
sed 's/^/  | /' "${TMP}/seed-real.txt"
conferir "seed-db.sh staging sai com 0" "0" "${CODIGO}"
conferir "backup gerado antes do seed" "1" "$(find "${GINI_ROOT_TESTE}/backups/staging" -name 'staging-*.dump' -size +0 | wc -l | tr -d ' ')"
conferir "contagens iguais após a 3ª aplicação" "${CONTAGEM_1}" "$(contagens)"

mv "${GINI_ROOT_TESTE}/backups/staging" "${GINI_ROOT_TESTE}/backups/staging.fora"
set +e
seed_db staging > "${TMP}/seed-sem-backup.txt" 2>&1; CODIGO=$?
set -e
mv "${GINI_ROOT_TESTE}/backups/staging.fora" "${GINI_ROOT_TESTE}/backups/staging"
conferir "backup falhando: seed-db.sh sai com 1" "1" "${CODIGO}"
conferir_contem "backup falhando: seed não roda" "${TMP}/seed-sem-backup.txt" "o backup falhou; seed abortado"

# --------------------------------------------------------------------------- #
secao "7. Consultas de verificação"
# --------------------------------------------------------------------------- #
CONFLITOS_SQL="
WITH al AS (
  SELECT a.id_alocacao, a.dia_semana, b.hora_inicio, b.hora_fim, a.id_sala, a.id_professor, a.id_turma
  FROM alocacao a JOIN bloco_horario b ON b.id_bloco_horario = a.id_bloco_horario)
SELECT count(*) FROM al a1 JOIN al a2
  ON a2.id_alocacao > a1.id_alocacao AND a2.dia_semana = a1.dia_semana
 AND a1.hora_inicio < a2.hora_fim AND a2.hora_inicio < a1.hora_fim"
conferir "conflitos de sala por sobreposição" "0" "$(sql_valor "${CONFLITOS_SQL} AND a1.id_sala = a2.id_sala")"
conferir "conflitos de professor por sobreposição" "0" "$(sql_valor "${CONFLITOS_SQL} AND a1.id_professor = a2.id_professor")"
conferir "conflitos de turma por sobreposição" "0" "$(sql_valor "${CONFLITOS_SQL} AND a1.id_turma = a2.id_turma")"
conferir "pares de blocos 45/50 min que se sobrepõem existem (o teste acima é real)" "t" \
  "$(sql_valor "SELECT count(*) > 0 FROM bloco_horario b1 JOIN bloco_horario b2 ON b1.id_bloco_horario <> b2.id_bloco_horario AND b1.hora_inicio < b2.hora_fim AND b2.hora_inicio < b1.hora_fim")"
conferir "alocações sem disponibilidade do professor" "0" "$(sql_valor "
  SELECT count(*) FROM alocacao a WHERE NOT EXISTS (
    SELECT 1 FROM disponibilidade_professor d WHERE d.id_professor = a.id_professor
      AND d.dia_semana = a.dia_semana AND d.id_bloco_horario = a.id_bloco_horario)")"
conferir "alocações sem vínculo professor-disciplina" "0" "$(sql_valor "
  SELECT count(*) FROM alocacao a WHERE NOT EXISTS (
    SELECT 1 FROM professor_disciplina pd WHERE pd.id_professor = a.id_professor AND pd.id_disciplina = a.id_disciplina)")"
conferir "turma/período com mais de um quadro ATIVO" "0" "$(sql_valor "
  SELECT count(*) FROM (SELECT id_turma, id_periodo_atividade_quadro FROM quadro_horario
    WHERE status = 'ATIVO' GROUP BY 1, 2 HAVING count(*) > 1) x")"
conferir "turmas com exatamente um quadro ATIVO" "32" "$(sql_valor "
  SELECT count(*) FROM (SELECT id_turma FROM quadro_horario WHERE status = 'ATIVO' AND versao = 1
    GROUP BY 1 HAVING count(*) = 1) x")"
conferir "quadro no período do tipo do curso (Semestral=0, Anual=1)" "0" "$(sql_valor "
  SELECT count(*) FROM quadro_horario q JOIN curso c ON c.id_curso = q.id_curso
  JOIN periodo_atividade_quadro p ON p.id_periodo_atividade_quadro = q.id_periodo_atividade_quadro
  WHERE p.tipo_periodo_atividade_quadro <> CASE c.periodicidade WHEN 'Semestral' THEN 0 ELSE 1 END")"
conferir "tipo de sala, capacidade e curso coerentes" "0" "$(sql_valor "
  SELECT count(*) FROM alocacao a JOIN disciplina d ON d.id_disciplina = a.id_disciplina
  JOIN sala s ON s.id_sala = a.id_sala JOIN turma t ON t.id_turma = a.id_turma
  JOIN quadro_horario q ON q.id_quadro_horario = a.id_quadro_horario
  WHERE d.id_tipo_sala <> s.id_tipo_sala OR s.capacidade < t.numero_alunos
     OR d.id_curso <> t.id_curso OR q.id_curso <> t.id_curso OR q.id_turma <> a.id_turma")"
conferir "carga diária do professor <= 8h" "0" "$(sql_valor "
  SELECT count(*) FROM (SELECT a.id_professor, a.dia_semana
    FROM alocacao a JOIN bloco_horario b ON b.id_bloco_horario = a.id_bloco_horario
    GROUP BY 1, 2 HAVING sum(extract(epoch FROM b.hora_fim - b.hora_inicio)) / 60 > 480) x")"
conferir "dia_semana só com os valores do enum (com acento)" "0" "$(sql_valor "
  SELECT count(*) FROM (SELECT dia_semana FROM alocacao UNION ALL SELECT dia_semana FROM disponibilidade_professor) x
  WHERE dia_semana NOT IN ('SEGUNDA','TERÇA','QUARTA','QUINTA','SEXTA','SÁBADO')")"
conferir "turma.codigo = <periodo>/<ano>" "0" "$(sql_valor "SELECT count(*) FROM turma WHERE codigo <> periodo || '/' || ano")"
conferir "historico_versao_alocacao vazio" "0" "$(sql_valor "SELECT count(*) FROM historico_versao_alocacao")"
paleta_seed() {  # paleta_seed <separador> <formato de cada cor>
  python3 -c "
import sys; sys.path.insert(0, '${DIRETORIO_SEED}')
from gerar_seed import PALETA_CORES_DISCIPLINA as p; print(sys.argv[1].join(sys.argv[2] % c for c in p))" "$1" "$2"
}
PALETA_SEED="$(paleta_seed , '%s')"
PALETA_SQL="$(paleta_seed , "'%s'")"
conferir "263 disciplinas com cor da paleta do sistema" "263" \
  "$(sql_valor "SELECT count(*) FROM disciplina WHERE cor IN (${PALETA_SQL})")"
conferir "cores distintas dentro de cada turma (até 6, o tamanho da paleta)" "0" "$(sql_valor "
  SELECT count(*) FROM (SELECT id_curso, periodo FROM disciplina GROUP BY 1, 2
    HAVING count(DISTINCT cor) <> least(count(*), 6)) x")"
if git -C "${FRONTEND_DIR}" rev-parse --verify -q "${FRONTEND_REF}:src/lib/disciplinas.ts" >/dev/null 2>&1; then
  PALETA_FRONTEND="$(git -C "${FRONTEND_DIR}" show "${FRONTEND_REF}:src/lib/disciplinas.ts" \
    | sed -n '/CORES_DISCIPLINA/,/as const/p' | grep -oE '#[0-9A-Fa-f]{6}' | tr 'A-F' 'a-f' | paste -sd, -)"
  conferir "paleta do seed = CORES_DISCIPLINA do frontend (${FRONTEND_REF})" "${PALETA_FRONTEND}" "${PALETA_SEED}"
else
  printf '  --    paleta do frontend não conferida (clone ou %s ausente)\n' "${FRONTEND_REF}"
fi
conferir "usuário administrador intacto" "${ADMIN_ANTES}" \
  "$(sql_valor "SELECT id_usuario || ':' || email || ':' || senha || ':' || tipo_usuario FROM usuario WHERE tipo_usuario = 'ADMINISTRADOR'")"
psql_teste -q -c "CREATE EXTENSION IF NOT EXISTS pgcrypto" >/dev/null
conferir "9 coordenadores com BCrypt \$2a\$10\$ que confere com 12345678 (pgcrypto)" "9" "$(sql_valor "
  SELECT count(*) FROM usuario WHERE tipo_usuario = 'COORDENADOR' AND id_curso IS NOT NULL
    AND senha LIKE '\$2a\$10\$%' AND crypt('12345678', senha) = senha")"
psql_teste -q -c "DROP EXTENSION pgcrypto" >/dev/null

# --------------------------------------------------------------------------- #
secao "8. Pré-checagens abortam sem gravar nada"
# --------------------------------------------------------------------------- #
# (a) banco sem Flyway
psql_teste -q -c "CREATE DATABASE vazio" >/dev/null
set +e
docker exec -i "${CONTAINER_PG}" psql -X -v ON_ERROR_STOP=1 -U gini -d vazio < "${ARQUIVO_SEED}" > "${TMP}/pre-flyway.txt" 2>&1
CODIGO=$?
set -e
conferir "banco sem flyway_schema_history: psql sai com 3" "3" "${CODIGO}"
conferir_contem "mensagem da pré-checagem do Flyway" "${TMP}/pre-flyway.txt" "flyway_schema_history não existe"

# (b) alocação de outra origem (turma nova do mesmo curso) na mesma sala, dia
#     e bloco de uma aula do seed. A alocação de teste é criada e desfeita.
psql_teste -q > /dev/null <<'SQL'
INSERT INTO professor (nome, email, cidade, status)
VALUES ('Teste Outra Origem', 'teste.outra.origem@fatec.example', NULL, 'ATIVO');
INSERT INTO turma (codigo, periodo, ano, numero_alunos, id_curso, status)
SELECT '7/2026', 7, 2026, 10, id_curso, 'ATIVO' FROM curso WHERE nome = 'Análise e Desenvolvimento de Sistemas';
INSERT INTO quadro_horario (versao, data_criacao, status, id_curso, id_turma, id_periodo_atividade_quadro)
SELECT 1, now(), 'ATIVO', t.id_curso, t.id_turma, p.id_periodo_atividade_quadro
FROM turma t JOIN periodo_atividade_quadro p ON p.ano = 2026 AND p.periodo = 1 AND p.tipo_periodo_atividade_quadro = 0
WHERE t.periodo = 7;
INSERT INTO alocacao (dia_semana, id_bloco_horario, id_disciplina, id_professor, id_quadro_horario, id_sala, id_turma)
SELECT a.dia_semana, a.id_bloco_horario, a.id_disciplina,
       (SELECT id_professor FROM professor WHERE email = 'teste.outra.origem@fatec.example'),
       q.id_quadro_horario, a.id_sala, q.id_turma
FROM (SELECT * FROM alocacao ORDER BY id_alocacao LIMIT 1) a
CROSS JOIN quadro_horario q JOIN turma t ON t.id_turma = q.id_turma AND t.periodo = 7;
SQL
CONTAGEM_COM_INTRUSA="$(contagens)"
set +e
psql_teste < "${ARQUIVO_SEED}" > "${TMP}/pre-conflito.txt" 2>&1; CODIGO=$?
set -e
grep -E 'ERRO|ERROR|alocação id|HINT|DICA' "${TMP}/pre-conflito.txt" | sed 's/^/  | /'
conferir "conflito com alocação de outra origem: psql sai com 3" "3" "${CODIGO}"
conferir_contem "mensagem lista o conflito de sala" "${TMP}/pre-conflito.txt" "mesma sala"
conferir "conflito: nada foi gravado" "${CONTAGEM_COM_INTRUSA}" "$(contagens)"
psql_teste -q > /dev/null <<'SQL'
DELETE FROM alocacao WHERE id_turma IN (SELECT id_turma FROM turma WHERE periodo = 7);
DELETE FROM quadro_horario WHERE id_turma IN (SELECT id_turma FROM turma WHERE periodo = 7);
DELETE FROM turma WHERE periodo = 7;
DELETE FROM professor WHERE email = 'teste.outra.origem@fatec.example';
SQL

# (c) a turma ganhou uma versão 2 ATIVA (v1 inativada), como faria o backend.
psql_teste -q > /dev/null <<'SQL'
UPDATE quadro_horario SET status = 'INATIVO'
WHERE versao = 1 AND id_turma = (SELECT t.id_turma FROM turma t JOIN curso c ON c.id_curso = t.id_curso
                                 WHERE c.nome = 'Gestão Empresarial' AND t.periodo = 3);
INSERT INTO quadro_horario (versao, data_criacao, status, id_curso, id_turma, id_periodo_atividade_quadro)
SELECT 2, now(), 'ATIVO', id_curso, id_turma, id_periodo_atividade_quadro FROM quadro_horario
WHERE versao = 1 AND id_turma = (SELECT t.id_turma FROM turma t JOIN curso c ON c.id_curso = t.id_curso
                                 WHERE c.nome = 'Gestão Empresarial' AND t.periodo = 3);
SQL
set +e
psql_teste < "${ARQUIVO_SEED}" > "${TMP}/pre-quadro.txt" 2>&1; CODIGO=$?
set -e
grep -E 'ERRO|ERROR|quadro id' "${TMP}/pre-quadro.txt" | sed 's/^/  | /'
conferir "quadro versão 2 ATIVO: psql sai com 3" "3" "${CODIGO}"
conferir_contem "mensagem cita o quadro de outra versão" "${TMP}/pre-quadro.txt" "não é o quadro versão 1 ATIVO do seed"
psql_teste -q > /dev/null <<'SQL'
DELETE FROM quadro_horario WHERE versao = 2;
UPDATE quadro_horario SET status = 'ATIVO' WHERE versao = 1;
SQL

# (d) e (e): como no backend, só ocupam horário as alocações de quadros ATIVOS
#     com período sobreposto ao da aula do seed. A mesma intrusão de (b), num
#     quadro INATIVO ou num período sem sobreposição com a aula (2º semestre x
#     aula SEMESTRAL do 1º), NÃO aborta o seed.
# A intrusão copia sala, dia e bloco de uma aula do seed do tipo de período
# indicado (0 = SEMESTRAL, fev-jun; 1 = ANUAL, fev-dez).
intrusao() {  # intrusao <status do quadro> <id do período> <tipo do período da aula copiada>
  psql_teste -q > /dev/null <<SQL
INSERT INTO professor (nome, email, cidade, status)
VALUES ('Teste Outra Origem', 'teste.outra.origem@fatec.example', NULL, 'ATIVO');
INSERT INTO turma (codigo, periodo, ano, numero_alunos, id_curso, status)
SELECT '7/2026', 7, 2026, 10, id_curso, 'ATIVO' FROM curso WHERE nome = 'Análise e Desenvolvimento de Sistemas';
INSERT INTO quadro_horario (versao, data_criacao, status, id_curso, id_turma, id_periodo_atividade_quadro)
SELECT 1, now(), '$1', t.id_curso, t.id_turma, $2 FROM turma t WHERE t.periodo = 7;
INSERT INTO alocacao (dia_semana, id_bloco_horario, id_disciplina, id_professor, id_quadro_horario, id_sala, id_turma)
SELECT a.dia_semana, a.id_bloco_horario, a.id_disciplina,
       (SELECT id_professor FROM professor WHERE email = 'teste.outra.origem@fatec.example'),
       q.id_quadro_horario, a.id_sala, q.id_turma
FROM (SELECT a.* FROM alocacao a
      JOIN quadro_horario qa ON qa.id_quadro_horario = a.id_quadro_horario
      JOIN periodo_atividade_quadro pa ON pa.id_periodo_atividade_quadro = qa.id_periodo_atividade_quadro
      WHERE pa.tipo_periodo_atividade_quadro = $3
      ORDER BY a.id_alocacao LIMIT 1) a
CROSS JOIN quadro_horario q JOIN turma t ON t.id_turma = q.id_turma AND t.periodo = 7;
SQL
}
remover_intrusao() {
  psql_teste -q > /dev/null <<'SQL'
DELETE FROM alocacao WHERE id_turma IN (SELECT id_turma FROM turma WHERE periodo = 7);
DELETE FROM quadro_horario WHERE id_turma IN (SELECT id_turma FROM turma WHERE periodo = 7);
DELETE FROM turma WHERE periodo = 7;
DELETE FROM professor WHERE email = 'teste.outra.origem@fatec.example';
DELETE FROM periodo_atividade_quadro WHERE ano = 2026 AND periodo = 2;
SQL
}

PERIODO_SEED="$(sql_valor "SELECT id_periodo_atividade_quadro FROM periodo_atividade_quadro WHERE ano = 2026 AND periodo = 1 AND tipo_periodo_atividade_quadro = 0")"
intrusao INATIVO "${PERIODO_SEED}" 0
set +e
psql_teste < "${ARQUIVO_SEED}" > "${TMP}/pre-inativo.txt" 2>&1; CODIGO=$?
set -e
conferir "mesma sala e horário num quadro INATIVO: seed passa" "0" "${CODIGO}"
remover_intrusao

PERIODO_SEGUINTE="$(sql_valor "INSERT INTO periodo_atividade_quadro (ano, periodo, data_inicio, data_fim, status, tipo_periodo_atividade_quadro)
  VALUES (2026, 2, '2026-07-01', '2026-12-18', 'ATIVO', 0) RETURNING id_periodo_atividade_quadro" | head -n1)"
intrusao ATIVO "${PERIODO_SEGUINTE}" 0
set +e
psql_teste < "${ARQUIVO_SEED}" > "${TMP}/pre-outro-periodo.txt" 2>&1; CODIGO=$?
set -e
conferir "aula SEMESTRAL (fev-jun) x quadro ATIVO do 2º semestre (jul-dez): seed passa" "0" "${CODIGO}"
psql_teste -q -c "DELETE FROM alocacao WHERE id_turma IN (SELECT id_turma FROM turma WHERE periodo = 7)" > /dev/null
psql_teste -q -c "DELETE FROM quadro_horario WHERE id_turma IN (SELECT id_turma FROM turma WHERE periodo = 7)" > /dev/null
psql_teste -q -c "DELETE FROM turma WHERE periodo = 7" > /dev/null
psql_teste -q -c "DELETE FROM professor WHERE email = 'teste.outra.origem@fatec.example'" > /dev/null

# (f) contraponto: o 2º semestre se sobrepõe ao ANUAL (fev-dez), então a mesma
#     intrusão contra uma aula de curso ANUAL é conflito real e aborta.
intrusao ATIVO "${PERIODO_SEGUINTE}" 1
set +e
psql_teste < "${ARQUIVO_SEED}" > "${TMP}/pre-anual.txt" 2>&1; CODIGO=$?
set -e
conferir "aula ANUAL (fev-dez) x quadro ATIVO do 2º semestre: psql sai com 3" "3" "${CODIGO}"
conferir_contem "conflito com o ANUAL listado como mesma sala" "${TMP}/pre-anual.txt" "mesma sala"
remover_intrusao

psql_teste < "${ARQUIVO_SEED}" > "${TMP}/seed-final.txt" 2>&1 || { cat "${TMP}/seed-final.txt"; exit 1; }
conferir "depois de desfazer as intrusões, o seed volta a passar sem mudar nada" "${CONTAGEM_1}" "$(contagens)"

# --------------------------------------------------------------------------- #
printf '\n%s/%s casos ok.\n' "$((TOTAL - FALHAS))" "${TOTAL}"
[[ "${FALHAS}" -eq 0 ]]
