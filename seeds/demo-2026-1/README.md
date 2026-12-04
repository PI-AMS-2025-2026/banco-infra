# seed-demo-2026-1 — Seed de demonstração (Fatec Itu, 1º semestre de 2026)

Dados para o **seed de demonstração** do GINI nos ambientes `staging` e
`production`, usados na apresentação final do Projeto Integrador. Foram extraídos
dos 7 PDFs de horário de aulas ("HORÁRIO DE AULAS – 1º SEM 2026") e
complementados com as regras combinadas para os dados que os PDFs não trazem.

> Esta pasta é a **fonte canônica** do seed. O gerador lê os CSVs de `dados/` e
> não relê os PDFs. Os dados não devem ser alterados ou "corrigidos" na geração do
> SQL: qualquer mudança é feita aqui e documentada.

---

## Conteúdo

| Arquivo | Linhas | Conteúdo |
| --- | --- | --- |
| `dados/cursos.csv` | 9 | Cursos com grade publicada (Administração e Gestão Empresarial EAD não têm grade e ficam de fora) |
| `dados/periodos.csv` | 2 | Períodos de atividade 2026/1 SEMESTRAL e 2026/1 ANUAL |
| `dados/blocos.csv` | 26 | Blocos de horário: 16 de 50 min e 10 de 45 min, mantidos como no PDF |
| `dados/salas.csv` | 26 | Salas e laboratórios, com tipo e capacidade |
| `dados/turmas.csv` | 32 | Uma turma por curso e semestre/ano, todas com ano 2026 |
| `dados/disciplinas.csv` | 263 | Disciplinas por curso e período, com código, carga horária e tipo de sala |
| `dados/professores.csv` | 52 | Professores **fictícios** |
| `dados/professor_disciplina.csv` | 263 | Vínculo professor ↔ disciplina |
| `dados/coordenadores.csv` | 9 | Usuários `COORDENADOR` (nomes reais das páginas dos cursos, e-mails inventados) |
| `dados/aulas.csv` | 756 | Uma linha por aula (turma × dia × bloco), com disciplina, sala e professor |
| `extracao/` | — | Scripts usados para extrair os PDFs e distribuir os professores (rastreabilidade) |
| `PROMPTS.md` | — | Prompts para o Claude Code gerar, testar e verificar o seed |

---

## Validação

Todas as aulas de `dados/aulas.csv` passam pelas regras de negócio do backend
(0 violações):

- sem conflito de sala, professor ou turma, checado pela **sobreposição real de
  horário** (blocos de 45 e 50 min se sobrepõem, então não basta comparar o id do bloco);
- tipo de sala da disciplina igual ao tipo da sala;
- capacidade da sala maior ou igual ao número de alunos da turma;
- professor com no máximo 8h por dia e interjornada de pelo menos 11h (inclusive sexta à noite → sábado);
- soma semanal da disciplina até `carga_horaria × 60` minutos;
- curso da turma igual ao curso da disciplina.

---

## Origem dos dados

**Dos PDFs:** curso, turma (semestre/ano), dia, horário, disciplina e sala.

**Inventados ou derivados** (identificados nos próprios CSVs):

| Dado | Regra |
| --- | --- |
| Professores | 52 nomes fictícios (nenhum coincide com a lista de docentes do site), e-mail `@fatec.example` e cidade da região. Distribuídos por área (TI, Gestão, Eventos, Mecatrônica, Línguas) respeitando as regras acima |
| Coordenadores | Nome da página do curso, e-mail `@fatec.example`, senha `12345678` |
| Datas dos períodos | SEMESTRAL de 01/02 a 30/06/2026; ANUAL de 01/02 a 18/12/2026 |
| Capacidade | LAB INF 01 a 06: número real de computadores (planilha de laboratórios do 2º semestre de 2026). Demais salas: 40 |
| Número de alunos | min(35, menor capacidade entre as salas que a turma usa) |
| Código da disciplina | `SIGLA-PERÍODO-NN` (ex.: `ADS-1-01`); a matriz não publica códigos reais |
| Carga horária | Da aba Matrizes quando nome e etapa coincidem (160 disciplinas); nas demais, aulas semanais × 20 (semestral) ou × 40 (anual) |
| Tipo e modalidade | "Pratica" em laboratório ou Sala Maker, "Teorica" em sala comum; modalidade Presencial |

---

## Decisões e pontos de atenção

1. **Eventos e Mecatrônica viraram dois cursos cada:** o anual (página "1º ANO") e o semestral (páginas do 3º ao 6º semestre; o 2º semestre está vazio no PDF). O coordenador tem um login para cada curso.
2. **AMS:** "4º ANO" é o período 1 e "5º ANO" o período 2 de um curso anual com duração 2.
3. **Blocos de 45 min** (ADS 1º semestre e 1º ano de Eventos e Mecatrônica) foram mantidos. Como a tela do quadro lista todos os blocos, a grade mostra linhas de 45 e 50 min intercaladas.
4. **Disciplinas divididas** por terem aulas em sala comum e em laboratório:
   - GEM 1º semestre: "Administração Geral" (LAB INF 05) e "Administração Geral – Sala" (SALA 12). Houve empate (2 aulas em cada); ficou sem sufixo a de laboratório.
   - GEM 5º semestre: "Gestão de Projetos Empresariais" (SALA 09) e "Gestão de Projetos Empresariais – Lab." (LAB INF 05).
5. **Salas não definidas no PDF** ("SALA 9¾" / "SALA xxx") usam salas fictícias: "A DEFINIR AMSP" (AMS Processos Gerenciais 4º ano), "A DEFINIR GEM" (Gestão Empresarial 4º semestre) e "A DEFINIR MEC" (Cálculo, Mecatrônica 1º ano). São 36 aulas.
6. **Sábado:** os PDFs informam só a faixa (ex.: "09h30 às 13h00"). Cada item da coluna ocupa 2 aulas consecutivas, na ordem em que aparece. **Caso ambíguo:** Mecatrônica (grade semestral) 5º semestre, faixa 07h40–13h00 com 2 disciplinas: Inglês V às 07:40–09:20 e Projeto Assistido por Computador às 09:30–11:10 (4 aulas marcadas como AMBÍGUO em `aulas.csv`).
7. **"LAB SIST INT 1"** (Eventos 1º ano, terça) foi mantida como sala distinta de "LAB SIST INT".
8. **Carga horária divergente:** GTI 6º semestre, "Inteligência de Negócios", tem 40 aulas na matriz e 4 aulas semanais no PDF. Não viola regra do sistema; ficou com 40 (valor da matriz).
9. **GEM.pdf** tem streams corrompidos, mas o conteúdo foi extraído por completo. "Fundamentos de Comunicação Empresarial" (GEM 4º semestre) aparece destacada em amarelo e foi tratada como aula normal.
10. **Senha `12345678`:** funciona no login, porque o seed grava o hash diretamente. Ela não atende à política de senha do sistema (maiúscula e minúscula), então editar o coordenador pela tela exige uma senha nova.
11. **Na apresentação:** a tela de alocação lista todos os períodos ativos. Escolha SEMESTRAL para cursos semestrais e ANUAL para Eventos, Mecatrônica e AMS; com o período errado, "Abrir ou criar quadro" cria um quadro vazio.

---

## No banco-infra: geração, validação e aplicação

> As seções acima são a cópia do README da fonte (`seed-demo-2026-1/`). Esta
> seção descreve o que o repositório de infraestrutura acrescenta. Os scripts de
> `extracao/` e o `PROMPTS.md` citados acima ficaram na pasta de origem e não
> foram copiados.

### Arquivos

| Arquivo | Conteúdo |
| --- | --- |
| `dados/` | Cópia dos CSVs (fonte canônica, versionada) |
| `validar_dados.py` | Reimplementa sobre os CSVs as regras do `ValidarAlocacaoUseCase` do backend (branch dev). Sai com 1 e relatório se houver violação |
| `gerar_seed.py` | Lê os CSVs e gera `seed.sql`. Determinístico |
| `seed.sql` | Arquivo gerado e versionado. **Não edite à mão** |
| `testar.sh` | Teste local com Docker (PostgreSQL descartável + Flyway) |

### Requisitos

- Python 3.10+; `gerar_seed.py` precisa do pacote [`bcrypt`](https://pypi.org/project/bcrypt/)
  (`pip install bcrypt`). `validar_dados.py` usa só a biblioteca padrão.
- Para o teste: Docker e um clone do `backend-java` ao lado deste repositório
  (ou `BACKEND_DIR=/caminho`), de onde saem as migrations da branch `dev`.

### Fluxo para mudar os dados

```bash
# 1. editar os CSVs em dados/ (e documentar a mudança neste README)
python3 seeds/demo-2026-1/validar_dados.py      # precisa terminar com 0 violações
python3 seeds/demo-2026-1/gerar_seed.py         # regrava seed.sql
bash seeds/demo-2026-1/testar.sh                # teste completo com Docker
```

`gerar_seed.py --verificar` confere, sem gravar, se o `seed.sql` versionado é
o que os CSVs geram (o `testar.sh` faz isso).

### Regras que o validador reimplementa

| Regra | Classe do backend |
| --- | --- |
| Conflito de turma, sala e professor | `ValidarConflitoTurmaBlocoHorarioUseCase`, `ValidarConflitoSalaBlocoHorarioUseCase`, `ValidarDisponibilidadeProfessorUseCase` |
| Tipo de sala da disciplina = tipo da sala | `ValidarDisciplinaTipoSalaUseCase` |
| Capacidade da sala ≥ nº de alunos | `ValidarCapacidadeSalaUseCase` |
| Professor com no máximo 8h por dia e interjornada ≥ 11h | `ValidarCargaHorariaMaximaProfessorUseCase` |
| Soma semanal da disciplina no quadro ≤ `carga_horaria × 60` min | `ValidarCargaHorariaDisciplinaUseCase` |
| Coerência de curso entre quadro, turma e disciplina | `ValidarCoerenciaUseCase` |
| Vínculo professor ↔ disciplina | `ValidarVinculoProfessorDisciplinaUseCase` |
| Disponibilidade do professor para cada aula | `ValidarDisponibilidadeProfessorUseCase` |
| Duplicidade de alocação | `ValidarDuplicidadeAlocacaoUseCase` |

Diferença em relação ao backend: o backend compara conflitos pelo **id do
bloco**. O validador (e as checagens do `seed.sql`) comparam pela
**sobreposição real de horário**, porque há blocos de 45 e de 50 minutos que se
sobrepõem (ex.: 07:40–08:30 e 07:50–08:35).

A interjornada segue o algoritmo do backend: para cada dia com aula, compara com
o último dia anterior com aula, de forma circular numa semana de 7 dias (o enum
`DiaSemana` inclui `DOMINGO`). Por isso sexta → sábado conta 1 dia e sábado →
segunda conta 2 dias.

### Disponibilidade dos professores (parte é INVENTADA)

Os PDFs não informam disponibilidade. O seed grava:

1. **uma linha para cada aula** de `aulas.csv` (756), sem a qual o backend
   recusaria a própria alocação; e
2. **disponibilidade EXTRA, inventada** para a demonstração de arrastar e
   soltar: de **segunda a sábado**, **todos os blocos dos turnos em que o
   professor já dá aula** (manhã 07:00–13:00, tarde 13:00–18:45, noite
   19:00–22:30). Um bloco pertence ao turno se cabe inteiro na faixa.

Total: 4.344 linhas (756 das aulas + 3.588 extras). Essa disponibilidade extra
não reflete a disponibilidade real de ninguém.

### Cores das disciplinas (INVENTADAS)

Os PDFs não informam cor, e sem ela todas as aulas aparecem com a mesma cor na
grade. O `gerar_seed.py` atribui a cada disciplina uma cor da **paleta do
sistema**: as 6 cores que a tela de disciplinas oferece (`CORES_DISCIPLINA` em
`frontend-nextjs/src/lib/disciplinas.ts`). Assim, o formulário de edição e o
filtro por cor da listagem continuam funcionando com os dados do seed.

As disciplinas de cada turma (mesmo curso e período) recebem as cores em
sequência, na ordem do código. Aulas vizinhas na grade tendem a ter cores
diferentes, e turmas com mais de 6 disciplinas repetem cores. A atribuição é
determinística, para o `seed.sql` continuar reprodutível. Se a paleta do
frontend mudar, atualize `PALETA_CORES_DISCIPLINA` no `gerar_seed.py`; o
`testar.sh` compara as duas quando encontra o clone do frontend.

### O que o `seed.sql` faz

- Uma única transação (`BEGIN … COMMIT`) com `ON_ERROR_STOP`: qualquer erro
  desfaz tudo.
- **Idempotente:** cada tabela recebe `INSERT … SELECT … WHERE NOT EXISTS` pela
  chave natural, porque várias tabelas não têm `UNIQUE` (então `ON CONFLICT` não
  serve). Rodar de novo não duplica nada (a segunda execução mostra `INSERT 0 0`
  em todas as tabelas).

  | Tabela | Chave natural |
  | --- | --- |
  | `tipo_sala`, `tipo_recurso`, `recurso`, `curso` | `nome` |
  | `professor`, `usuario` | `email` |
  | `bloco_horario` | `hora_inicio`, `hora_fim` |
  | `sala` | `codigo` |
  | `recurso_sala` | `id_sala`, `id_recurso` |
  | `disciplina` | `cod_disciplina` |
  | `turma` | `id_curso`, `ano`, `periodo` |
  | `periodo_atividade_quadro` | `ano`, `periodo`, `tipo_periodo_atividade_quadro` |
  | `quadro_horario` | `id_turma`, `id_periodo_atividade_quadro`, `versao = 1` |
  | `professor_disciplina` | `id_professor`, `id_disciplina` |
  | `disponibilidade_professor` | `id_professor`, `dia_semana`, `id_bloco_horario` |
  | `alocacao` | `id_quadro_horario`, `dia_semana`, `id_bloco_horario` |

- **Nenhum ID fixo:** todo id é resolvido por subselect da chave natural.
- Valores como o backend grava: `status` `ATIVO`; `dia_semana` com acento
  (`TERÇA`, `SÁBADO`); `tipo_periodo_atividade_quadro` pelo **ordinal**
  (0 = SEMESTRAL, 1 = ANUAL); `turma.codigo` = `<periodo>/<ano>`;
  `bloco_horario.duracao` em minutos; quadro versão 1, `ATIVO`,
  `data_criacao` 2026-01-26 08:00, no período SEMESTRAL ou ANUAL conforme a
  coluna `tipo_periodo_atividade` de `cursos.csv`.
- `disciplina.cor` com a paleta do sistema (ver "Cores das disciplinas"). Como
  o seed só insere o que falta, disciplinas que já existiam no banco antes do
  seed não têm a cor alterada.
- Recursos (dados reais): tipo de recurso "Equipamento", recurso "Computador
  desktop" e `recurso_sala` com a quantidade de computadores dos LAB INF 01–06.
- Os 9 coordenadores entram como `COORDENADOR`, com `id_curso`. A senha
  `12345678` é gravada como hash BCrypt `$2a$`, custo 10, compatível com o
  `BCryptPasswordEncoder` do Spring. Para o arquivo ser determinístico, o sal é
  derivado do e-mail (SHA-256) em vez de aleatório — aceitável só porque a
  senha é pública e de demonstração.
- **Não** cria `historico_versao_alocacao` e **não** toca no usuário
  administrador criado pela V1_0_1.

**Pré-checagens** (abortam com `RAISE EXCEPTION` antes de inserir):

1. `flyway_schema_history` tem a versão `1.0.9` aplicada com sucesso;
2. chaves naturais usadas na resolução de ids não estão duplicadas no banco
   (`sala.codigo`, blocos, quadro versão 1);
3. o período de atividade do seed, se já existir, está `ATIVO`;
4. não existe, para as turmas/períodos do seed, quadro que não seja o quadro
   versão 1 `ATIVO` do seed (outra versão `ATIVA`, versão posterior ou a
   versão 1 inativada);
5. nenhuma alocação de **outra origem** conflita (mesma sala, professor ou
   turma, mesmo dia, horários sobrepostos) com as aulas do seed. A mensagem
   lista cada conflito. É do seed a alocação que está no quadro versão 1 da
   turma, no período do seed, e ocupa o dia e bloco de uma aula do seed.
   Como no backend, só contam alocações de quadros **ATIVOS** cujo período se
   sobrepõe em datas ao da aula do seed: versões inativas de quadros e outros
   semestres não ocupam horário. O ANUAL (fev–dez) se sobrepõe a qualquer
   semestre do ano.

**Pós-checagens** (antes do `COMMIT`): todas as 756 aulas gravadas; nenhum
conflito por sobreposição envolvendo salas, professores ou turmas do seed;
disponibilidade, vínculo professor-disciplina, tipo de sala, capacidade e
coerência de curso em todas as alocações dos quadros do seed; um único quadro
`ATIVO` por turma e período.

As tabelas são travadas contra escrita (`SHARE ROW EXCLUSIVE`, leitura liberada)
durante a transação, que leva poucos segundos.

### Aplicação nos ambientes

```bash
cd /opt/gini/infra
sudo -u gha-runner ./scripts/seed-db.sh staging --dry-run   # simula, termina em ROLLBACK
sudo -u gha-runner ./scripts/seed-db.sh staging             # backup + seed
```

Detalhes em [`docs/runbook.md`](../../docs/runbook.md#13-seed-de-demonstração).

**Depois da demonstração:** se a apresentação criar uma nova versão de quadro
para uma turma do seed (ex.: copiar quadro), rodar o seed de novo **aborta** na
pré-checagem 4 — de propósito, para não reativar a versão antiga. E se uma
aula do seed foi **movida** (arrastar e soltar) dentro do quadro versão 1,
rodar o seed de novo **recria a aula no horário original** sem apagar a movida
(o seed só insere o que falta), e a disciplina fica com aulas a mais. Em ambos
os casos, para voltar ao estado do seed, restaure o backup feito pelo
`seed-db.sh` (`scripts/restore-db.sh`) em vez de rodar o seed de novo.
