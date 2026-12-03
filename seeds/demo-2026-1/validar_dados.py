#!/usr/bin/env python3
"""
validar_dados.py — Confere os CSVs de dados/ contra as regras de alocação do
backend (ValidarAlocacaoUseCase e dependências, branch dev) antes de gerar o
seed. Só biblioteca padrão.

Uso:
    python3 seeds/demo-2026-1/validar_dados.py [DIRETORIO_DADOS]

DIRETORIO_DADOS é opcional (padrão: dados/ ao lado deste script); serve aos
testes de mutação do testar.sh.

Sai com 0 se não houver violação; com 1 e um relatório por regra, caso haja.

Regras reimplementadas (classe do backend entre parênteses):
  R01 integridade: referências entre CSVs e chaves naturais únicas
  R02 conflito de turma   (ValidarConflitoTurmaBlocoHorarioUseCase)
  R03 conflito de sala    (ValidarConflitoSalaBlocoHorarioUseCase)
  R04 conflito de professor (ValidarDisponibilidadeProfessorUseCase)
  R05 tipo de sala da disciplina = tipo da sala (ValidarDisciplinaTipoSalaUseCase)
  R06 capacidade da sala >= nº de alunos (ValidarCapacidadeSalaUseCase)
  R07 carga diária do professor <= 8h (ValidarCargaHorariaMaximaProfessorUseCase)
  R08 interjornada >= 11h, inclusive sábado -> segunda (idem)
  R09 soma semanal da disciplina no quadro <= carga_horaria x 60 min
      (ValidarCargaHorariaDisciplinaUseCase)
  R10 coerência de curso entre quadro, turma e disciplina
      (ValidarCoerenciaUseCase / ValidarReferenciasObrigatoriasAlocacaoUseCase)
  R11 vínculo professor <-> disciplina (ValidarVinculoProfessorDisciplinaUseCase)
  R12 disponibilidade do professor para cada aula
      (ValidarDisponibilidadeProfessorUseCase), usando a mesma disponibilidade
      que o gerar_seed.py grava
  R13 duplicidade de alocação (ValidarDuplicidadeAlocacaoUseCase) e chave
      natural do seed (quadro, dia, bloco)

Diferença intencional: o backend compara conflitos pelo id do bloco. Aqui a
comparação é pela SOBREPOSIÇÃO REAL de horário, porque há blocos de 45 e de
50 minutos que se sobrepõem (ex.: 07:40-08:30 e 07:50-08:35).
"""
from __future__ import annotations

import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gerar_seed import (  # noqa: E402
    DIAS_SEMANA,
    TIPO_PERIODO_ORDINAL,
    calcular_disponibilidade,
    carregar_dados,
    hora,
    minutos,
    periodo_do_curso,
)

LIMITE_DIARIO_MIN = 8 * 60
INTERJORNADA_MIN = 11 * 60
MINUTOS_POR_DIA = 24 * 60
STATUS_VALIDOS = {"ATIVO", "INATIVO"}


class Relatorio:
    def __init__(self) -> None:
        self.violacoes: dict[str, list[str]] = defaultdict(list)
        self.verificados: Counter = Counter()

    def checar(self, regra: str, ok: bool, mensagem: str) -> None:
        self.verificados[regra] += 1
        if not ok:
            self.violacoes[regra].append(mensagem)


def sobrepoe(a, b) -> bool:
    return a["dia"] == b["dia"] and a["ini"] < b["fim"] and b["ini"] < a["fim"]


def distancia_em_dias(anterior: str, atual: str) -> int:
    """Igual a ValidarCargaHorariaMaximaProfessorUseCase.distanciaEmDias."""
    d = DIAS_SEMANA.index(atual) - DIAS_SEMANA.index(anterior)
    return d if d > 0 else d + len(DIAS_SEMANA)


def validar(d: dict) -> Relatorio:
    r = Relatorio()

    # ------------------------------------------------------------------ R01
    def unicos(nome: str, linhas, chave) -> None:
        contagem = Counter(chave(x) for x in linhas)
        for k, n in sorted(contagem.items(), key=lambda kv: str(kv[0])):
            r.checar("R01", n == 1, f"{nome}: chave natural {k} repetida {n}x")

    unicos("cursos.csv (nome)", d["cursos"], lambda x: x["nome"])
    unicos("periodos.csv (ano, periodo, tipo)", d["periodos"],
           lambda x: (x["ano"], x["periodo"], x["tipo_periodo_atividade_quadro"]))
    unicos("blocos.csv (inicio, fim)", d["blocos"], lambda x: (x["hora_inicio"], x["hora_fim"]))
    unicos("salas.csv (codigo)", d["salas"], lambda x: x["codigo"])
    unicos("turmas.csv (curso, ano, periodo)", d["turmas"], lambda x: (x["curso"], x["ano"], x["periodo"]))
    unicos("disciplinas.csv (cod)", d["disciplinas"], lambda x: x["cod_disciplina"])
    unicos("professores.csv (email)", d["professores"], lambda x: x["email"])
    unicos("professor_disciplina.csv", d["professor_disciplina"],
           lambda x: (x["email_professor"], x["cod_disciplina"]))
    unicos("coordenadores.csv (email)", d["coordenadores"], lambda x: x["email"])

    for c in d["cursos"]:
        r.checar("R01", c["status"] in STATUS_VALIDOS, f"cursos.csv: status inválido em {c['nome']}")
        r.checar("R01", c["periodicidade"] in ("Semestral", "Anual"),
                 f"cursos.csv: periodicidade '{c['periodicidade']}' em {c['nome']}")
        r.checar("R01", c["tipo_periodo_atividade"] in TIPO_PERIODO_ORDINAL,
                 f"cursos.csv: tipo_periodo_atividade '{c['tipo_periodo_atividade']}' em {c['nome']}")
        r.checar("R01", c["tipo_periodo_atividade"] in d["periodo_por_tipo"],
                 f"cursos.csv: {c['nome']} usa período {c['tipo_periodo_atividade']} ausente em periodos.csv")
    for p in d["periodos"]:
        r.checar("R01", int(p["tipo_ordinal"]) == TIPO_PERIODO_ORDINAL.get(p["tipo_periodo_atividade_quadro"]),
                 f"periodos.csv: tipo_ordinal incoerente em {p}")
        r.checar("R01", p["data_inicio"] <= p["data_fim"], f"periodos.csv: datas invertidas em {p}")
    for b in d["blocos"]:
        ini, fim = hora(b["hora_inicio"]), hora(b["hora_fim"])
        r.checar("R01", fim > ini, f"blocos.csv: fim antes do início {b}")
        r.checar("R01", int(b["duracao"]) == minutos(fim) - minutos(ini),
                 f"blocos.csv: duracao {b['duracao']} != {b['hora_inicio']}-{b['hora_fim']}")
    tipos_sala = {s["tipo_sala"] for s in d["salas"]}
    for t in d["turmas"]:
        r.checar("R01", t["curso"] in d["curso_por_nome"], f"turmas.csv: curso inexistente {t['curso']}")
        r.checar("R01", t["codigo"] == f"{t['periodo']}/{t['ano']}", f"turmas.csv: código fora do padrão {t}")
        r.checar("R01", int(t["numero_alunos"]) > 0, f"turmas.csv: numero_alunos inválido {t}")
    for x in d["disciplinas"]:
        r.checar("R01", x["curso"] in d["curso_por_nome"], f"disciplinas.csv: curso inexistente em {x['cod_disciplina']}")
        r.checar("R01", x["tipo_sala"] in tipos_sala, f"disciplinas.csv: tipo de sala '{x['tipo_sala']}' sem sala")
        r.checar("R01", int(x["carga_horaria"]) > 0, f"disciplinas.csv: carga horária inválida em {x['cod_disciplina']}")
    for p in d["professores"]:
        r.checar("R01", p["status"] in STATUS_VALIDOS, f"professores.csv: status inválido {p['email']}")
    for v in d["professor_disciplina"]:
        r.checar("R01", v["email_professor"] in d["professor_por_email"],
                 f"professor_disciplina.csv: professor inexistente {v['email_professor']}")
        r.checar("R01", v["cod_disciplina"] in d["disciplina_por_cod"],
                 f"professor_disciplina.csv: disciplina inexistente {v['cod_disciplina']}")
    for u in d["coordenadores"]:
        r.checar("R01", u["curso"] in d["curso_por_nome"], f"coordenadores.csv: curso inexistente {u['curso']}")
        r.checar("R01", u["tipo_usuario"] == "COORDENADOR", f"coordenadores.csv: tipo_usuario {u['tipo_usuario']}")
        r.checar("R01", u["status"] in STATUS_VALIDOS, f"coordenadores.csv: status inválido {u['email']}")
        r.checar("R01", bool(u["senha"]), f"coordenadores.csv: senha vazia {u['email']}")

    # Aulas enriquecidas (só as que têm referências válidas seguem para R02+).
    aulas = []
    for a in d["aulas"]:
        refs = [
            (a["dia"] in DIAS_SEMANA, f"dia inválido '{a['dia']}'"),
            ((a["inicio"], a["fim"]) in d["bloco_por_horario"], f"bloco inexistente {a['inicio']}-{a['fim']}"),
            (a["cod_disciplina"] in d["disciplina_por_cod"], f"disciplina inexistente {a['cod_disciplina']}"),
            (a["sala"] in d["sala_por_codigo"], f"sala inexistente {a['sala']}"),
            (a["email_professor"] in d["professor_por_email"], f"professor inexistente {a['email_professor']}"),
            ((a["curso"], a["turma_periodo"]) in d["turma_por_chave"], "turma inexistente"),
        ]
        falhas = [m for ok, m in refs if not ok]
        r.checar("R01", not falhas,
                 f"aulas.csv: {a['curso']} T{a['turma_periodo']} {a['dia']} {a['inicio']}-{a['fim']}: {'; '.join(falhas)}")
        if falhas:
            continue
        x = dict(a)
        x["fim_txt"] = a["fim"]
        x["ini"], x["fim"] = minutos(hora(a["inicio"])), minutos(hora(a["fim"]))
        x["duracao_bloco"] = int(d["bloco_por_horario"][(a["inicio"], a["fim"])]["duracao"])
        x["turma"] = d["turma_por_chave"][(a["curso"], a["turma_periodo"])]
        x["disciplina"] = d["disciplina_por_cod"][a["cod_disciplina"]]
        x["sala_reg"] = d["sala_por_codigo"][a["sala"]]
        aulas.append(x)

    def desc(a) -> str:
        return (f"{a['curso']} T{a['turma_periodo']} {a['dia']} {a['inicio']}-{a['fim_txt']} "
                f"{a['cod_disciplina']} sala={a['sala']} prof={a['email_professor']}")

    # ------------------------------------------------------- R02, R03, R04
    por_dia = defaultdict(list)
    for a in aulas:
        por_dia[a["dia"]].append(a)
    for dia, lista in por_dia.items():
        for i, a in enumerate(lista):
            for b in lista[i + 1:]:
                if not sobrepoe(a, b):
                    continue
                mesma_turma = (a["curso"], a["turma_periodo"]) == (b["curso"], b["turma_periodo"])
                r.checar("R02", not mesma_turma, f"turma: {desc(a)}  x  {desc(b)}")
                r.checar("R03", a["sala"] != b["sala"], f"sala: {desc(a)}  x  {desc(b)}")
                r.checar("R04", a["email_professor"] != b["email_professor"], f"professor: {desc(a)}  x  {desc(b)}")

    for a in aulas:
        # R05
        r.checar("R05", a["disciplina"]["tipo_sala"] == a["sala_reg"]["tipo_sala"],
                 f"{desc(a)}: disciplina exige '{a['disciplina']['tipo_sala']}', sala é '{a['sala_reg']['tipo_sala']}'")
        r.checar("R05", a["tipo_sala"] == a["sala_reg"]["tipo_sala"],
                 f"{desc(a)}: coluna tipo_sala de aulas.csv '{a['tipo_sala']}' difere de salas.csv")
        # R06
        r.checar("R06", int(a["sala_reg"]["capacidade"]) >= int(a["turma"]["numero_alunos"]),
                 f"{desc(a)}: capacidade {a['sala_reg']['capacidade']} < alunos {a['turma']['numero_alunos']}")
        # R10
        r.checar("R10", a["disciplina"]["curso"] == a["curso"] == a["turma"]["curso"],
                 f"{desc(a)}: disciplina do curso '{a['disciplina']['curso']}'")

    # ------------------------------------------------------------ R07, R08
    por_prof = defaultdict(lambda: defaultdict(list))
    for a in aulas:
        por_prof[a["email_professor"]][a["dia"]].append(a)
    for email, dias in sorted(por_prof.items()):
        for dia, lista in dias.items():
            total = sum(a["fim"] - a["ini"] for a in lista)
            r.checar("R07", total <= LIMITE_DIARIO_MIN, f"{email} {dia}: {total} min de aula (> {LIMITE_DIARIO_MIN})")
        # Mesmo algoritmo do backend: para cada dia com aula, o último dia
        # ANTERIOR com aula (circular na semana de 7 dias, logo sábado ->
        # segunda conta 2 dias e sexta -> sábado conta 1).
        for dia, lista in dias.items():
            outros = [x for x in dias if x != dia]
            if not outros:
                continue
            anterior = min(outros, key=lambda x: distancia_em_dias(x, dia))
            fim_anterior = max(a["fim"] for a in dias[anterior])
            inicio_atual = min(a["ini"] for a in lista)
            descanso = distancia_em_dias(anterior, dia) * MINUTOS_POR_DIA - fim_anterior + inicio_atual
            r.checar("R08", descanso >= INTERJORNADA_MIN,
                     f"{email}: {anterior} termina {fim_anterior // 60:02d}:{fim_anterior % 60:02d}, "
                     f"{dia} começa {inicio_atual // 60:02d}:{inicio_atual % 60:02d} "
                     f"(descanso {descanso / 60:.2f}h < 11h)")

    # ------------------------------------------------------------------ R09
    soma = defaultdict(int)
    for a in aulas:
        soma[(a["curso"], a["turma_periodo"], a["cod_disciplina"])] += a["duracao_bloco"]
    for (curso, periodo, cod), total in sorted(soma.items()):
        limite = int(d["disciplina_por_cod"][cod]["carga_horaria"]) * 60
        r.checar("R09", total <= limite, f"{curso} T{periodo} {cod}: {total} min > {limite} min")

    # ------------------------------------------------------------------ R11
    vinculos = {(v["email_professor"], v["cod_disciplina"]) for v in d["professor_disciplina"]}
    for a in aulas:
        r.checar("R11", (a["email_professor"], a["cod_disciplina"]) in vinculos,
                 f"{desc(a)}: professor sem vínculo com a disciplina")

    # ------------------------------------------------------------------ R12
    disponivel = {(e, dia, ini, fim) for e, dia, ini, fim, _ in calcular_disponibilidade(d)}
    for a in aulas:
        r.checar("R12", (a["email_professor"], a["dia"], a["inicio"], a["fim_txt"]) in disponivel,
                 f"{desc(a)}: professor sem disponibilidade")

    # ------------------------------------------------------------------ R13
    for nome, chave in [
        ("chave natural do seed (turma/quadro, dia, bloco)",
         lambda a: (a["curso"], a["turma_periodo"], a["dia"], a["inicio"], a["fim_txt"])),
        ("duplicidade (turma, disciplina, sala, dia, bloco)",
         lambda a: (a["curso"], a["turma_periodo"], a["cod_disciplina"], a["sala"], a["dia"], a["inicio"], a["fim_txt"])),
    ]:
        contagem = Counter(chave(a) for a in aulas)
        for k, n in contagem.items():
            r.checar("R13", n == 1, f"{nome}: {k} aparece {n}x")

    # Quadro de cada turma usa o período do curso (informativo, sempre resolvível).
    for t in d["turmas"]:
        try:
            periodo_do_curso(d, t["curso"])
            ok = True
        except (KeyError, ValueError):
            ok = False
        r.checar("R01", ok, f"turmas.csv: sem período de atividade para o curso {t['curso']}")

    return r


NOMES_REGRAS = {
    "R01": "integridade dos CSVs (referências e chaves naturais)",
    "R02": "conflito de turma (sobreposição real de horário)",
    "R03": "conflito de sala (sobreposição real de horário)",
    "R04": "conflito de professor (sobreposição real de horário)",
    "R05": "tipo de sala da disciplina = tipo da sala",
    "R06": "capacidade da sala >= nº de alunos",
    "R07": "carga diária do professor <= 8h",
    "R08": "interjornada >= 11h (inclusive sábado -> segunda)",
    "R09": "soma semanal da disciplina <= carga_horaria x 60",
    "R10": "coerência de curso (quadro, turma, disciplina)",
    "R11": "vínculo professor <-> disciplina",
    "R12": "disponibilidade do professor para cada aula",
    "R13": "duplicidade de alocação / chave natural",
}


def main() -> int:
    d = carregar_dados(Path(sys.argv[1])) if len(sys.argv) > 1 else carregar_dados()
    r = validar(d)
    disponibilidade = calcular_disponibilidade(d)
    n_aula = sum(1 for x in disponibilidade if x[4] == "aula")

    print(f"Dados: {len(d['aulas'])} aulas, {len(d['turmas'])} turmas, {len(d['disciplinas'])} disciplinas, "
          f"{len(d['professores'])} professores, {len(d['salas'])} salas, {len(d['blocos'])} blocos")
    print(f"Disponibilidade: {len(disponibilidade)} linhas ({n_aula} das aulas + "
          f"{len(disponibilidade) - n_aula} extras inventadas)\n")
    total = 0
    for regra, nome in NOMES_REGRAS.items():
        n = len(r.violacoes.get(regra, []))
        total += n
        print(f"  {'OK   ' if n == 0 else 'FALHA'} {regra} {nome}: {r.verificados[regra]} verificações, {n} violações")
    for regra in NOMES_REGRAS:
        if r.violacoes.get(regra):
            print(f"\n{regra} — {NOMES_REGRAS[regra]}:")
            for m in r.violacoes[regra]:
                print(f"  - {m}")
    print(f"\nTotal de violações: {total}")
    return 0 if total == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
