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
