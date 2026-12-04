#!/usr/bin/env python3
"""
gerar_seed.py — Gera seeds/demo-2026-1/seed.sql a partir dos CSVs de dados/.

Uso (de qualquer diretório):
    python3 seeds/demo-2026-1/gerar_seed.py              # (re)gera seed.sql
    python3 seeds/demo-2026-1/gerar_seed.py --verificar  # só confere se seed.sql
                                                         # está atualizado (sai 1 se não)

Requisitos: Python 3.10+ e o pacote `bcrypt` (pip install bcrypt), usado só para
gravar a senha dos coordenadores como hash BCrypt ($2a$, custo 10), o mesmo
formato do BCryptPasswordEncoder do Spring. Todo o resto é biblioteca padrão.

Determinismo: mesma entrada gera o mesmo arquivo, byte a byte. Linhas são
emitidas em ordem estável e o sal do BCrypt é derivado do e-mail do usuário
(SHA-256), em vez de aleatório. Isso só é aceitável porque a senha do seed é
pública ("12345678") e serve apenas à demonstração.

Os CSVs são a fonte canônica: este script não corrige nem completa dados. A
única informação criada aqui é a disponibilidade EXTRA dos professores (ver
calcular_disponibilidade), documentada no README.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import OrderedDict
from datetime import time
from pathlib import Path

DIRETORIO = Path(__file__).resolve().parent
DIRETORIO_DADOS = DIRETORIO / "dados"
ARQUIVO_SEED = DIRETORIO / "seed.sql"

SENHA_PADRAO_COLUNA = "senha"
CUSTO_BCRYPT = 10
DATA_CRIACAO_QUADRO = "2026-01-26 08:00:00"
VERSAO_FLYWAY_MINIMA = "1.0.9"

# Ordem do enum DiaSemana do backend (com acento, como gravado no banco).
DIAS_SEMANA = ["SEGUNDA", "TERÇA", "QUARTA", "QUINTA", "SEXTA", "SÁBADO", "DOMINGO"]
DIAS_DISPONIBILIDADE_EXTRA = DIAS_SEMANA[:6]  # segunda a sábado

# Ordinal do enum TipoPeridoAtividadeQuadro (coluna SMALLINT).
TIPO_PERIODO_ORDINAL = {"SEMESTRAL": 0, "ANUAL": 1}

# Turnos usados na disponibilidade extra: um bloco pertence ao turno se cabe
# inteiro na faixa [inicio, fim].
TURNOS = OrderedDict(
    [
        ("manhã", (time(7, 0), time(13, 0))),
        ("tarde", (time(13, 0), time(18, 45))),
        ("noite", (time(19, 0), time(22, 30))),
    ]
)

# Recursos opcionais: só dados reais (computadores dos laboratórios de
# informática; a capacidade desses laboratórios é o número de computadores).
TIPO_RECURSO = "Equipamento"
RECURSO = "Computador desktop"
SALAS_COM_COMPUTADORES = [f"LAB INF 0{i}" for i in range(1, 7)]

# Cores das disciplinas: a mesma paleta que a tela de disciplinas oferece
# (CORES_DISCIPLINA em frontend-nextjs/src/lib/disciplinas.ts), na mesma
# ordem. Usar só essas cores mantém o formulário de edição e o filtro por cor
# da listagem coerentes com o que o seed grava. Os PDFs não informam cor:
# o dado é INVENTADO, só para a grade ficar legível na demonstração.
PALETA_CORES_DISCIPLINA = [
    "#f5a623",  # Laranja
    "#9b59b6",  # Roxo
    "#4a6cf7",  # Azul
    "#1abc9c",  # Turquesa
    "#e84393",  # Rosa
    "#2ecc71",  # Verde
]


# --------------------------------------------------------------------------- #
# Leitura dos CSVs
# --------------------------------------------------------------------------- #
def ler_csv(nome: str, diretorio: Path = DIRETORIO_DADOS) -> list[dict[str, str]]:
    caminho = diretorio / nome
    with caminho.open(encoding="utf-8", newline="") as arquivo:
        return [
            {chave: (valor or "").strip() for chave, valor in linha.items()}
            for linha in csv.DictReader(arquivo)
        ]


def hora(texto: str) -> time:
    h, m = texto.split(":")
    return time(int(h), int(m))


def minutos(t: time) -> int:
    return t.hour * 60 + t.minute


def carregar_dados(diretorio: Path = DIRETORIO_DADOS) -> dict:
    """Lê todos os CSVs e monta índices por chave natural.

    Levanta ValueError se uma referência não puder ser resolvida: o gerador
    não "adivinha" dados.
    """
    d = {
        "cursos": ler_csv("cursos.csv", diretorio),
        "periodos": ler_csv("periodos.csv", diretorio),
        "blocos": ler_csv("blocos.csv", diretorio),
        "salas": ler_csv("salas.csv", diretorio),
        "turmas": ler_csv("turmas.csv", diretorio),
        "disciplinas": ler_csv("disciplinas.csv", diretorio),
        "professores": ler_csv("professores.csv", diretorio),
        "professor_disciplina": ler_csv("professor_disciplina.csv", diretorio),
        "coordenadores": ler_csv("coordenadores.csv", diretorio),
        "aulas": ler_csv("aulas.csv", diretorio),
    }

    d["curso_por_nome"] = {c["nome"]: c for c in d["cursos"]}
    d["bloco_por_horario"] = {(b["hora_inicio"], b["hora_fim"]): b for b in d["blocos"]}
    d["sala_por_codigo"] = {s["codigo"]: s for s in d["salas"]}
    d["disciplina_por_cod"] = {x["cod_disciplina"]: x for x in d["disciplinas"]}
    d["professor_por_email"] = {p["email"]: p for p in d["professores"]}
    d["turma_por_chave"] = {(t["curso"], t["periodo"]): t for t in d["turmas"]}

    periodo_por_tipo: dict[str, dict] = {}
    for p in d["periodos"]:
        if p["tipo_periodo_atividade_quadro"] in periodo_por_tipo:
            raise ValueError(f"periodos.csv: mais de um período do tipo {p['tipo_periodo_atividade_quadro']}")
        periodo_por_tipo[p["tipo_periodo_atividade_quadro"]] = p
    d["periodo_por_tipo"] = periodo_por_tipo

    # Cada aula aponta para a turma do curso + período (o ano vem de turmas.csv).
    for a in d["aulas"]:
        chave = (a["curso"], a["turma_periodo"])
        if chave not in d["turma_por_chave"]:
            raise ValueError(f"aulas.csv: turma inexistente {chave}")
        if (a["inicio"], a["fim"]) not in d["bloco_por_horario"]:
            raise ValueError(f"aulas.csv: bloco inexistente {a['inicio']}-{a['fim']}")
    return d


def calcular_cores(d: dict) -> dict[str, str]:
    """Cor de cada disciplina (cod_disciplina -> hex da paleta).

    As disciplinas de uma turma (mesmo curso e período) recebem as cores da
    paleta em sequência, na ordem do código; assim, aulas vizinhas na grade
    tendem a ter cores diferentes. Turmas com mais de 6 disciplinas repetem
    cores. É determinístico: a mesma entrada gera sempre as mesmas cores.
    """
    por_turma: dict[tuple[str, str], list[str]] = {}
    for x in d["disciplinas"]:
        por_turma.setdefault((x["curso"], x["periodo"]), []).append(x["cod_disciplina"])
    cores: dict[str, str] = {}
    for codigos in por_turma.values():
        for i, cod in enumerate(sorted(codigos)):
            cores[cod] = PALETA_CORES_DISCIPLINA[i % len(PALETA_CORES_DISCIPLINA)]
    return cores


def periodo_do_curso(d: dict, nome_curso: str) -> dict:
    tipo = d["curso_por_nome"][nome_curso]["tipo_periodo_atividade"]
    if tipo not in d["periodo_por_tipo"]:
        raise ValueError(f"cursos.csv: tipo_periodo_atividade '{tipo}' sem período em periodos.csv")
    return d["periodo_por_tipo"][tipo]


def turno_do_bloco(inicio: time, fim: time) -> str | None:
    for nome, (ini_turno, fim_turno) in TURNOS.items():
        if ini_turno <= inicio and fim <= fim_turno:
            return nome
    return None


def calcular_disponibilidade(d: dict) -> list[tuple[str, str, str, str, str]]:
    """Disponibilidade dos professores, como (email, dia, inicio, fim, origem).

    (1) origem 'aula': uma linha para cada aula de aulas.csv;
    (2) origem 'extra' (INVENTADA, para a demonstração de arrastar e soltar):
        de segunda a sábado, todos os blocos dos turnos em que o professor já
        dá aula.
    Pares repetidos ficam uma vez só, com a origem 'aula' prevalecendo.
    """
    resultado: dict[tuple[str, str, str, str], str] = {}
    turnos_do_professor: dict[str, set[str]] = {}

    for a in d["aulas"]:
        chave = (a["email_professor"], a["dia"], a["inicio"], a["fim"])
        resultado[chave] = "aula"
        turno = turno_do_bloco(hora(a["inicio"]), hora(a["fim"]))
        if turno is None:
            raise ValueError(f"aulas.csv: bloco {a['inicio']}-{a['fim']} fora dos turnos conhecidos")
        turnos_do_professor.setdefault(a["email_professor"], set()).add(turno)

    for email, turnos in turnos_do_professor.items():
        for dia in DIAS_DISPONIBILIDADE_EXTRA:
            for b in d["blocos"]:
                if turno_do_bloco(hora(b["hora_inicio"]), hora(b["hora_fim"])) in turnos:
                    resultado.setdefault((email, dia, b["hora_inicio"], b["hora_fim"]), "extra")

    ordem_dia = {dia: i for i, dia in enumerate(DIAS_SEMANA)}
    return sorted(
        ((email, dia, ini, fim, origem) for (email, dia, ini, fim), origem in resultado.items()),
        key=lambda x: (x[0], ordem_dia[x[1]], x[2], x[3]),
    )


# --------------------------------------------------------------------------- #
# BCrypt determinístico
# --------------------------------------------------------------------------- #
_ALFABETO_BCRYPT = "./ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


def _base64_bcrypt(dados: bytes) -> str:
    """Codificação base64 própria do BCrypt (alfabeto ./A-Za-z0-9, sem padding)."""
    saida = []
    i = 0
    while i < len(dados):
        c1 = dados[i]
        i += 1
        saida.append(_ALFABETO_BCRYPT[c1 >> 2])
        c1 = (c1 & 0x03) << 4
        if i >= len(dados):
            saida.append(_ALFABETO_BCRYPT[c1])
            break
        c2 = dados[i]
        i += 1
        c1 |= c2 >> 4
        saida.append(_ALFABETO_BCRYPT[c1])
        c1 = (c2 & 0x0F) << 2
        if i >= len(dados):
            saida.append(_ALFABETO_BCRYPT[c1])
            break
        c2 = dados[i]
        i += 1
        c1 |= c2 >> 6
        saida.append(_ALFABETO_BCRYPT[c1])
        saida.append(_ALFABETO_BCRYPT[c2 & 0x3F])
    return "".join(saida)


def hash_senha(email: str, senha: str) -> str:
    try:
        import bcrypt  # importado aqui para validar_dados.py não depender dele
    except ImportError:
        sys.exit("ERRO: o pacote 'bcrypt' é necessário (pip install bcrypt).")

    semente = hashlib.sha256(f"gini-seed-demo-2026-1:{email}".encode("utf-8")).digest()[:16]
    sal = f"$2a${CUSTO_BCRYPT:02d}${_base64_bcrypt(semente)}".encode("ascii")
    resultado = bcrypt.hashpw(senha.encode("utf-8"), sal).decode("ascii")
    if not resultado.startswith(f"$2a${CUSTO_BCRYPT:02d}$") or len(resultado) != 60:
        raise RuntimeError(f"hash BCrypt inesperado para {email}: {resultado}")
    if not bcrypt.checkpw(senha.encode("utf-8"), resultado.encode("ascii")):
        raise RuntimeError(f"hash BCrypt não confere para {email}")
    return resultado


# --------------------------------------------------------------------------- #
# Geração do SQL
# --------------------------------------------------------------------------- #
def lit(valor) -> str:
    """Literal SQL seguro (strings com aspas simples duplicadas)."""
    if valor is None:
        return "NULL"
    if isinstance(valor, bool):
        return "TRUE" if valor else "FALSE"
    if isinstance(valor, int):
        return str(valor)
    return "'" + str(valor).replace("'", "''") + "'"


def bloco_values(linhas: list[tuple]) -> str:
    return ",\n".join("    (" + ", ".join(lit(v) for v in linha) + ")" for linha in linhas)


def tabela_temporaria(nome: str, colunas: str, linhas: list[tuple]) -> str:
    nomes = ", ".join(c.split()[0] for c in colunas.split(",\n"))
    return (
        f"CREATE TEMP TABLE {nome} (\n    ord INTEGER NOT NULL,\n    {colunas.replace(chr(10), chr(10) + '    ')}\n) ON COMMIT DROP;\n"
        f"INSERT INTO {nome} (ord, {nomes}) VALUES\n{bloco_values([(i + 1, *l) for i, l in enumerate(linhas)])};\n"
    )


def gerar_sql(d: dict) -> str:
    tipos_sala = sorted({s["tipo_sala"] for s in d["salas"]} | {x["tipo_sala"] for x in d["disciplinas"]})
    ordem_dia = {dia: i for i, dia in enumerate(DIAS_SEMANA)}

    cursos = [
        (c["nome"], c["periodicidade"], int(c["duracao"]), c["status"], TIPO_PERIODO_ORDINAL[c["tipo_periodo_atividade"]])
        for c in d["cursos"]
    ]
    periodos = [
        (int(p["ano"]), int(p["periodo"]), TIPO_PERIODO_ORDINAL[p["tipo_periodo_atividade_quadro"]],
         p["data_inicio"], p["data_fim"], p["status"])
        for p in d["periodos"]
    ]
    for p in d["periodos"]:
        if int(p["tipo_ordinal"]) != TIPO_PERIODO_ORDINAL[p["tipo_periodo_atividade_quadro"]]:
            raise ValueError(f"periodos.csv: tipo_ordinal incoerente em {p}")
    blocos = sorted(
        ((b["hora_inicio"], b["hora_fim"], int(b["duracao"])) for b in d["blocos"]),
        key=lambda b: (b[0], b[1]),
    )
    salas = sorted(((s["codigo"], s["tipo_sala"], int(s["capacidade"])) for s in d["salas"]), key=lambda s: s[0])
    professores = sorted(
        ((p["nome"], p["email"], p["cidade"] or None, p["status"]) for p in d["professores"]), key=lambda p: p[1]
    )
    cores = calcular_cores(d)
    disciplinas = sorted(
        (
            (x["cod_disciplina"], x["nome"], int(x["carga_horaria"]), x["tipo_disciplina"], int(x["periodo"]),
             x["modalidade"] or None, x["curso"], x["tipo_sala"], cores[x["cod_disciplina"]])
            for x in d["disciplinas"]
        ),
        key=lambda x: x[0],
    )
    turmas = [
        (t["curso"], int(t["ano"]), int(t["periodo"]), f"{t['periodo']}/{t['ano']}", int(t["numero_alunos"]), "ATIVO")
        for t in d["turmas"]
    ]
    for t in d["turmas"]:
        if t["codigo"] != f"{t['periodo']}/{t['ano']}":
            raise ValueError(f"turmas.csv: código '{t['codigo']}' fora do padrão <periodo>/<ano>")
    quadros = [
        (t["curso"], int(t["ano"]), int(t["periodo"]),
         int(periodo_do_curso(d, t["curso"])["ano"]), int(periodo_do_curso(d, t["curso"])["periodo"]),
         TIPO_PERIODO_ORDINAL[periodo_do_curso(d, t["curso"])["tipo_periodo_atividade_quadro"]])
        for t in d["turmas"]
    ]
    prof_disc = sorted({(v["email_professor"], v["cod_disciplina"]) for v in d["professor_disciplina"]})
    disponibilidade = [(e, dia, ini, fim) for e, dia, ini, fim, _ in calcular_disponibilidade(d)]
    aulas = sorted(
        (
            (a["curso"], int(d["turma_por_chave"][(a["curso"], a["turma_periodo"])]["ano"]), int(a["turma_periodo"]),
             a["dia"], a["inicio"], a["fim"], a["cod_disciplina"], a["sala"], a["email_professor"])
            for a in d["aulas"]
        ),
        key=lambda a: (a[0], a[2], ordem_dia[a[3]], a[4], a[5]),
    )
    usuarios = sorted(
        ((u["nome"], u["email"], hash_senha(u["email"], u[SENHA_PADRAO_COLUNA]), u["status"], u["tipo_usuario"], u["curso"])
         for u in d["coordenadores"]),
        key=lambda u: u[1],
    )
    recursos_sala = [(s, int(d["sala_por_codigo"][s]["capacidade"])) for s in SALAS_COM_COMPUTADORES]

    n_aulas = len(aulas)
    partes: list[str] = []
    add = partes.append

    add(f"""-- ===========================================================================
-- seed.sql — Seed de demonstração do GINI (Fatec Itu, 1º semestre de 2026)
--
-- ARQUIVO GERADO por seeds/demo-2026-1/gerar_seed.py a partir de dados/*.csv.
-- NÃO EDITE À MÃO: altere os CSVs (fonte canônica) e gere de novo.
--
-- Alvo: PostgreSQL 17 com o schema das migrations V1_0_0..V1_0_9 do backend
-- (branch dev). Aplicação recomendada: scripts/seed-db.sh <staging|production>.
--
-- Propriedades:
--   * uma única transação; qualquer erro desfaz tudo (ON_ERROR_STOP);
--   * idempotente: cada INSERT só grava o que falta, comparando pela chave
--     natural (várias tabelas não têm UNIQUE, então ON CONFLICT não serve);
--   * nenhum ID fixo: todo id é resolvido por subselect da chave natural;
--   * pré-checagens abortam com RAISE EXCEPTION antes de inserir;
--   * pós-checagens conferem as regras de alocação antes do COMMIT;
--   * com a variável psql seed_dry_run definida (-v seed_dry_run=1) termina em
--     ROLLBACK em vez de COMMIT.
--
-- Conteúdo: {len(cursos)} cursos, {len(periodos)} períodos, {len(blocos)} blocos, {len(salas)} salas,
-- {len(turmas)} turmas, {len(disciplinas)} disciplinas, {len(professores)} professores, {len(prof_disc)} vínculos,
-- {len(disponibilidade)} disponibilidades, {len(quadros)} quadros, {n_aulas} alocações e {len(usuarios)} coordenadores.
-- Não cria historico_versao_alocacao e não toca no usuário administrador (V1_0_1).
-- ===========================================================================

\\set ON_ERROR_STOP on
\\set QUIET on
\\pset footer off

BEGIN;

SET LOCAL client_min_messages = notice;
SET LOCAL lock_timeout = '15s';

-- ---------------------------------------------------------------------------
-- Pré-checagem 1: schema do backend aplicado pelo Flyway até {VERSAO_FLYWAY_MINIMA}
-- ---------------------------------------------------------------------------
DO $pre_flyway$
BEGIN
    IF to_regclass('flyway_schema_history') IS NULL THEN
        RAISE EXCEPTION 'SEED ABORTADO: tabela flyway_schema_history não existe. Suba o backend (Flyway) antes do seed.';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM flyway_schema_history
        WHERE version = '{VERSAO_FLYWAY_MINIMA}' AND success
    ) THEN
        RAISE EXCEPTION 'SEED ABORTADO: a migration {VERSAO_FLYWAY_MINIMA} não consta como aplicada com sucesso em flyway_schema_history.';
    END IF;
END
$pre_flyway$;

-- Bloqueia escritas concorrentes (o backend continua lendo) para que as
-- pré-checagens continuem válidas até o COMMIT.
LOCK TABLE tipo_sala, tipo_recurso, recurso, recurso_sala, curso, professor,
           bloco_horario, sala, disciplina, turma, periodo_atividade_quadro,
           quadro_horario, professor_disciplina, disponibilidade_professor,
           alocacao, usuario
    IN SHARE ROW EXCLUSIVE MODE;
""")

    add("""-- ---------------------------------------------------------------------------
-- Dados do seed em tabelas temporárias (somem no fim da transação)
-- ---------------------------------------------------------------------------
""")
    add(tabela_temporaria("seed_tipo_sala", "nome TEXT NOT NULL", [(t,) for t in tipos_sala]))
    add(tabela_temporaria(
        "seed_curso",
        "nome TEXT NOT NULL,\nperiodicidade TEXT NOT NULL,\nduracao INTEGER NOT NULL,\nstatus TEXT NOT NULL,\ntipo_periodo SMALLINT NOT NULL",
        cursos))
    add(tabela_temporaria(
        "seed_periodo",
        "ano INTEGER NOT NULL,\nperiodo INTEGER NOT NULL,\ntipo SMALLINT NOT NULL,\ndata_inicio DATE NOT NULL,\ndata_fim DATE NOT NULL,\nstatus TEXT NOT NULL",
        periodos))
    add(tabela_temporaria(
        "seed_bloco", "hora_inicio TIME(0) NOT NULL,\nhora_fim TIME(0) NOT NULL,\nduracao INTEGER NOT NULL", blocos))
    add(tabela_temporaria(
        "seed_sala", "codigo TEXT NOT NULL,\ntipo_sala TEXT NOT NULL,\ncapacidade INTEGER NOT NULL", salas))
    add(tabela_temporaria(
        "seed_professor", "nome TEXT NOT NULL,\nemail TEXT NOT NULL,\ncidade TEXT,\nstatus TEXT NOT NULL", professores))
    add(tabela_temporaria(
        "seed_disciplina",
        "cod TEXT NOT NULL,\nnome TEXT NOT NULL,\ncarga_horaria INTEGER NOT NULL,\ntipo_disciplina TEXT NOT NULL,\n"
        "periodo INTEGER NOT NULL,\nmodalidade TEXT,\ncurso TEXT NOT NULL,\ntipo_sala TEXT NOT NULL,\ncor TEXT NOT NULL",
        disciplinas))
    add(tabela_temporaria(
        "seed_turma",
        "curso TEXT NOT NULL,\nano INTEGER NOT NULL,\nperiodo INTEGER NOT NULL,\ncodigo TEXT NOT NULL,\nnumero_alunos INTEGER NOT NULL,\nstatus TEXT NOT NULL",
        turmas))
    add(tabela_temporaria(
        "seed_quadro",
        "curso TEXT NOT NULL,\nturma_ano INTEGER NOT NULL,\nturma_periodo INTEGER NOT NULL,\n"
        "pa_ano INTEGER NOT NULL,\npa_periodo INTEGER NOT NULL,\npa_tipo SMALLINT NOT NULL",
        quadros))
    add(tabela_temporaria("seed_professor_disciplina", "email TEXT NOT NULL,\ncod TEXT NOT NULL", prof_disc))
    add(tabela_temporaria(
        "seed_disponibilidade",
        "email TEXT NOT NULL,\ndia TEXT NOT NULL,\nhora_inicio TIME(0) NOT NULL,\nhora_fim TIME(0) NOT NULL",
        disponibilidade))
    add(tabela_temporaria(
        "seed_aula",
        "curso TEXT NOT NULL,\nturma_ano INTEGER NOT NULL,\nturma_periodo INTEGER NOT NULL,\ndia TEXT NOT NULL,\n"
        "hora_inicio TIME(0) NOT NULL,\nhora_fim TIME(0) NOT NULL,\ncod TEXT NOT NULL,\nsala TEXT NOT NULL,\nemail TEXT NOT NULL",
        aulas))
    add(tabela_temporaria(
        "seed_usuario",
        "nome TEXT NOT NULL,\nemail TEXT NOT NULL,\nsenha TEXT NOT NULL,\nstatus TEXT NOT NULL,\ntipo_usuario TEXT NOT NULL,\ncurso TEXT NOT NULL",
        usuarios))
    add(tabela_temporaria("seed_recurso_sala", "sala TEXT NOT NULL,\nquantidade INTEGER NOT NULL", recursos_sala))

    add(PRE_CHECAGENS)
    add(INSERCOES)
    add(POS_CHECAGENS.replace("@N_AULAS@", str(n_aulas)))
    add(FINAL)
    return "".join(p if p.endswith("\n") else p + "\n" for p in partes)


# --------------------------------------------------------------------------- #
# Trechos SQL fixos
# --------------------------------------------------------------------------- #
PRE_CHECAGENS = r"""
-- ---------------------------------------------------------------------------
-- Pré-checagem 2: chaves naturais duplicadas no banco (o subselect de id
-- falharia com "more than one row" sem dizer o motivo)
-- ---------------------------------------------------------------------------
DO $pre_duplicadas$
DECLARE
    v_lista TEXT;
BEGIN
    SELECT string_agg(item, E'\n' ORDER BY item) INTO v_lista FROM (
        SELECT format('  sala.codigo = %L (%s registros)', s.codigo, count(*)) AS item
        FROM sala s JOIN seed_sala x ON x.codigo = s.codigo
        GROUP BY s.codigo HAVING count(*) > 1
        UNION ALL
        SELECT format('  bloco_horario %s-%s (%s registros)', b.hora_inicio, b.hora_fim, count(*))
        FROM bloco_horario b JOIN seed_bloco x ON x.hora_inicio = b.hora_inicio AND x.hora_fim = b.hora_fim
        GROUP BY b.hora_inicio, b.hora_fim HAVING count(*) > 1
        UNION ALL
        SELECT format('  quadro_horario versão 1 da turma %s %s/%s (%s registros)', c.nome, t.periodo, t.ano, count(*))
        FROM quadro_horario q
        JOIN turma t ON t.id_turma = q.id_turma
        JOIN curso c ON c.id_curso = t.id_curso
        JOIN seed_quadro x ON x.curso = c.nome AND x.turma_ano = t.ano AND x.turma_periodo = t.periodo
        JOIN periodo_atividade_quadro pa ON pa.id_periodo_atividade_quadro = q.id_periodo_atividade_quadro
             AND pa.ano = x.pa_ano AND pa.periodo = x.pa_periodo AND pa.tipo_periodo_atividade_quadro = x.pa_tipo
        WHERE q.versao = 1
        GROUP BY c.nome, t.periodo, t.ano HAVING count(*) > 1
    ) d;
    IF v_lista IS NOT NULL THEN
        RAISE EXCEPTION E'SEED ABORTADO: chave natural duplicada no banco:\n%', v_lista;
    END IF;
END
$pre_duplicadas$;

-- ---------------------------------------------------------------------------
-- Pré-checagem 3: período de atividade existente e INATIVO
-- ---------------------------------------------------------------------------
DO $pre_periodo$
DECLARE
    v_lista TEXT;
BEGIN
    SELECT string_agg(format('  %s/%s tipo %s', pa.ano, pa.periodo, pa.tipo_periodo_atividade_quadro), E'\n')
      INTO v_lista
    FROM periodo_atividade_quadro pa
    JOIN seed_periodo x ON x.ano = pa.ano AND x.periodo = pa.periodo AND x.tipo = pa.tipo_periodo_atividade_quadro
    WHERE pa.status <> 'ATIVO';
    IF v_lista IS NOT NULL THEN
        RAISE EXCEPTION E'SEED ABORTADO: período de atividade do seed já existe e não está ATIVO:\n%', v_lista;
    END IF;
END
$pre_periodo$;

-- ---------------------------------------------------------------------------
-- Pré-checagem 4: quadros das turmas do seed. Só é aceito o quadro versão 1
-- ATIVO (criado por uma execução anterior deste seed); outra versão ATIVA,
-- versão posterior ou versão 1 INATIVA abortam.
-- ---------------------------------------------------------------------------
DO $pre_quadro$
DECLARE
    v_lista TEXT;
BEGIN
    SELECT string_agg(format('  %s, turma %s/%s, período %s/%s tipo %s: quadro id %s versão %s %s',
                             c.nome, t.periodo, t.ano, pa.ano, pa.periodo, pa.tipo_periodo_atividade_quadro,
                             q.id_quadro_horario, q.versao, q.status),
                      E'\n' ORDER BY c.nome, t.periodo, q.versao)
      INTO v_lista
    FROM quadro_horario q
    JOIN turma t ON t.id_turma = q.id_turma
    JOIN curso c ON c.id_curso = t.id_curso
    JOIN periodo_atividade_quadro pa ON pa.id_periodo_atividade_quadro = q.id_periodo_atividade_quadro
    JOIN seed_quadro x ON x.curso = c.nome AND x.turma_ano = t.ano AND x.turma_periodo = t.periodo
                      AND x.pa_ano = pa.ano AND x.pa_periodo = pa.periodo AND x.pa_tipo = pa.tipo_periodo_atividade_quadro
    WHERE (q.status = 'ATIVO' AND q.versao <> 1)
       OR q.versao > 1
       OR (q.versao = 1 AND q.status <> 'ATIVO');
    IF v_lista IS NOT NULL THEN
        RAISE EXCEPTION E'SEED ABORTADO: já existe quadro que não é o quadro versão 1 ATIVO do seed:\n%', v_lista;
    END IF;
END
$pre_quadro$;

-- ---------------------------------------------------------------------------
-- Pré-checagem 5: alocações de OUTRA origem que conflitam com as aulas do
-- seed (mesma sala, professor ou turma, mesmo dia, horários sobrepostos).
-- É do seed a alocação que está no quadro versão 1 da turma, no período do
-- seed, e ocupa o mesmo dia e bloco de uma aula do seed. Como no backend, só
-- contam alocações de quadros ATIVOS cujo período se sobrepõe em datas ao
-- período da aula do seed (versões inativas e outros semestres não ocupam).
-- ---------------------------------------------------------------------------
DO $pre_conflitos$
DECLARE
    v_total INTEGER;
    v_lista TEXT;
BEGIN
    WITH existente AS (
        SELECT a.id_alocacao, a.dia_semana, b.hora_inicio, b.hora_fim,
               s.codigo AS sala, p.email, c.nome AS curso, t.ano AS turma_ano, t.periodo AS turma_periodo,
               q.versao, q.id_turma AS quadro_turma, pa.ano AS pa_ano, pa.periodo AS pa_periodo,
               pa.tipo_periodo_atividade_quadro AS pa_tipo, pa.data_inicio AS pa_inicio, pa.data_fim AS pa_fim
        FROM alocacao a
        JOIN bloco_horario b ON b.id_bloco_horario = a.id_bloco_horario
        JOIN sala s ON s.id_sala = a.id_sala
        JOIN professor p ON p.id_professor = a.id_professor
        JOIN turma t ON t.id_turma = a.id_turma
        JOIN curso c ON c.id_curso = t.id_curso
        JOIN quadro_horario q ON q.id_quadro_horario = a.id_quadro_horario
        JOIN periodo_atividade_quadro pa ON pa.id_periodo_atividade_quadro = q.id_periodo_atividade_quadro
        WHERE q.status = 'ATIVO'
    ),
    outra_origem AS (
        SELECT e.* FROM existente e
        WHERE NOT EXISTS (
            SELECT 1 FROM seed_aula sa
            JOIN seed_quadro sq ON sq.curso = sa.curso AND sq.turma_ano = sa.turma_ano AND sq.turma_periodo = sa.turma_periodo
            WHERE e.versao = 1 AND e.quadro_turma IS NOT NULL
              AND sa.curso = e.curso AND sa.turma_ano = e.turma_ano AND sa.turma_periodo = e.turma_periodo
              AND sq.pa_ano = e.pa_ano AND sq.pa_periodo = e.pa_periodo AND sq.pa_tipo = e.pa_tipo
              AND sa.dia = e.dia_semana AND sa.hora_inicio = e.hora_inicio AND sa.hora_fim = e.hora_fim
        )
    ),
    conflito AS (
        SELECT format('  alocação id %s (%s %s-%s, %s %s/%s, sala %s, %s) x aula do seed (%s %s/%s %s-%s, %s, sala %s, %s): %s',
                      o.id_alocacao, o.dia_semana, o.hora_inicio, o.hora_fim, o.curso, o.turma_periodo, o.turma_ano,
                      o.sala, o.email, sa.curso, sa.turma_periodo, sa.turma_ano, sa.hora_inicio, sa.hora_fim,
                      sa.cod, sa.sala, sa.email, motivo.m) AS item
        FROM outra_origem o
        JOIN seed_aula sa ON sa.dia = o.dia_semana
                         AND sa.hora_inicio < o.hora_fim AND o.hora_inicio < sa.hora_fim
        JOIN seed_quadro sq ON sq.curso = sa.curso AND sq.turma_ano = sa.turma_ano AND sq.turma_periodo = sa.turma_periodo
        JOIN seed_periodo sp ON sp.ano = sq.pa_ano AND sp.periodo = sq.pa_periodo AND sp.tipo = sq.pa_tipo
                            AND (o.pa_inicio IS NULL OR o.pa_inicio <= sp.data_fim)
                            AND (o.pa_fim IS NULL OR o.pa_fim >= sp.data_inicio)
        CROSS JOIN LATERAL (VALUES
            (CASE WHEN sa.sala = o.sala THEN 'mesma sala' END),
            (CASE WHEN sa.email = o.email THEN 'mesmo professor' END),
            (CASE WHEN sa.curso = o.curso AND sa.turma_ano = o.turma_ano AND sa.turma_periodo = o.turma_periodo
                  THEN 'mesma turma' END)
        ) AS motivo(m)
        WHERE motivo.m IS NOT NULL
    )
    SELECT count(*), string_agg(item, E'\n' ORDER BY item) INTO v_total, v_lista
    FROM (SELECT item FROM conflito ORDER BY item) c;

    IF v_total > 0 THEN
        RAISE EXCEPTION E'SEED ABORTADO: % conflito(s) com alocações já existentes fora deste seed:\n%', v_total, v_lista
            USING HINT = 'Remova ou mova essas alocações (ou restaure o backup) e rode o seed de novo.';
    END IF;
END
$pre_conflitos$;
"""

INSERCOES = r"""
-- ---------------------------------------------------------------------------
-- Inserções (cada uma grava só o que falta pela chave natural)
-- ---------------------------------------------------------------------------
\set QUIET off
\echo
\echo '== Inserções (INSERT 0 n = linhas novas; 0 = já existiam)'

\echo 'tipo_sala'
INSERT INTO tipo_sala (nome)
SELECT x.nome FROM seed_tipo_sala x
WHERE NOT EXISTS (SELECT 1 FROM tipo_sala t WHERE t.nome = x.nome)
ORDER BY x.ord;

\echo 'tipo_recurso'
INSERT INTO tipo_recurso (nome)
SELECT 'Equipamento'
WHERE NOT EXISTS (SELECT 1 FROM tipo_recurso t WHERE t.nome = 'Equipamento');

\echo 'recurso'
INSERT INTO recurso (nome, id_tipo_recurso)
SELECT 'Computador desktop', (SELECT t.id_tipo_recurso FROM tipo_recurso t WHERE t.nome = 'Equipamento')
WHERE NOT EXISTS (SELECT 1 FROM recurso r WHERE r.nome = 'Computador desktop');

\echo 'curso'
INSERT INTO curso (nome, periodicidade, duracao, status)
SELECT x.nome, x.periodicidade, x.duracao, x.status FROM seed_curso x
WHERE NOT EXISTS (SELECT 1 FROM curso c WHERE c.nome = x.nome)
ORDER BY x.ord;

\echo 'professor'
INSERT INTO professor (nome, email, cidade, status)
SELECT x.nome, x.email, x.cidade, x.status FROM seed_professor x
WHERE NOT EXISTS (SELECT 1 FROM professor p WHERE p.email = x.email)
ORDER BY x.ord;

\echo 'bloco_horario'
INSERT INTO bloco_horario (duracao, hora_inicio, hora_fim)
SELECT x.duracao, x.hora_inicio, x.hora_fim FROM seed_bloco x
WHERE NOT EXISTS (SELECT 1 FROM bloco_horario b WHERE b.hora_inicio = x.hora_inicio AND b.hora_fim = x.hora_fim)
ORDER BY x.ord;

\echo 'sala'
INSERT INTO sala (codigo, capacidade, id_tipo_sala)
SELECT x.codigo, x.capacidade, (SELECT t.id_tipo_sala FROM tipo_sala t WHERE t.nome = x.tipo_sala)
FROM seed_sala x
WHERE NOT EXISTS (SELECT 1 FROM sala s WHERE s.codigo = x.codigo)
ORDER BY x.ord;

\echo 'recurso_sala'
INSERT INTO recurso_sala (quantidade, id_recurso, id_sala)
SELECT y.quantidade, y.id_recurso, y.id_sala
FROM (
    SELECT x.ord, x.quantidade,
           (SELECT r.id_recurso FROM recurso r WHERE r.nome = 'Computador desktop') AS id_recurso,
           (SELECT s.id_sala FROM sala s WHERE s.codigo = x.sala) AS id_sala
    FROM seed_recurso_sala x
) y
WHERE NOT EXISTS (SELECT 1 FROM recurso_sala rs WHERE rs.id_sala = y.id_sala AND rs.id_recurso = y.id_recurso)
ORDER BY y.ord;

\echo 'disciplina'
INSERT INTO disciplina (nome, carga_horaria, tipo_disciplina, periodo, modalidade, cod_disciplina, cor, id_curso, id_tipo_sala)
SELECT x.nome, x.carga_horaria, x.tipo_disciplina, x.periodo, x.modalidade, x.cod, x.cor,
       (SELECT c.id_curso FROM curso c WHERE c.nome = x.curso),
       (SELECT t.id_tipo_sala FROM tipo_sala t WHERE t.nome = x.tipo_sala)
FROM seed_disciplina x
WHERE NOT EXISTS (SELECT 1 FROM disciplina d WHERE d.cod_disciplina = x.cod)
ORDER BY x.ord;

\echo 'turma'
INSERT INTO turma (codigo, periodo, ano, numero_alunos, id_curso, status)
SELECT y.codigo, y.periodo, y.ano, y.numero_alunos, y.id_curso, y.status
FROM (
    SELECT x.*, (SELECT c.id_curso FROM curso c WHERE c.nome = x.curso) AS id_curso FROM seed_turma x
) y
WHERE NOT EXISTS (SELECT 1 FROM turma t WHERE t.id_curso = y.id_curso AND t.ano = y.ano AND t.periodo = y.periodo)
ORDER BY y.ord;

\echo 'periodo_atividade_quadro'
INSERT INTO periodo_atividade_quadro (ano, periodo, data_inicio, data_fim, status, tipo_periodo_atividade_quadro)
SELECT x.ano, x.periodo, x.data_inicio, x.data_fim, x.status, x.tipo FROM seed_periodo x
WHERE NOT EXISTS (
    SELECT 1 FROM periodo_atividade_quadro p
    WHERE p.ano = x.ano AND p.periodo = x.periodo AND p.tipo_periodo_atividade_quadro = x.tipo
)
ORDER BY x.ord;

\echo 'quadro_horario'
INSERT INTO quadro_horario (versao, data_criacao, status, id_curso, id_turma, id_periodo_atividade_quadro)
SELECT 1, TIMESTAMP '2026-01-26 08:00:00', 'ATIVO', y.id_curso, y.id_turma, y.id_periodo
FROM (
    SELECT x.ord,
           (SELECT c.id_curso FROM curso c WHERE c.nome = x.curso) AS id_curso,
           (SELECT t.id_turma FROM turma t
             WHERE t.id_curso = (SELECT c.id_curso FROM curso c WHERE c.nome = x.curso)
               AND t.ano = x.turma_ano AND t.periodo = x.turma_periodo) AS id_turma,
           (SELECT p.id_periodo_atividade_quadro FROM periodo_atividade_quadro p
             WHERE p.ano = x.pa_ano AND p.periodo = x.pa_periodo AND p.tipo_periodo_atividade_quadro = x.pa_tipo) AS id_periodo
    FROM seed_quadro x
) y
WHERE NOT EXISTS (
    SELECT 1 FROM quadro_horario q
    WHERE q.id_turma = y.id_turma AND q.id_periodo_atividade_quadro = y.id_periodo AND q.versao = 1
)
ORDER BY y.ord;

\echo 'professor_disciplina'
INSERT INTO professor_disciplina (id_professor, id_disciplina)
SELECT y.id_professor, y.id_disciplina
FROM (
    SELECT x.ord,
           (SELECT p.id_professor FROM professor p WHERE p.email = x.email) AS id_professor,
           (SELECT d.id_disciplina FROM disciplina d WHERE d.cod_disciplina = x.cod) AS id_disciplina
    FROM seed_professor_disciplina x
) y
WHERE NOT EXISTS (
    SELECT 1 FROM professor_disciplina pd WHERE pd.id_professor = y.id_professor AND pd.id_disciplina = y.id_disciplina
)
ORDER BY y.ord;

\echo 'disponibilidade_professor'
INSERT INTO disponibilidade_professor (id_professor, id_bloco_horario, dia_semana)
SELECT y.id_professor, y.id_bloco, y.dia
FROM (
    SELECT x.ord, x.dia,
           (SELECT p.id_professor FROM professor p WHERE p.email = x.email) AS id_professor,
           (SELECT b.id_bloco_horario FROM bloco_horario b
             WHERE b.hora_inicio = x.hora_inicio AND b.hora_fim = x.hora_fim) AS id_bloco
    FROM seed_disponibilidade x
) y
WHERE NOT EXISTS (
    SELECT 1 FROM disponibilidade_professor dp
    WHERE dp.id_professor = y.id_professor AND dp.dia_semana = y.dia AND dp.id_bloco_horario = y.id_bloco
)
ORDER BY y.ord;

\echo 'alocacao'
INSERT INTO alocacao (dia_semana, id_bloco_horario, id_disciplina, id_professor, id_quadro_horario, id_sala, id_turma)
SELECT z.dia, z.id_bloco, z.id_disciplina, z.id_professor, z.id_quadro, z.id_sala, z.id_turma
FROM (
    SELECT y.*,
           (SELECT q.id_quadro_horario FROM quadro_horario q
             WHERE q.id_turma = y.id_turma AND q.versao = 1
               AND q.id_periodo_atividade_quadro = (
                   SELECT p.id_periodo_atividade_quadro FROM periodo_atividade_quadro p
                   JOIN seed_quadro sq ON sq.pa_ano = p.ano AND sq.pa_periodo = p.periodo
                                      AND sq.pa_tipo = p.tipo_periodo_atividade_quadro
                   WHERE sq.curso = y.curso AND sq.turma_ano = y.turma_ano AND sq.turma_periodo = y.turma_periodo)
           ) AS id_quadro
    FROM (
        SELECT x.ord, x.curso, x.turma_ano, x.turma_periodo, x.dia,
               (SELECT b.id_bloco_horario FROM bloco_horario b
                 WHERE b.hora_inicio = x.hora_inicio AND b.hora_fim = x.hora_fim) AS id_bloco,
               (SELECT d.id_disciplina FROM disciplina d WHERE d.cod_disciplina = x.cod) AS id_disciplina,
               (SELECT p.id_professor FROM professor p WHERE p.email = x.email) AS id_professor,
               (SELECT s.id_sala FROM sala s WHERE s.codigo = x.sala) AS id_sala,
               (SELECT t.id_turma FROM turma t
                 WHERE t.id_curso = (SELECT c.id_curso FROM curso c WHERE c.nome = x.curso)
                   AND t.ano = x.turma_ano AND t.periodo = x.turma_periodo) AS id_turma
        FROM seed_aula x
    ) y
) z
WHERE NOT EXISTS (
    SELECT 1 FROM alocacao a
    WHERE a.id_quadro_horario = z.id_quadro AND a.dia_semana = z.dia AND a.id_bloco_horario = z.id_bloco
)
ORDER BY z.ord;

\echo 'usuario (coordenadores)'
INSERT INTO usuario (nome, email, senha, status, tipo_usuario, id_curso)
SELECT x.nome, x.email, x.senha, x.status, x.tipo_usuario, (SELECT c.id_curso FROM curso c WHERE c.nome = x.curso)
FROM seed_usuario x
WHERE NOT EXISTS (SELECT 1 FROM usuario u WHERE u.email = x.email)
ORDER BY x.ord;
\set QUIET on
"""

POS_CHECAGENS = r"""
-- ---------------------------------------------------------------------------
-- Pós-checagens: as regras de alocação valem para tudo o que envolve o seed.
-- Qualquer violação aborta e desfaz a transação inteira.
-- ---------------------------------------------------------------------------
DO $pos$
DECLARE
    v_n INTEGER;
    v_lista TEXT;
BEGIN
    -- Todas as aulas do seed estão gravadas (chave natural: quadro, dia, bloco).
    SELECT count(*) INTO v_n
    FROM seed_aula x
    JOIN curso c ON c.nome = x.curso
    JOIN turma t ON t.id_curso = c.id_curso AND t.ano = x.turma_ano AND t.periodo = x.turma_periodo
    JOIN seed_quadro sq ON sq.curso = x.curso AND sq.turma_ano = x.turma_ano AND sq.turma_periodo = x.turma_periodo
    JOIN periodo_atividade_quadro pa ON pa.ano = sq.pa_ano AND pa.periodo = sq.pa_periodo
                                    AND pa.tipo_periodo_atividade_quadro = sq.pa_tipo
    JOIN quadro_horario q ON q.id_turma = t.id_turma AND q.id_periodo_atividade_quadro = pa.id_periodo_atividade_quadro
                         AND q.versao = 1 AND q.status = 'ATIVO'
    JOIN bloco_horario b ON b.hora_inicio = x.hora_inicio AND b.hora_fim = x.hora_fim
    WHERE EXISTS (SELECT 1 FROM alocacao a
                  WHERE a.id_quadro_horario = q.id_quadro_horario AND a.dia_semana = x.dia
                    AND a.id_bloco_horario = b.id_bloco_horario);
    IF v_n <> @N_AULAS@ THEN
        RAISE EXCEPTION 'SEED ABORTADO (pós-checagem): % de @N_AULAS@ aulas do seed encontradas no banco.', v_n;
    END IF;

    -- Conflitos por sobreposição real de horário (sala, professor ou turma),
    -- em qualquer alocação que envolva uma sala, professor ou turma do seed.
    -- Como no backend, só entre quadros ATIVOS com períodos sobrepostos.
    WITH al AS (
        SELECT a.id_alocacao, a.dia_semana, b.hora_inicio, b.hora_fim, a.id_sala, a.id_professor, a.id_turma,
               pa.data_inicio AS pa_inicio, pa.data_fim AS pa_fim
        FROM alocacao a
        JOIN bloco_horario b ON b.id_bloco_horario = a.id_bloco_horario
        JOIN quadro_horario q ON q.id_quadro_horario = a.id_quadro_horario
        JOIN periodo_atividade_quadro pa ON pa.id_periodo_atividade_quadro = q.id_periodo_atividade_quadro
        WHERE q.status = 'ATIVO'
    ),
    do_seed AS (
        SELECT al.* FROM al
        WHERE al.id_sala IN (SELECT s.id_sala FROM sala s JOIN seed_sala x ON x.codigo = s.codigo)
           OR al.id_professor IN (SELECT p.id_professor FROM professor p JOIN seed_professor x ON x.email = p.email)
           OR al.id_turma IN (SELECT t.id_turma FROM turma t JOIN curso c ON c.id_curso = t.id_curso
                              JOIN seed_turma x ON x.curso = c.nome AND x.ano = t.ano AND x.periodo = t.periodo)
    )
    SELECT count(*), string_agg(format('  alocações %s e %s (%s)', a1.id_alocacao, a2.id_alocacao,
                                       concat_ws(', ',
                                           CASE WHEN a1.id_sala = a2.id_sala THEN 'sala' END,
                                           CASE WHEN a1.id_professor = a2.id_professor THEN 'professor' END,
                                           CASE WHEN a1.id_turma = a2.id_turma THEN 'turma' END)), E'\n')
      INTO v_n, v_lista
    FROM do_seed a1
    JOIN al a2 ON a2.id_alocacao > a1.id_alocacao AND a2.dia_semana = a1.dia_semana
              AND a1.hora_inicio < a2.hora_fim AND a2.hora_inicio < a1.hora_fim
              AND (a1.pa_inicio IS NULL OR a2.pa_fim IS NULL OR a1.pa_inicio <= a2.pa_fim)
              AND (a2.pa_inicio IS NULL OR a1.pa_fim IS NULL OR a2.pa_inicio <= a1.pa_fim)
              AND (a1.id_sala = a2.id_sala OR a1.id_professor = a2.id_professor OR a1.id_turma = a2.id_turma);
    IF v_n > 0 THEN
        RAISE EXCEPTION E'SEED ABORTADO (pós-checagem): % conflito(s) de horário:\n%', v_n, v_lista;
    END IF;

    -- Regras por alocação nos quadros do seed: disponibilidade, vínculo
    -- professor-disciplina, tipo de sala, capacidade e coerência de curso.
    WITH quadros_seed AS (
        SELECT q.id_quadro_horario
        FROM seed_quadro sq
        JOIN curso c ON c.nome = sq.curso
        JOIN turma t ON t.id_curso = c.id_curso AND t.ano = sq.turma_ano AND t.periodo = sq.turma_periodo
        JOIN periodo_atividade_quadro pa ON pa.ano = sq.pa_ano AND pa.periodo = sq.pa_periodo
                                        AND pa.tipo_periodo_atividade_quadro = sq.pa_tipo
        JOIN quadro_horario q ON q.id_turma = t.id_turma AND q.id_periodo_atividade_quadro = pa.id_periodo_atividade_quadro
                             AND q.versao = 1
    ),
    problema AS (
        SELECT a.id_alocacao, m.motivo
        FROM alocacao a
        JOIN quadro_horario q ON q.id_quadro_horario = a.id_quadro_horario
        JOIN turma t ON t.id_turma = a.id_turma
        JOIN disciplina d ON d.id_disciplina = a.id_disciplina
        JOIN sala s ON s.id_sala = a.id_sala
        CROSS JOIN LATERAL (VALUES
            (CASE WHEN NOT EXISTS (SELECT 1 FROM disponibilidade_professor dp
                                   WHERE dp.id_professor = a.id_professor AND dp.dia_semana = a.dia_semana
                                     AND dp.id_bloco_horario = a.id_bloco_horario)
                  THEN 'sem disponibilidade do professor' END),
            (CASE WHEN NOT EXISTS (SELECT 1 FROM professor_disciplina pd
                                   WHERE pd.id_professor = a.id_professor AND pd.id_disciplina = a.id_disciplina)
                  THEN 'professor sem vínculo com a disciplina' END),
            (CASE WHEN d.id_tipo_sala <> s.id_tipo_sala THEN 'tipo de sala incompatível' END),
            (CASE WHEN s.capacidade < t.numero_alunos THEN 'capacidade insuficiente' END),
            (CASE WHEN q.id_curso <> t.id_curso OR d.id_curso <> t.id_curso THEN 'curso incoerente' END),
            (CASE WHEN q.id_turma <> a.id_turma THEN 'turma diferente da turma do quadro' END)
        ) AS m(motivo)
        WHERE a.id_quadro_horario IN (SELECT id_quadro_horario FROM quadros_seed)
          AND m.motivo IS NOT NULL
    )
    SELECT count(*), string_agg(format('  alocação %s: %s', id_alocacao, motivo), E'\n' ORDER BY id_alocacao)
      INTO v_n, v_lista
    FROM problema;
    IF v_n > 0 THEN
        RAISE EXCEPTION E'SEED ABORTADO (pós-checagem): % violação(ões) de regra de alocação:\n%', v_n, v_lista;
    END IF;

    -- Um único quadro ATIVO por turma e período (o índice único da V1_0_6
    -- já garante; conferido aqui por clareza).
    SELECT count(*) INTO v_n FROM (
        SELECT id_turma, id_periodo_atividade_quadro FROM quadro_horario
        WHERE status = 'ATIVO' AND id_turma IS NOT NULL
        GROUP BY 1, 2 HAVING count(*) > 1
    ) d;
    IF v_n > 0 THEN
        RAISE EXCEPTION 'SEED ABORTADO (pós-checagem): % turma(s) com mais de um quadro ATIVO no mesmo período.', v_n;
    END IF;
END
$pos$;
"""

FINAL = r"""
-- ---------------------------------------------------------------------------
-- Resumo: linhas do seed presentes no banco x total da tabela
-- ---------------------------------------------------------------------------
\echo
\echo '== Resumo do seed (dentro da transação)'
SELECT r.tabela, r.no_seed, r.presentes_no_banco, r.total_na_tabela
FROM (
    SELECT 1 AS o, 'curso' AS tabela, (SELECT count(*) FROM seed_curso) AS no_seed,
           (SELECT count(*) FROM curso c WHERE c.nome IN (SELECT nome FROM seed_curso)) AS presentes_no_banco,
           (SELECT count(*) FROM curso) AS total_na_tabela
    UNION ALL SELECT 2, 'tipo_sala', (SELECT count(*) FROM seed_tipo_sala),
           (SELECT count(*) FROM tipo_sala t WHERE t.nome IN (SELECT nome FROM seed_tipo_sala)),
           (SELECT count(*) FROM tipo_sala)
    UNION ALL SELECT 3, 'sala', (SELECT count(*) FROM seed_sala),
           (SELECT count(*) FROM sala s WHERE s.codigo IN (SELECT codigo FROM seed_sala)),
           (SELECT count(*) FROM sala)
    UNION ALL SELECT 4, 'bloco_horario', (SELECT count(*) FROM seed_bloco),
           (SELECT count(*) FROM bloco_horario b JOIN seed_bloco x ON x.hora_inicio = b.hora_inicio AND x.hora_fim = b.hora_fim),
           (SELECT count(*) FROM bloco_horario)
    UNION ALL SELECT 5, 'professor', (SELECT count(*) FROM seed_professor),
           (SELECT count(*) FROM professor p WHERE p.email IN (SELECT email FROM seed_professor)),
           (SELECT count(*) FROM professor)
    UNION ALL SELECT 6, 'disciplina', (SELECT count(*) FROM seed_disciplina),
           (SELECT count(*) FROM disciplina d WHERE d.cod_disciplina IN (SELECT cod FROM seed_disciplina)),
           (SELECT count(*) FROM disciplina)
    UNION ALL SELECT 7, 'turma', (SELECT count(*) FROM seed_turma),
           (SELECT count(*) FROM turma t JOIN curso c ON c.id_curso = t.id_curso
              JOIN seed_turma x ON x.curso = c.nome AND x.ano = t.ano AND x.periodo = t.periodo),
           (SELECT count(*) FROM turma)
    UNION ALL SELECT 8, 'periodo_atividade_quadro', (SELECT count(*) FROM seed_periodo),
           (SELECT count(*) FROM periodo_atividade_quadro p
              JOIN seed_periodo x ON x.ano = p.ano AND x.periodo = p.periodo AND x.tipo = p.tipo_periodo_atividade_quadro),
           (SELECT count(*) FROM periodo_atividade_quadro)
    UNION ALL SELECT 9, 'quadro_horario', (SELECT count(*) FROM seed_quadro),
           (SELECT count(*) FROM quadro_horario q JOIN turma t ON t.id_turma = q.id_turma
              JOIN curso c ON c.id_curso = t.id_curso
              JOIN periodo_atividade_quadro p ON p.id_periodo_atividade_quadro = q.id_periodo_atividade_quadro
              JOIN seed_quadro x ON x.curso = c.nome AND x.turma_ano = t.ano AND x.turma_periodo = t.periodo
               AND x.pa_ano = p.ano AND x.pa_periodo = p.periodo AND x.pa_tipo = p.tipo_periodo_atividade_quadro
             WHERE q.versao = 1),
           (SELECT count(*) FROM quadro_horario)
    UNION ALL SELECT 10, 'professor_disciplina', (SELECT count(*) FROM seed_professor_disciplina),
           (SELECT count(*) FROM professor_disciplina pd JOIN professor p ON p.id_professor = pd.id_professor
              JOIN disciplina d ON d.id_disciplina = pd.id_disciplina
              JOIN seed_professor_disciplina x ON x.email = p.email AND x.cod = d.cod_disciplina),
           (SELECT count(*) FROM professor_disciplina)
    UNION ALL SELECT 11, 'disponibilidade_professor', (SELECT count(*) FROM seed_disponibilidade),
           (SELECT count(*) FROM disponibilidade_professor dp JOIN professor p ON p.id_professor = dp.id_professor
              JOIN bloco_horario b ON b.id_bloco_horario = dp.id_bloco_horario
              JOIN seed_disponibilidade x ON x.email = p.email AND x.dia = dp.dia_semana
               AND x.hora_inicio = b.hora_inicio AND x.hora_fim = b.hora_fim),
           (SELECT count(*) FROM disponibilidade_professor)
    UNION ALL SELECT 12, 'alocacao', (SELECT count(*) FROM seed_aula),
           (SELECT count(*) FROM alocacao a JOIN quadro_horario q ON q.id_quadro_horario = a.id_quadro_horario
              JOIN turma t ON t.id_turma = q.id_turma JOIN curso c ON c.id_curso = t.id_curso
              JOIN bloco_horario b ON b.id_bloco_horario = a.id_bloco_horario
              JOIN seed_aula x ON x.curso = c.nome AND x.turma_ano = t.ano AND x.turma_periodo = t.periodo
               AND x.dia = a.dia_semana AND x.hora_inicio = b.hora_inicio AND x.hora_fim = b.hora_fim
             WHERE q.versao = 1),
           (SELECT count(*) FROM alocacao)
    UNION ALL SELECT 13, 'tipo_recurso', 1,
           (SELECT count(*) FROM tipo_recurso WHERE nome = 'Equipamento'), (SELECT count(*) FROM tipo_recurso)
    UNION ALL SELECT 14, 'recurso', 1,
           (SELECT count(*) FROM recurso WHERE nome = 'Computador desktop'), (SELECT count(*) FROM recurso)
    UNION ALL SELECT 15, 'recurso_sala', (SELECT count(*) FROM seed_recurso_sala),
           (SELECT count(*) FROM recurso_sala rs JOIN sala s ON s.id_sala = rs.id_sala
              JOIN recurso r ON r.id_recurso = rs.id_recurso
              WHERE r.nome = 'Computador desktop' AND s.codigo IN (SELECT sala FROM seed_recurso_sala)),
           (SELECT count(*) FROM recurso_sala)
    UNION ALL SELECT 16, 'usuario', (SELECT count(*) FROM seed_usuario),
           (SELECT count(*) FROM usuario u WHERE u.email IN (SELECT email FROM seed_usuario)),
           (SELECT count(*) FROM usuario)
) r
ORDER BY r.o;

\if :{?seed_dry_run}
\echo '== DRY-RUN: ROLLBACK — nada foi gravado.'
ROLLBACK;
\else
COMMIT;
\echo '== COMMIT — seed aplicado.'
\endif
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--verificar", action="store_true",
                        help="não grava; sai com 1 se seed.sql não corresponde aos CSVs")
    args = parser.parse_args()

    conteudo = gerar_sql(carregar_dados())

    if args.verificar:
        atual = ARQUIVO_SEED.read_text(encoding="utf-8") if ARQUIVO_SEED.exists() else ""
        if atual != conteudo:
            print(f"DESATUALIZADO: {ARQUIVO_SEED} difere do que os CSVs geram. Rode gerar_seed.py.")
            return 1
        print(f"OK: {ARQUIVO_SEED.name} corresponde aos CSVs ({len(conteudo.encode('utf-8'))} bytes).")
        return 0

    ARQUIVO_SEED.write_text(conteudo, encoding="utf-8", newline="\n")
    print(f"Gerado {ARQUIVO_SEED} ({len(conteudo.encode('utf-8'))} bytes).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
