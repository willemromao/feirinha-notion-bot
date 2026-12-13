# Operação com Terraform

DEV usa um bot Telegram próprio, a base Notion de testes, a própria função, API,
role, tabela e logs. PROD continua no endpoint atual. Os comandos abaixo
partem da raiz do repositório.

## Conta e estado remoto

Configure o perfil local `feirinha` com o método de autenticação da conta.
Confirme que a conta retornada é a da stack de produção. Use a mesma região
para DEV e PROD.

```bash
export AWS_PROFILE=feirinha
export AWS_REGION=REGIAO_DA_STACK
aws sts get-caller-identity
export TF_VAR_region="$AWS_REGION"
export TF_VAR_account_id="$(aws sts get-caller-identity --query Account --output text)"
umask 077
```

Com uma identidade de administração, inicialize o backend uma vez. Escolha um
nome de bucket globalmente único e mantenha o estado local de bootstrap em
armazenamento protegido com backup. Anexe a política exibida em
`state_policy_arns` ao principal correspondente de cada ambiente. A política
cobre o backend S3. As permissões para gerenciar recursos AWS são atribuídas
separadamente. Restrinja também o acesso a planos e versões do estado, pois
podem conter credenciais.

```bash
terraform -chdir=infra/bootstrap init
terraform -chdir=infra/bootstrap plan -var='bucket_name=NOME_DO_BUCKET'
terraform -chdir=infra/bootstrap apply -var='bucket_name=NOME_DO_BUCKET'
terraform -chdir=infra/bootstrap output
```

Para recuperar o estado, suspenda execuções do ambiente, identifique a versão
correta do objeto no S3 e preserve uma cópia da versão atual. Restaure a versão
confirmada para a mesma chave e revise um plano antes de retomar operações.
Use o workspace `default` de cada raiz.

## DEV

1. Crie o bot no BotFather e compartilhe a base de testes com a integração
   Notion de DEV. Preencha os modelos em `infra/dev`, usando
   `backend.local.hcl` e `dev.tfvars` como nomes locais. Use um segredo de
   webhook próprio de DEV e cadastre a configuração no Parameter Store.
2. Execute os comandos abaixo. Revise o plano para confirmar que todos os
   recursos novos pertencem a DEV. Cadastre o parâmetro antes de registrar
   o webhook.

```bash
scripts/package-lambda.sh
terraform -chdir=infra/dev init -backend-config=backend.local.hcl
terraform -chdir=infra/dev plan -var-file=dev.tfvars -out=dev.tfplan
terraform -chdir=infra/dev apply dev.tfplan
terraform -chdir=infra/dev output -raw webhook_url
```

3. Valide as credenciais de DEV e registre o webhook com a URL fornecida
   pela raiz Terraform de DEV.

```bash
python scripts/validate-credentials.py dev
python scripts/webhook.py dev set --url "$(terraform -chdir=infra/dev output -raw webhook_url)"
python scripts/webhook.py dev status
```

4. Envie uma foto de um recibo de teste para o bot de DEV como o usuário
   autorizado, com a forma de pagamento na legenda. Confirme a resposta do
   bot e a gravação na base de testes. Para testar deduplicação, invoque a
   função DEV duas vezes com o mesmo envelope de evento e o mesmo
   `update_id`. O evento precisa ter `headers` com o segredo do webhook de
   DEV e `body` como string JSON de um update Telegram. Se usar uma captura
   de teste, mantenha o arquivo em `event.json` local com permissões restritas.
   A segunda invocação deve retornar `Already processed`. Um header
   inválido deve retornar HTTP 200 com `error: Unauthorized`, e um remetente
   não autorizado deve receber `User not authorized`, sem gravação no Notion.

```bash
function_name=$(terraform -chdir=infra/dev output -raw function_name)
aws lambda invoke --function-name "$function_name" --payload fileb://event.json /tmp/feirinha-dev-response.json
```

Para remover o webhook de DEV, execute `python scripts/webhook.py dev delete`.
O comando mantém os updates pendentes no Telegram.

## Credenciais no Parameter Store

Cada ambiente usa um parâmetro `SecureString` Standard com uma chave KMS
própria. O Terraform cria as chaves e políticas. Cadastre o valor fora do
Terraform, após criar a chave do ambiente:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/put-parameter-store-config.py dev
python scripts/validate-credentials.py dev
```

O cadastro pede um JSON em uma linha com entrada oculta. DEV e PROD usam
`TELEGRAM_BOT_TOKEN`, `TELEGRAM_SECRET_TOKEN`, `OPENAI_API_KEY`,
`AUTHORIZED_USER_ID`, `NOTION_DATABASE_ID` e `NOTION_TOKEN`. Todos os
valores são strings. Informe um único ID numérico do Telegram por
ambiente, use credenciais de OpenAI e Telegram exclusivas e conecte cada
integração Notion somente à base do próprio ambiente.

Use `--overwrite` para atualizar o conjunto de credenciais ou
`--replace-telegram-token` para informar apenas um novo token de bot. A Lambda
recarrega o parâmetro em até cinco minutos nas instâncias quentes. Ao trocar
o token do bot ou o segredo do webhook, coordene a atualização do webhook
no Telegram e valide novamente o fluxo. Para PROD, execute o cadastro e a
validação com o argumento `prod`.

Cada role da Lambda lê somente o ARN do próprio parâmetro. A descriptografia
exige a chave KMS do ambiente, uso via SSM e o contexto do mesmo ARN. As
roles de deploy podem publicar código com as permissões da Lambda, sem
leitura do parâmetro.

Para operação humana, autentique o perfil local com
`aws login --profile feirinha` e use essa sessão temporária. As políticas
gerenciadas de operação por ambiente estão disponíveis no output
`secrets_operator_policy_name`. Se a conta adotar o IAM Identity Center,
essas políticas podem ser associadas a conjuntos de permissões separados
para DEV e PROD.

A Lambda exige `APP_ENV` e `SSM_PARAMETER_PATH` correspondentes. Se o
parâmetro estiver inacessível ou inválido, o webhook retorna HTTP 503.

Estados, planos, backups e versões anteriores do S3 podem conter valores
da configuração antiga. Descarte cópias históricas com credenciais conforme
a política de retenção da conta e coordene a rotação dos tokens que constavam
nessas versões.

## Deploy manual e logs

O Terraform usa o ZIP na criação e preserva deploys de código posteriores.
Publique a mesma versão do artefato validado em DEV quando promover código
para PROD. O comando de deploy abaixo usa DEV como exemplo.

```bash
python -m unittest discover -s tests -p 'test*.py'
scripts/package-lambda.sh
function_name=$(terraform -chdir=infra/dev output -raw function_name)
aws lambda update-function-code --function-name "$function_name" --zip-file fileb://build/lambda.zip
aws lambda wait function-updated --function-name "$function_name"
aws logs tail "/aws/lambda/$function_name" --follow
```

## Operação de PROD

A infraestrutura de PROD já foi importada para o estado remoto. O bloco
`existing` de `prod.tfvars` descreve os nomes e as propriedades que o módulo
usa para manter os recursos atuais. Preserve os valores da API, da Lambda,
da tabela e do IAM ao editar o arquivo.

Use `backend.local.hcl` e `prod.tfvars` a partir dos modelos de
`infra/prod`. Para revisar alterações de infraestrutura:

```bash
terraform -chdir=infra/prod init -backend-config=backend.local.hcl
terraform -chdir=infra/prod plan -var-file=prod.tfvars -out=prod.tfplan
```

Revise o plano antes de aplicar. Trate qualquer substituição proposta para a
API, a Lambda ou a tabela separadamente. Para atualizar somente o código,
use o mesmo ZIP validado em DEV e o procedimento de deploy manual acima,
consultando o nome da função na raiz de PROD.
