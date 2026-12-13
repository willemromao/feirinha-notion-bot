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
cobre o backend S3 e concede leitura do arquivo de configuração do próprio
ambiente. As permissões para gerenciar recursos AWS são atribuídas
separadamente. Restrinja também o acesso a planos e versões do estado, pois
podem conter credenciais.

```bash
terraform -chdir=infra/bootstrap init
terraform -chdir=infra/bootstrap plan -var="bucket_name=feirinha-notion-bot-tfstate-$TF_VAR_account_id"
terraform -chdir=infra/bootstrap apply -var="bucket_name=feirinha-notion-bot-tfstate-$TF_VAR_account_id"
terraform -chdir=infra/bootstrap output
```

Para recuperar o estado, suspenda execuções do ambiente, identifique a versão
correta do objeto no S3 e preserve uma cópia da versão atual. Restaure a versão
confirmada para a mesma chave e revise um plano antes de retomar operações.
Use o workspace `default` de cada raiz.

## Configuração remota de DEV e PROD

Em um novo checkout, autentique o perfil AWS e execute:

```bash
aws login --profile feirinha
export AWS_PROFILE=feirinha
scripts/terraform-env.sh dev plan
scripts/terraform-env.sh prod plan
```

O script usa a região configurada no perfil (ou `AWS_REGION`), localiza o
bucket pela conta autenticada e inicializa o backend. O S3 guarda as
configurações em `dev/inputs.tfvars` e `prod/inputs.tfvars`. O arquivo usado
no plano é baixado para um caminho temporário com acesso restrito e removido
ao final. Configure `FEIRINHA_STATE_BUCKET` se o bootstrap usou um nome de
bucket personalizado.

Para configurar um ambiente pela primeira vez, prepare a configuração a
partir de `infra/AMBIENTE/inputs.tfvars.example` e publique no bucket:

```bash
environment=dev
account_id=$(aws sts get-caller-identity --query Account --output text)
bucket="${FEIRINHA_STATE_BUCKET:-feirinha-notion-bot-tfstate-$account_id}"
aws s3api put-object --bucket "$bucket" --expected-bucket-owner "$account_id" \
  --key "$environment/inputs.tfvars" --body CAMINHO_DO_ARQUIVO \
  --server-side-encryption AES256 --if-none-match '*'
```

Para editar configuração existente, obtenha a versão atual com `get-object`,
edite uma cópia temporária e publique com `put-object --if-match ETAG` usando
o ETag retornado no download. Rode um plano depois da atualização. Guarde
tokens e chaves exclusivamente no Parameter Store.

Para salvar e aplicar um plano revisado, forneça um caminho absoluto:

```bash
scripts/terraform-env.sh prod plan -out=/tmp/feirinha-prod.tfplan
scripts/terraform-env.sh prod apply-plan /tmp/feirinha-prod.tfplan
```

## DEV

1. Crie o bot no BotFather e compartilhe a base de testes com a integração
   Notion de DEV. Publique a configuração de infraestrutura no S3. Use um
   segredo de webhook próprio de DEV e cadastre as credenciais no Parameter
   Store.
2. Execute os comandos abaixo. Revise o plano para confirmar que todos os
   recursos novos pertencem a DEV. Cadastre o parâmetro antes de registrar
   o webhook.

```bash
scripts/package-lambda.sh
scripts/terraform-env.sh dev plan -out=/tmp/feirinha-dev.tfplan
scripts/terraform-env.sh dev apply-plan /tmp/feirinha-dev.tfplan
scripts/terraform-env.sh dev output -raw webhook_url
```

3. Consulte `getMe` e `getWebhookInfo` com o token de DEV e confirme a
   identidade do bot e que seu ID difere do bot de PROD antes de usar `setWebhook` com a URL de DEV e seu
   `secret_token`. Use o cliente Telegram ou os scripts do repositório em
   uma sessão privada, mantendo as credenciais fora do histórico do shell.
   Compare a URL do webhook de PROD antes e depois.
4. Envie um recibo de teste como usuário autorizado e confirme a gravação na
   base de testes. Reenvie o mesmo update, com o mesmo `update_id`, para
   verificar a deduplicação pela tabela de DEV. Confirme que um header
   `X-Telegram-Bot-Api-Secret-Token` inválido recebe HTTP 200 com
   `ok: false` e `error: Unauthorized`, e que um remetente fora da lista
   não grava no Notion. Use cargas de teste próprias e
   preserve a privacidade dos dados.

## Credenciais no Parameter Store

Cada ambiente usa um parâmetro `SecureString` Standard com uma chave KMS
própria. O Terraform cria as chaves e políticas. Cadastre o valor fora do
Terraform, após criar a chave do ambiente:

```bash
python3 -m pip install -r requirements.txt
python3 scripts/put-parameter-store-config.py dev
python3 scripts/validate-credentials.py dev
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

### Transição de ambientes existentes

Provisione primeiro a chave KMS, o alias e as políticas do ambiente.
Cadastre as credenciais diretamente no Parameter Store. Publique o código
compatível e só então aplique a configuração que troca os valores da Lambda
por `APP_ENV`, `SSM_PARAMETER_PATH` e `LOG_LEVEL`. Valide DEV antes de
repetir em PROD. O código lê variáveis legadas somente quando
`SSM_PARAMETER_PATH` está ausente, para permitir essa ordem de publicação.

Estados, planos, backups e versões anteriores do S3 podem conter os valores
da configuração anterior. Após validar a migração, descarte as cópias
históricas com credenciais conforme a política de retenção da conta e
coordene a rotação dos tokens que constavam nessas versões. O fluxo atual
mantém o valor do parâmetro fora do estado.

## Deploy manual e logs

O Terraform usa o ZIP na criação e preserva deploys de código posteriores.
Publique a mesma versão do artefato validado em DEV quando promover código
para PROD. O comando de deploy abaixo usa DEV como exemplo.

```bash
scripts/package-lambda.sh
function_name=$(scripts/terraform-env.sh dev output -raw function_name)
aws lambda update-function-code --function-name "$function_name" --zip-file fileb://build/lambda.zip
aws lambda wait function-updated --function-name "$function_name"
aws logs tail "/aws/lambda/$function_name" --follow
python3 -m unittest discover -s tests -p 'test*.py'
```

## Operação de PROD

A infraestrutura de PROD já foi importada para o estado remoto. O bloco
`existing` de `prod/inputs.tfvars` no S3 descreve os nomes e as propriedades que o módulo
usa para manter os recursos atuais. Preserve os valores da API, da Lambda,
da tabela e do IAM ao editar o arquivo.

Para revisar alterações de infraestrutura:

```bash
scripts/terraform-env.sh prod plan
```

Revise o plano antes de aplicar. Trate qualquer substituição proposta para a
API, a Lambda ou a tabela separadamente. Para atualizar somente o código,
use o mesmo ZIP validado em DEV e o procedimento de deploy manual acima,
consultando o nome da função na raiz de PROD.
