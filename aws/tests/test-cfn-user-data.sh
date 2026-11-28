#!/usr/bin/env bash
#
# test-cfn-user-data.sh — Confere que o UserData do template CloudFormation
# (aws/cloudformation/gini.yaml) continua espelhando o aws/user-data.sh.
#
# Sem AWS e sem dependências além de bash, grep, sed e awk:
#   bash aws/tests/test-cfn-user-data.sh
#
# Verifica:
#   1. toda variável exportada pelo user-data.sh também é exportada no template;
#   2. as linhas que baixam e executam o bootstrap são idênticas nos dois;
#   3. o user-data.sh não usa a forma "cifrão + chave" (quebraria o Fn::Sub);
#   4. o template não usa "cifrão + chave" do bash fora das referências
#      esperadas do CloudFormation (só ${Nome}, ${Recurso.Atributo}, ${AWS::...}).
#
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
USER_DATA="${RAIZ}/aws/user-data.sh"
TEMPLATE="${RAIZ}/aws/cloudformation/gini.yaml"

falhas=0
ok()    { printf '  ok   %s\n' "$*"; }
falhou(){ printf '  FALHA %s\n' "$*"; falhas=$((falhas + 1)); }

# Bloco do UserData no template, sem a indentação do YAML.
bloco_template="$(awk '/# BEGIN USER DATA/{f=1;next} /# END USER DATA/{f=0} f' "${TEMPLATE}" \
                  | sed -E 's/^[[:space:]]+//')"
[[ -n "${bloco_template}" ]] || { echo "Marcadores BEGIN/END USER DATA não encontrados em ${TEMPLATE}"; exit 1; }

echo "UserData: aws/user-data.sh x aws/cloudformation/gini.yaml"

# 1. Variáveis exportadas ---------------------------------------------------
vars_user_data="$(grep -oE '^export [A-Z_]+=' "${USER_DATA}" | sed -E 's/^export //; s/=$//' | sort -u)"
vars_template="$(printf '%s\n' "${bloco_template}" | grep -oE '^export [A-Z_]+=' | sed -E 's/^export //; s/=$//' | sort -u)"
faltando="$(comm -23 <(printf '%s\n' "${vars_user_data}") <(printf '%s\n' "${vars_template}"))"
if [[ -z "${faltando}" ]]; then
  ok "as $(printf '%s\n' "${vars_user_data}" | wc -l | tr -d ' ') variáveis do user-data.sh existem no template"
else
  falhou "variáveis do user-data.sh ausentes no template: $(printf '%s\n' "${faltando}" | tr '\n' ' ')"
fi

# 2. Download e execução do bootstrap ----------------------------------------
cauda() { grep -E '^(curl |[[:space:]]*"https://raw\.githubusercontent\.com/|bash /root/)' ; }
cauda_user_data="$(sed -E 's/^[[:space:]]+//' "${USER_DATA}" | cauda)"
cauda_template="$(printf '%s\n' "${bloco_template}" | cauda)"
if [[ -n "${cauda_user_data}" && "${cauda_user_data}" == "${cauda_template}" ]]; then
  ok "download e execução do bootstrap idênticos"
else
  falhou "download/execução do bootstrap divergem:"
  diff <(printf '%s\n' "${cauda_user_data}") <(printf '%s\n' "${cauda_template}") || true
fi

# 3. user-data.sh sem "cifrão + chave" ---------------------------------------
# shellcheck disable=SC2016  # o padrão é literal de propósito
if grep -q '\${' "${USER_DATA}"; then
  # shellcheck disable=SC2016
  falhou "aws/user-data.sh usa cifrão + chave (linhas: $(grep -n '\${' "${USER_DATA}" | cut -d: -f1 | tr '\n' ' '))"
else
  ok "user-data.sh sem cifrão + chave"
fi

# 4. Referências do template só no formato do CloudFormation -----------------
invalidas="$(printf '%s\n' "${bloco_template}" | grep -oE '\$\{[^}]*\}' \
             | grep -vE '^\$\{(AWS::[A-Za-z]+|[A-Za-z0-9]+(\.[A-Za-z0-9]+)*)\}$' || true)"
if [[ -z "${invalidas}" ]]; then
  ok "UserData do template só com referências do CloudFormation"
else
  falhou "referências inesperadas no UserData do template: $(printf '%s\n' "${invalidas}" | tr '\n' ' ')"
fi

if (( falhas > 0 )); then
  echo "RESULTADO: ${falhas} falha(s)."
  exit 1
fi
echo "RESULTADO: tudo certo."
