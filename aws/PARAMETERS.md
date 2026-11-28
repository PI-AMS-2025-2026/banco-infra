# Contrato de parâmetros — implantação na AWS

Este documento é o **contrato** entre três formas de criar o ambiente:

1. **hoje:** console da AWS, à mão ([`docs/aws-learner-lab.md`](../docs/aws-learner-lab.md));
2. **hoje:** user data do launch template ([`user-data.sh`](user-data.sh)) →
   [`bootstrap-ec2.sh`](bootstrap-ec2.sh);
3. **hoje:** template CloudFormation [`cloudformation/gini.yaml`](cloudformation/gini.yaml)
   ([`cloudformation/README.md`](cloudformation/README.md)), que gera o mesmo
   user data e acrescenta o monitoramento (§4).

Regra: **todo parâmetro do bootstrap está na tabela 1**, e cada linha diz de
onde o valor vem no console e no template. A coluna "CloudFormation" descreve
o `gini.yaml` como ele é; ao mudar um lado, mude o outro (o teste
[`tests/test-cfn-user-data.sh`](tests/test-cfn-user-data.sh) confere o user
data).

Todos os parâmetros são **variáveis de ambiente** (nunca argumentos
posicionais). O bootstrap valida **todos** antes de mudar qualquer coisa e
lista **todos** os erros de uma vez. Qualquer valor com `CHANGE_ME` é recusado.

---

## 1. Parâmetros do bootstrap

### 1.1 Aplicação e banco

| Variável | Obrig. | Padrão | Validação | Origem no console (manual) | CloudFormation (`gini.yaml`) |
| --- | --- | --- | --- | --- | --- |
| `RDS_ENDPOINT` | **sim** | — | nome DNS em minúsculas (`^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.…)+$`), **sem porta** (`:` é recusado). Convertido para minúsculas. | RDS → Bancos de dados → `gini-db` → *Conectividade e segurança* → **Endpoint** | `!GetAtt GiniDb.Endpoint.Address` |
| `DB_NAME` | não | `gini` | `^[A-Za-z][A-Za-z0-9_]{0,62}$` | RDS → criação → *Configuração adicional* → **Nome do banco de dados inicial** | `Parameter DbName` (padrão `gini`) → `GiniDb.DBName` e user data |
| `DB_USER` | **sim** | — | `^[A-Za-z][A-Za-z0-9_]{0,62}$` | RDS → criação → **Nome do usuário principal** (sugestão: `gini_admin`) | `Parameter DbUser` (padrão `gini_admin`) → `GiniDb.MasterUsername` e user data |
| `DB_PASSWORD` | **sim** | — | 8–128 caracteres ASCII imprimíveis, sem espaço, `/ ' " @` (regra do RDS) nem `` \ ` $ ``. Gere **uma vez**: `openssl rand -hex 32`. Nunca impressa (só o tamanho). | RDS → criação → **Senha principal** (autogerenciada) | `Parameter DbPassword` (`NoEcho: true`) → `GiniDb.MasterUserPassword` e user data |
| `JWT_SECRET` | **sim** | — | 32–512 caracteres de `[A-Za-z0-9+/=_.-]`. Gere **uma vez**: `openssl rand -hex 32`. **Igual nas duas instâncias.** Nunca impresso. | não existe no console: só no user data | `Parameter JwtSecret` (`NoEcho: true`) |
| `APP_ENVIRONMENT` | não | `staging` | `dev` \| `staging` \| `production`. `production` + Mailpit é recusado (ADR-011). | — (homologação) | `Parameter AppEnvironment` (`AllowedValues: [dev, staging]`) |

### 1.2 Load balancer e URLs

| Variável | Obrig. | Padrão | Validação | Origem no console (manual) | CloudFormation (`gini.yaml`) |
| --- | --- | --- | --- | --- | --- |
| `ALB_DNS` | não¹ | descoberto | nome DNS (sem `http://`, sem porta), convertido para minúsculas | EC2 → Load balancers → `gini-lb` → **Nome do DNS** | `!GetAtt GiniLb.DNSName` |
| `ALB_NAME` | não | `gini-lb` | `^[A-Za-z0-9-]{1,32}$` | nome dado ao ALB na criação | `${GiniLb.LoadBalancerName}` (`<NamePrefix>-lb`); não é usado, porque `ALB_DNS` já chega preenchido |
| `AWS_REGION` | não | metadados da instância (IMDSv2) | formato de região; aviso se não for `us-east-1`/`us-west-2` | região do canto superior direito do console | pseudo-parâmetro `AWS::Region` |

¹ Se `ALB_DNS` estiver vazio, o bootstrap chama
`aws elbv2 describe-load-balancers --names "$ALB_NAME"` (até 20 tentativas,
15 s entre elas) com a credencial do `LabInstanceProfile`, e falha com mensagem
clara se não conseguir. **Deixar vazio é o recomendado no console**: se o ALB
for recriado, basta reexecutar o bootstrap.

Derivadas (não são parâmetros; o bootstrap calcula e grava no `.env`):

| Derivada | Valor | Uso |
| --- | --- | --- |
| `FRONTEND_URL` | `http://<ALB_DNS>` (sem barra final) | CORS e link do e-mail de recuperação, no backend |
| `API_URL` | `http://<ALB_DNS>:8080` | URL da API usada pelo navegador, no frontend (imagem única) |

### 1.3 Imagens

| Variável | Obrig. | Padrão | Validação | Origem no console (manual) | CloudFormation (`gini.yaml`) |
| --- | --- | --- | --- | --- | --- |
| `BACKEND_TAG` | **sim** | — | `^[A-Za-z0-9_.-]{1,128}$`; aviso para tags mutáveis (`dev`, `staging`, `main`, `latest`) | GitHub → `backend-java` → Packages → tag `sha-<7>` | `Parameter BackendTag` (só `^sha-[0-9a-f]{7}$`) |
| `FRONTEND_TAG` | **sim** | — | idem; **recusa** o formato legado `sha-<7>-<ambiente>`. Depois do pull, exige o rótulo OCI `br.fatec.gini.runtime-api-url=true` | GitHub → `frontend-nextjs` → Packages → tag `sha-<7>` da imagem única | `Parameter FrontendTag` (só `^sha-[0-9a-f]{7}$`) |
| `BACKEND_IMAGE` | não | `ghcr.io/pi-ams-2025-2026/backend-java` | minúsculas, sem tag nem digest (mesmo regex do `deploy.sh`) | — | `Parameter BackendImage` (padrão igual) |
| `FRONTEND_IMAGE` | não | `ghcr.io/pi-ams-2025-2026/frontend-nextjs` | idem | — | `Parameter FrontendImage` (padrão igual) |

As imagens são públicas: não há usuário nem token de registry.
As imagens publicadas hoje são **somente `linux/amd64`**: use instâncias
x86_64 (`t3.*`). O bootstrap confere a arquitetura de cada imagem baixada.

### 1.4 E-mail (SMTP)

| Variável | Obrig. | Padrão | Validação | Origem no console | CloudFormation (`gini.yaml`) |
| --- | --- | --- | --- | --- | --- |
| `ENABLE_MAILPIT` | não | `true` | `true` \| `false`. Com `true`, `SMTP_HOST` precisa ser `mailpit`; com `false`, precisa ser outro host. | — | `Parameter EnableMailpit` (`AllowedValues: [true, false]`) |
| `SMTP_HOST` | não | `mailpit` | `mailpit` ou nome DNS | — | não exposto: o template só usa o Mailpit (padrões do bootstrap) |
| `SMTP_PORT` | não | `1025` | numérica | — | não exposto |
| `SMTP_USERNAME` | não² | vazio | sem aspas simples nem quebra de linha | — | não exposto |
| `SMTP_PASSWORD` | não² | vazio | idem; nunca impressa | — | não exposto |
| `SMTP_AUTH` | não | `false` | `true` \| `false` | — | não exposto |
| `SMTP_STARTTLS` | não | `false` | `true` \| `false` | — | não exposto |
| `SMTP_FROM` | não | `noreply@gini.local` | formato de e-mail | — | não exposto |

² Obrigatórias quando `SMTP_AUTH=true`. Os padrões são exatamente os do Mailpit
(ADR-011); só mexa nessas variáveis para usar um SMTP real com
`ENABLE_MAILPIT=false`.

### 1.5 Operação do script

| Variável | Obrig. | Padrão | Validação | Origem no console | CloudFormation (`gini.yaml`) |
| --- | --- | --- | --- | --- | --- |
| `INFRA_REF` | não | `main` | `^[A-Za-z0-9._/-]{1,100}$`, sem `..`; **aviso** se `main` | tag ou commit deste repositório | `Parameter InfraRef` (sem padrão: obriga escolher tag ou commit) |
| `COMPOSE_VERSION` | não | `v5.7.2` | `^vX.Y.Z$` (nunca `latest`) | — | fixo no script (não vira parâmetro) |
| `COMPOSE_SHA256` | não³ | checksum oficial da versão padrão para a arquitetura | 64 hexadecimais minúsculos | — | fixo no script |
| `HEALTH_TIMEOUT` | não | `300` | inteiro ≥ 30 (segundos) | — | fixo (padrão) |
| `DRY_RUN` | não | `0` | `0` \| `1`. Com `1`: só valida e imprime o plano; não exige root nem Amazon Linux e não altera nada. | — | não usado |

³ Obrigatório se `COMPOSE_VERSION` for diferente da padrão. Pegue o valor no
`checksums.txt` da release em <https://github.com/docker/compose/releases> —
nunca estime.

---

## 2. Recursos do console → CloudFormation

Valores que **não** são parâmetros do bootstrap, mas que o template
reproduz. No template, os nomes são `<NamePrefix>-…`; com o padrão
`NamePrefix=gini`, ficam iguais aos do runbook.

| Console (manual) | Valor | CloudFormation (`gini.yaml`) |
| --- | --- | --- |
| VPC `gini-vpc` (assistente "VPC e mais") | `10.0.0.0/16`, 2 AZs, 2 sub-redes públicas, 2 privadas, **sem NAT**, DNS habilitado | `AWS::EC2::VPC`, 4× `AWS::EC2::Subnet`, `AWS::EC2::InternetGateway` + `VPCGatewayAttachment`, `RouteTable`/`Route`/`SubnetRouteTableAssociation` |
| IP público automático nas sub-redes públicas | habilitado | `Subnet.MapPublicIpOnLaunch: true` |
| SG `gini-sg-alb` | entrada TCP 80 e 8080 de `0.0.0.0/0` | `AWS::EC2::SecurityGroup` |
| SG `gini-sg-ec2` | entrada TCP 3000 e 8080 **só** de `gini-sg-alb`; sem SSH | `AWS::EC2::SecurityGroup` + `SourceSecurityGroupId: !Ref SgAlb` |
| SG `gini-sg-bd` | entrada TCP 5432 **só** de `gini-sg-ec2` | `AWS::EC2::SecurityGroup` + `SourceSecurityGroupId: !Ref SgEc2` |
| Grupo de sub-redes do RDS `gini-db-subnets` | 2 sub-redes privadas | `AWS::RDS::DBSubnetGroup` |
| RDS `gini-db` | PostgreSQL 17.x, `db.t4g.micro`, 20 GiB gp3, Single-AZ, sem acesso público, banco inicial `gini` | `AWS::RDS::DBInstance` (`EngineVersion` e `DBInstanceClass` parâmetros, `PubliclyAccessible: false`, `MultiAZ: false`, `DeletionProtection: false`, `DeletionPolicy: Delete`) |
| Target Group `gini-tg-frontend` | instâncias, HTTP 3000, health `/api/health`, matcher 200 | `AWS::ElasticLoadBalancingV2::TargetGroup` (`Targets` com as duas instâncias) |
| Target Group `gini-tg-backend` | instâncias, HTTP 8080, health `/actuator/health`, matcher 200 | idem |
| ALB `gini-lb` | internet-facing, 2 sub-redes públicas, SG `gini-sg-alb` | `AWS::ElasticLoadBalancingV2::LoadBalancer` |
| Listener 80 | → `gini-tg-frontend` | `AWS::ElasticLoadBalancingV2::Listener` |
| Listener 8080 | → `gini-tg-backend` | `AWS::ElasticLoadBalancingV2::Listener` |
| Launch template `gini-template` | AL2023 x86_64, `t3.small`, 20 GiB gp3, `LabInstanceProfile`, IMDSv2, user data | `AWS::EC2::LaunchTemplate` (`UserData: !Base64 !Sub …`) |
| AMI | Amazon Linux 2023 (x86_64) | `Parameter AmiId` do tipo `AWS::SSM::Parameter::Value<AWS::EC2::Image::Id>` com padrão `/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64` (se o lab negar a leitura, veja [`cloudformation/README.md` §8](cloudformation/README.md#8-falhas-na-criação)) |
| Tipo de instância | `t3.small` | `Parameter InstanceType` (`AllowedValues: [t3.micro, t3.small, t3.medium]`) |
| Instâncias `gini-app1`, `gini-app2` | uma em cada sub-rede pública (AZs diferentes), tag `Name` distinta | 2× `AWS::EC2::Instance` com `LaunchTemplate` + `SubnetId` + `Tags` |
| Perfil de instância | `LabInstanceProfile` (já existe; não criar IAM) | `Parameter InstanceProfileName` (padrão `LabInstanceProfile`) |
| Par de chaves | nenhum (acesso por Session Manager) | omitido |

---

## 3. Segredos

`DB_PASSWORD`, `JWT_SECRET` e `SMTP_PASSWORD` são os únicos segredos.

- **Nunca** são gerados pelo bootstrap: o aluno gera **uma vez** e informa o
  mesmo valor nas duas instâncias (senão o login feito numa instância é
  rejeitado pela outra, e o backend não conecta ao RDS).
- O bootstrap os grava só em `/opt/gini/aws/.env` (modo `600`, dono root) e
  nunca os imprime (aparecem como `******** (N caracteres)`).
- **Risco aceito no laboratório:** o user data **não é sigiloso**. Ele aparece
  no console (Ações → Configurações da instância → Editar dados do usuário),
  nas versões do launch template e nos metadados da instância
  (`169.254.169.254`), acessíveis a qualquer processo dentro dela. Uma cópia
  fica em `/var/lib/cloud/instance/` (somente root).
- **Alternativa (não implementada):** SSM Parameter Store com `SecureString`
  (`/gini/db-password`, `/gini/jwt-secret`); o bootstrap leria com
  `aws ssm get-parameter --with-decryption`, e o user data passaria só os
  **nomes**. Exige que o `LabRole` permita `ssm:GetParameter` e `kms:Decrypt`
  na chave `aws/ssm` — **confira no seu Learner Lab** antes de adotar
  (teste no CloudShell e numa instância:
  `aws ssm get-parameter --name /gini/teste --with-decryption`). No
  CloudFormation, o equivalente é o tipo de parâmetro
  `AWS::SSM::Parameter::Value<String>` ou referências dinâmicas
  `{{resolve:ssm-secure:...}}` (estas só são aceitas em alguns recursos, como
  `MasterUserPassword` do RDS — não no `UserData`).

---

## 4. Parâmetros só do template

Não existem no bootstrap nem no console: controlam nomes e o monitoramento da
stack.

| Parameter | Padrão | Validação | Para quê |
| --- | --- | --- | --- |
| `NamePrefix` | `gini` | `^[a-z][a-z0-9-]{0,14}$` | prefixo de todos os nomes (`<prefixo>-lb`, `<prefixo>-db`, …); troque para coexistir com outro ambiente na conta |
| `EnableMonitoring` | `true` | `true` \| `false` | cria o dashboard `<prefixo>-aws`, os 11 alarmes e o tópico SNS `<prefixo>-alertas` |
| `AlertEmail` | vazio | vazio ou e-mail | assinatura de e-mail do tópico SNS (precisa ser confirmada) |
| `DbEngineVersion` | `17` | major ou `major.minor` | versão do RDS (major igual à do [ADR-008](../docs/decisoes-tecnicas.md#adr-008--postgresql-17-postgres17-alpine)) |
| `DbInstanceClass` | `db.t4g.micro` | `AllowedValues` | classe do RDS |
| `InstanceType` | `t3.small` | `t3.micro` \| `t3.small` \| `t3.medium` | tipo das EC2 (x86_64) |
| `AmiId` | parâmetro público do SSM da AL2023 x86_64 | tipo `AWS::SSM::Parameter::Value<AWS::EC2::Image::Id>` | AMI das EC2 |
| `InstanceProfileName` | `LabInstanceProfile` | — | perfil de instância existente |

Monitoramento criado (detalhes em [`cloudformation/README.md` §6](cloudformation/README.md#6-monitoramento)):

| Console (equivalente manual) | CloudFormation |
| --- | --- |
| SNS → tópico `gini-alertas` + assinatura de e-mail | `AWS::SNS::Topic` + `AWS::SNS::Subscription` (condição `ComEmail`) |
| CloudWatch → Alarmes (11) | `AWS::CloudWatch::Alarm` com `AlarmActions` e `OKActions` no tópico |
| CloudWatch → Dashboard `gini-aws` | `AWS::CloudWatch::Dashboard` |
