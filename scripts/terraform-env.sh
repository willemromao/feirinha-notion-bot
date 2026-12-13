#!/usr/bin/env bash
set -euo pipefail

usage() {
    printf 'Uso: %s <dev|prod|cicd> <init|plan|apply|apply-plan|output> [opções]\n' "$0" >&2
    exit 2
}

[[ $# -ge 2 ]] || usage
environment=$1
action=$2
shift 2
case "$environment" in dev|prod|cicd) ;; *) usage ;; esac
case "$action" in
    init) [[ $# -eq 0 ]] || usage ;;
    plan|apply|output) ;;
    apply-plan) [[ $# -eq 1 ]] || usage ;;
    *) usage ;;
esac

repository=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
root="$repository/infra/$environment"
region=${AWS_REGION:-${AWS_DEFAULT_REGION:-}}
if [[ -z "$region" ]]; then
    region=$(aws configure get region || true)
fi
if [[ -z "$region" ]]; then
    printf 'Configure a região AWS no perfil ou em AWS_REGION.\n' >&2
    exit 1
fi

account=$(aws sts get-caller-identity --region "$region" --query Account --output text)
if [[ ! "$account" =~ ^[0-9]{12}$ ]]; then
    printf 'Não foi possível identificar a conta AWS.\n' >&2
    exit 1
fi
bucket=${FEIRINHA_STATE_BUCKET:-"feirinha-notion-bot-tfstate-$account"}
terraform=(terraform "-chdir=$root")
"${terraform[@]}" init -input=false \
    "-backend-config=bucket=$bucket" \
    "-backend-config=region=$region" \
    "-backend-config=allowed_account_ids=[\"$account\"]" >&2

if [[ $("${terraform[@]}" workspace show) != default ]]; then
    printf 'Use o workspace default da raiz de %s.\n' "$environment" >&2
    exit 1
fi

case "$action" in
    init) exit 0 ;;
    output) exec "${terraform[@]}" output "$@" ;;
    apply-plan)
        "${terraform[@]}" show -json "$1" | python3 -c '
import json
import sys

try:
    plan = json.load(sys.stdin)
    root = plan["configuration"]["root_module"]
    if "bot" in root.get("module_calls", {}):
        environment = root["module_calls"]["bot"]["expressions"]["environment"]["constant_value"]
    else:
        environment = plan["variables"]["environment"]["value"]
    account = plan["variables"]["account_id"]["value"]
    region = plan["variables"]["region"]["value"]
except (ValueError, TypeError, KeyError):
    sys.exit("Não foi possível confirmar o destino do plano salvo.")

if (environment, account, region) != tuple(sys.argv[1:]):
    sys.exit("O destino do plano salvo diverge do ambiente, da conta ou da região selecionados.")
' "$environment" "$account" "$region"
        exec "${terraform[@]}" apply "$1"
        ;;
esac

umask 077
inputs=$(mktemp "${TMPDIR:-/tmp}/feirinha-$environment.XXXXXX")
trap 'unlink -- "$inputs"' EXIT
aws s3api get-object --region "$region" --expected-bucket-owner "$account" \
    --bucket "$bucket" --key "$environment/inputs.tfvars" "$inputs" >/dev/null
"${terraform[@]}" "$action" "-var-file=$inputs" "$@"
