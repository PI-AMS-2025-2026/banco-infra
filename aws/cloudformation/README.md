# CloudFormation — homologação na AWS com uma stack

O template [`gini.yaml`](gini.yaml) cria, numa única stack, **o mesmo
ambiente** do runbook manual ([`docs/aws-learner-lab.md`](../../docs/aws-learner-lab.md))
e acrescenta o **monitoramento básico com CloudWatch**:

- VPC com 2 AZs (2 sub-redes públicas e 2 privadas, sem NAT);
- Security Groups em cadeia (internet → ALB → EC2 → RDS), sem SSH;
- RDS PostgreSQL 17 privado, com o banco inicial criado;
- ALB com listeners 80 (frontend) e 8080 (API) e os dois Target Groups;
- launch template com o user data de [`../user-data.sh`](../user-data.sh) e
  as duas instâncias, uma em cada AZ;
- **dashboard, 11 alarmes e um tópico SNS de alertas** (opcional, §6).

Decisão: [ADR-014](../../docs/decisoes-tecnicas.md#adr-014--cloudformation-e-monitoramento-básico-com-cloudwatch-na-homologação-da-aws).
Contrato de parâmetros: [`../PARAMETERS.md`](../PARAMETERS.md).

> **Status:** validado estaticamente (`cfn-lint`, teste de sincronia do user
> data e `DRY_RUN` do bootstrap com o user data gerado). **Falta o primeiro
> ciclo completo no Learner Lab** (§9). Até lá, o processo de referência
> continua sendo o manual.

A stack continua sendo criada **à mão** (console ou CloudShell). Não há deploy
automático: as credenciais do Learner Lab expiram a cada sessão.

---

## 1. Antes de começar

- [ ] **Região `us-east-1`** (ou `us-west-2`), conferida no painel do lab.
- [ ] **Orçamento:** a stack custa o mesmo que o ambiente manual
      (≈ US$ 0,10/h ligada; [runbook §14](../../docs/aws-learner-lab.md#14-fim-da-sessão-o-que-acontece-e-custos)).
- [ ] **O ambiente manual ainda existe?** Os nomes colidem (`gini-lb`,
      `gini-db`, …). Destrua-o antes ([runbook §15](../../docs/aws-learner-lab.md#15-destruir-tudo))
      **ou** use outro `NamePrefix` (ex.: `gini2`). Os dois ao mesmo tempo
      dobram o custo.
- [ ] **Segredos** gerados uma vez: `openssl rand -hex 32` para `DbPassword` e
      outro para `JwtSecret`.
- [ ] **Tags** `sha-<7>` do backend e do frontend (imagem única —
      [runbook §1.3](../../docs/aws-learner-lab.md#13-escolha-as-tags-das-imagens)).
- [ ] **`InfraRef`:** tag ou hash de commit deste repositório que contenha a
      pasta `aws/` (é de lá que as instâncias baixam o bootstrap). Prefira o
      hash de um commit da `main` a usar `main`.

## 2. Parâmetros

| Parâmetro | Padrão | O que informar |
| --- | --- | --- |
| `BackendTag` / `FrontendTag` | — | `sha-<7>` (o template só aceita esse formato) |
| `InfraRef` | — | tag ou commit deste repositório |
| `DbPassword` / `JwtSecret` | — | os segredos do §1 (`NoEcho`) |
| `AlertEmail` | vazio | e-mail para os alertas (opcional) |
| `NamePrefix` | `gini` | troque se já houver recursos `gini-*` na conta |
| `AppEnvironment` | `staging` | — |
| `EnableMailpit` | `true` | — |
| `EnableMonitoring` | `true` | `false` se o lab negar CloudWatch/SNS (§8) |
| `DbName` / `DbUser` | `gini` / `gini_admin` | — |
| `DbEngineVersion` | `17` | a major (ou `17.x`) disponível na região |
| `DbInstanceClass` | `db.t4g.micro` | — |
| `InstanceType` | `t3.small` | `t3.micro` só aceitando o risco de memória |
| `AmiId` | AL2023 x86_64 (parâmetro público do SSM) | — |
| `InstanceProfileName` | `LabInstanceProfile` | — |
| `BackendImage` / `FrontendImage` | imagens do ghcr.io | — |

## 3. Criar a stack pelo console

1. Baixe o [`gini.yaml`](gini.yaml) (no GitHub, botão *Raw* → salvar), **da
   mesma referência** que você vai usar em `InfraRef`.
2. Console → **CloudFormation** → **Criar pilha** → **Com novos recursos
   (padrão)**.
3. **Preparar modelo:** *Escolher um modelo existente* → **Fazer upload de um
   arquivo de modelo** → `gini.yaml` → **Próximo**.
4. **Nome da pilha:** `gini` (ou o mesmo valor do `NamePrefix`). Preencha os
   parâmetros do §2 → **Próximo**.
5. **Opções:** deixe a *Função do IAM* **em branco** (a stack usa as
   permissões do usuário do lab). Em *Comportamento em caso de falha*, escolha
   **Preservar recursos provisionados com sucesso** na primeira vez — ajuda a
   investigar uma falha. → **Próximo** → **Enviar**.
6. Acompanhe na aba **Eventos**. A criação leva **15–25 minutos**, quase todos
   esperando o RDS.

## 4. Criar a stack pelo CloudShell (alternativa)

```bash
INFRA_REF=<commit-ou-tag>
curl -fsSLO "https://raw.githubusercontent.com/PI-AMS-2025-2026/banco-infra/${INFRA_REF}/aws/cloudformation/gini.yaml"

read -rsp 'DbPassword: ' DB_PASSWORD; echo
read -rsp 'JwtSecret:  ' JWT_SECRET; echo

aws cloudformation deploy \
  --stack-name gini \
  --template-file gini.yaml \
  --parameter-overrides \
      BackendTag=sha-XXXXXXX FrontendTag=sha-YYYYYYY InfraRef="${INFRA_REF}" \
      DbPassword="${DB_PASSWORD}" JwtSecret="${JWT_SECRET}" \
      AlertEmail=voce@exemplo.com

unset DB_PASSWORD JWT_SECRET
aws cloudformation describe-stacks --stack-name gini --query 'Stacks[0].Outputs' --output table
```

`read -rs` evita que os segredos fiquem no histórico do shell.

## 5. Depois de `CREATE_COMPLETE`

`CREATE_COMPLETE` significa que **a infraestrutura** existe, não que a
aplicação já está no ar: o bootstrap ainda roda nas instâncias por
**5–10 minutos**.

1. Aba **Saídas** (*Outputs*): `AppUrl`, `ApiUrl`, `DashboardUrl`, `App1Id`,
   `App2Id`.
2. Se informou `AlertEmail`, **confirme a assinatura** no e-mail "AWS
   Notification - Subscription Confirmation". Sem confirmar, nada chega.
3. Espere os Target Groups `gini-tg-frontend` e `gini-tg-backend` ficarem com
   2/2 destinos **Íntegros**. Acompanhar o bootstrap: Session Manager →
   `sudo tail -f /var/log/gini-bootstrap.log`.
4. Valide como no [runbook §10](../../docs/aws-learner-lab.md#10-validação).
   Acesso às instâncias, Mailpit e troubleshooting da aplicação: runbook §11,
   §12 e §16 (os nomes dos recursos são os mesmos).

## 6. Monitoramento

Só métricas que a AWS já coleta (ALB, Target Groups, EC2 e RDS) — nenhum
agente na instância. Com `EnableMonitoring=false`, nada desta seção é criado.

### 6.1 Alarmes

| Alarme (`<prefixo>-…`) | Métrica | Dispara quando | Nível |
| --- | --- | --- | --- |
| `frontend-fora-do-ar` | `HealthyHostCount` (TG frontend) | 0 instâncias saudáveis por 3 min | crítico |
| `backend-fora-do-ar` | `HealthyHostCount` (TG backend) | 0 instâncias saudáveis por 3 min | crítico |
| `frontend-instancia-nao-integra` | `UnHealthyHostCount` (TG frontend) | ≥ 1 não íntegra por 5 min | aviso |
| `backend-instancia-nao-integra` | `UnHealthyHostCount` (TG backend) | ≥ 1 não íntegra por 5 min | aviso |
| `erros-5xx` | `HTTPCode_Target_5XX_Count` | ≥ 10 respostas 5xx em 5 min | aviso |
| `latencia-alta` | `TargetResponseTime` | média > 2 s por 10 min | aviso |
| `app1-status-check` / `app2-status-check` | `StatusCheckFailed` (EC2) | verificação de status falha por 3 min | crítico |
| `db-cpu-alta` | `CPUUtilization` (RDS) | > 80 % por 15 min | aviso |
| `db-armazenamento-baixo` | `FreeStorageSpace` (RDS) | < 2 GiB livres | aviso |
| `db-memoria-baixa` | `FreeableMemory` (RDS) | < 64 MiB por 15 min | aviso |

Cada alarme notifica o tópico SNS `<prefixo>-alertas` ao entrar em alarme
**e** ao voltar ao normal (OK).

**Alarmes esperados (não são defeito):**

- **Na criação da stack:** `frontend-fora-do-ar` e `backend-fora-do-ar`
  disparam enquanto o bootstrap roda e voltam a OK quando os destinos ficam
  íntegros.
- **Ao parar as instâncias** (fim da sessão do lab ou para economizar): os
  dois `…-fora-do-ar` disparam e ficam em alarme até as instâncias voltarem.
  É o comportamento correto — o site está de fato fora do ar.

### 6.2 Dashboard `<prefixo>-aws`

Link na saída `DashboardUrl`. Mostra o estado dos alarmes, as instâncias
saudáveis por Target Group, requisições e erros 4xx/5xx, o tempo de resposta
(média e p90), CPU e créditos de CPU das EC2 e CPU, conexões, memória e
armazenamento do RDS.

### 6.3 O que **não** está incluído

| Ausente | Por quê | Caminho |
| --- | --- | --- |
| Memória e disco das EC2 | não são métricas nativas | CloudWatch Agent no bootstrap (evolução prevista no ADR-014) |
| Logs dos containers no CloudWatch Logs | exige trocar o driver de log | driver `awslogs` no `docker-compose.aws.yml` (idem) |
| Monitoramento avançado do RDS, Synthetics | exigem role IAM nova (bloqueado no lab) | — |
| Métricas de negócio da aplicação | dependem do código do backend | Micrometer no repositório `backend-java` |

### 6.4 Custo do monitoramento

Camada gratuita do CloudWatch: 10 alarmes, 3 dashboards e as métricas
nativas; e-mails do SNS também têm cota gratuita. O 11º alarme custa cerca de
US$ 0,10/mês. ⚠️ Confira os preços em <https://aws.amazon.com/cloudwatch/pricing/>.

## 7. Atualizar, pausar e destruir

**Nova versão da aplicação (tags) ou troca de parâmetro:** CloudFormation →
`gini` → **Atualizar** → *Usar modelo atual* → altere os parâmetros →
**Enviar**.

- Mudar qualquer valor que vai para o user data (tags, senha, `InfraRef`, …)
  **substitui as duas instâncias**: o CloudFormation cria instâncias novas,
  troca os destinos dos Target Groups e só então apaga as antigas. A
  aplicação fica fora do ar enquanto o bootstrap das novas roda (5–10 min) —
  aceitável em homologação.
- Mudar `DbPassword` também altera a senha do RDS (sem recriar o banco).
- As migrations do Flyway rodam na primeira instância que subir a versão nova
  e **não são revertidas** voltando a tag
  ([ADR-006](../../docs/decisoes-tecnicas.md#adr-006--backup-pré-deploy-obrigatório-rollback-de-imagem-não-reverte-o-banco)).

Não reexecute o bootstrap à mão com valores diferentes dos da stack: a stack
deixa de representar o que está rodando e a próxima atualização desfaz a
mudança.

**Pausar:** pare as instâncias e o RDS pelos consoles do EC2 e do RDS, como no
[runbook §14](../../docs/aws-learner-lab.md#14-fim-da-sessão-o-que-acontece-e-custos).
O ALB continua cobrando.

**Destruir:** CloudFormation → `gini` → **Excluir**. Remove tudo, inclusive o
RDS (sem snapshot final) e o monitoramento, na ordem certa. Leva ~15 minutos.
Depois confira EC2 → *Volumes* e RDS → *Snapshots*: nada com o prefixo deve
sobrar.

## 8. Falhas na criação

Veja a aba **Eventos**, filtrando por `CREATE_FAILED`: o primeiro evento com
falha é a causa; os seguintes são consequência.

| Mensagem (resumo) | Causa | O que fazer |
| --- | --- | --- |
| `... already exists` (ALB, Target Group, RDS, launch template, grupo de sub-redes) | ambiente manual ou outra stack com o mesmo prefixo | outro `NamePrefix`, ou destrua o ambiente antigo |
| `not authorized to perform: ssm:GetParameters` | o lab não deixa ler o parâmetro público da AMI | no `gini.yaml`, troque o tipo de `AmiId` para `AWS::EC2::Image::Id`, remova o `Default` e informe o ID da AMI AL2023 x86_64 (EC2 → *AMIs*) |
| `Cannot find version 17... for postgres` | versão indisponível na região | `aws rds describe-db-engine-versions --engine postgres --query 'DBEngineVersions[].EngineVersion'` e informe uma em `DbEngineVersion` (avise o grupo: [ADR-008](../../docs/decisoes-tecnicas.md#adr-008--postgresql-17-postgres17-alpine)) |
| `not authorized` em `cloudwatch:*` ou `sns:*` | o lab negou o monitoramento | recrie com `EnableMonitoring=false` |
| `Invalid IamInstanceProfile name` | perfil de instância com outro nome | `InstanceProfileName` com o nome do perfil existente |
| `... is not authorized to create ... role` | algum recurso tentou criar IAM | não deveria acontecer (o template não cria IAM); abra uma issue com o evento |

Stack `CREATE_COMPLETE` mas a aplicação não sobe → é a mesma situação do
processo manual: [runbook §16](../../docs/aws-learner-lab.md#16-troubleshooting).

## 9. Validação

Local, sem AWS (rode antes de abrir um PR que mexa no template ou no user data):

```bash
pip install cfn-lint
cfn-lint --regions us-east-1 us-west-2 -- aws/cloudformation/gini.yaml
bash aws/tests/test-cfn-user-data.sh     # user data do template == aws/user-data.sh
```

No CloudShell (sem criar nada):

```bash
aws cloudformation validate-template --template-body file://gini.yaml
```

**Primeiro ciclo no Learner Lab** (pendente; quem fizer, registre no PR ou no
ADR-014): criar a stack → 4/4 destinos íntegros → login → recuperação de senha
(Mailpit) → e-mail de alarme recebido e "OK" ao normalizar → parar uma
instância e ver `…-instancia-nao-integra` disparar → excluir a stack → nada
sobrou.

## 10. Riscos específicos do Learner Lab

| Risco | Mitigação |
| --- | --- |
| IAM restrito (sem roles novas, sem `MonitoringRoleArn`, sem Secrets Manager gerenciado) | o template não cria IAM; usa `LabInstanceProfile`; monitoramento avançado do RDS desligado |
| Segredos `NoEcho` continuam visíveis no user data das instâncias | risco aceito no ADR-013; segredos exclusivos deste ambiente |
| Sem NAT: as instâncias precisam de IP público | sub-redes públicas com `MapPublicIpOnLaunch`; SG sem entrada direta |
| Limites de tipo (EC2 nano–large, RDS micro–medium, sem Multi-AZ) | `AllowedValues` nos parâmetros; `MultiAZ: false` fixo |
| Leitura de parâmetros públicos do SSM negada | instrução no §8 |
| CloudWatch/SNS negados | `EnableMonitoring=false` |
| `CREATE_COMPLETE` antes de a aplicação subir (sem `cfn-signal`) | §5; o alarme `…-fora-do-ar` mostra quando a aplicação ficou no ar |
| Orçamento | saída `Lembrete`; excluir a stack ao terminar |
