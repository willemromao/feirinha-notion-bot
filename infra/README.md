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

3. Valide as credenciais de DEV e registre o webhook com a URL fornecida
   pela raiz Terraform de DEV.

```bash
python scripts/validate-credentials.py dev
python scripts/webhook.py dev set --url "$(terraform -chdir=infra/dev output -raw webhook_url)"
python scripts/webhook.py dev status
```

4. Ative o Worker seguindo a sequência de implantação abaixo. Envie uma foto
   de um recibo de teste com a forma de pagamento na legenda e confirme a
   resposta do bot e o cadastro na base de testes. Para testar deduplicação,
   reenvie o mesmo update no webhook de DEV. O receptor deve responder
   `Queued` após publicar no SQS. O Worker deve registrar `ALREADY_HANDLED`
   e manter o mesmo número de páginas no Notion. Um header inválido deve
   retornar `Unauthorized` e um remetente inválido deve retornar
   `User not authorized`, ambos sem publicação na fila.

Para remover o webhook de DEV, execute `python scripts/webhook.py dev delete`.
O comando mantém os updates pendentes no Telegram.

## Credenciais no Parameter Store

Cada ambiente usa um parâmetro `SecureString` Standard. Novas gravações usam
a chave gerenciada pela AWS `alias/aws/ssm`. O Terraform mantém temporariamente
as chaves próprias e suas permissões para leitura de versões antigas. Cadastre
o valor fora do Terraform:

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

Cada role da Lambda lê somente o ARN do próprio parâmetro. Durante a migração, a permissão de descriptografia da chave antiga
é limitada ao uso via SSM e ao contexto do ARN do ambiente. As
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

### Migração das chaves próprias

Execute uma vez por ambiente, primeiro DEV e depois PROD. Use a conta e a
região corretas e uma identidade com acesso ao parâmetro e à chave antiga.
Suspenda alterações concorrentes no parâmetro durante a operação. O comando
lê a configuração existente e grava uma nova versão com `alias/aws/ssm`,
sem solicitar ou imprimir os valores. A gravação não é transacional com
outras alterações do parâmetro.

```bash
python scripts/put-parameter-store-config.py dev --migrate-key
python scripts/validate-credentials.py dev --worker
aws ssm describe-parameters --parameter-filters "Key=Name,Option=Equals,Values=/feirinha-notion-bot/dev/bot-config" --query 'Parameters[].{Name:Name,Version:Version,KeyId:KeyId,Tier:Tier}'
```

Confirme a chave efetiva no console do Parameter Store ou compare o KeyId
com o resultado de `aws kms describe-key --key-id alias/aws/ssm --query KeyMetadata.KeyId`.
O SSM pode retornar o ID ou ARN da chave. Valide o fluxo real do bot DEV,
aguarde a atualização do cache de até cinco minutos e repita em PROD usando
`prod` nos comandos. Preserve as chaves antigas durante essa validação.

Antes de retirar as chaves, examine o histórico dos parâmetros com acesso
restrito (não imprima valores), versões do S3, backups e outros consumidores
das chaves. Defina a retenção e o procedimento de recuperação. Versões antigas
do SSM podem continuar criptografadas com a chave anterior. A migração da
versão atual não recriptografa o histórico.

Após confirmar que nenhuma dependência necessária permanece, faça uma mudança
separada no Terraform para remover as referências às chaves e aliases antigos,
as declarações dos recursos e as permissões KMS legadas. Revise os planos DEV e
PROD e trate a proteção `prevent_destroy` explicitamente antes da retirada.
Agende a exclusão com a janela de 30 dias e confirme o custo no Cost Explorer
após a exclusão efetiva. A exclusão é irreversível e impede a recuperação de
dados ainda dependentes dessas chaves. Preserve as permissões SSM restritas
ao ARN de cada ambiente e revise permissões herdadas dos principals.

## Entrega contínua

O [guia de CI/CD](cicd/README.md) descreve a configuração do CodePipeline,
a ativação dos aliases e a aprovação de PROD. Com o pipeline em operação,
use o fluxo manual abaixo somente para implantação inicial ou manutenção
coordenada com os estágios de deploy pausados.

## Deploy manual e logs

O Terraform usa o ZIP na criação e preserva deploys de código posteriores
nas duas funções. Publique o mesmo `build/lambda.zip` no receptor e no Worker.
Revise o plano de cada ambiente e preserve o endpoint, a tabela e a configuração
existente.

### Primeiro corte para SQS

1. Na base Notion do ambiente, crie `ID de Processamento` como texto
   (Rich text na API). A propriedade pode ficar oculta nas views.
   Valide com `python scripts/validate-credentials.py dev --worker`.
2. Execute a suíte e gere o ZIP. Provisione a infraestrutura com
   `worker_enabled=false`. O receptor anterior continua atendendo durante
   esse preparo.
3. Guarde o ZIP anterior e a concorrência reservada do receptor. Pause o
   receptor com concorrência reservada zero e aguarde o timeout anterior
   de 180 segundos para drenar as invocações síncronas. Nesse intervalo
   o Telegram pode reenviar os eventos recebidos com erro.
4. Publique o ZIP nas duas funções e aguarde o status `Successful`.
   Gere e revise o plano com `-var=worker_enabled=true` e aplique. Esse
   plano também retira do receptor a escrita legada na tabela.
5. Restaure a configuração de concorrência anterior do receptor. Se ele
   era sem reserva, use `aws lambda delete-function-concurrency`.
   Mantenha `worker_enabled = true` no arquivo de inputs do ambiente no S3
   para que os planos seguintes mantenham o consumo habilitado.

Comandos de publicação e logs para DEV.

```bash
python -m unittest discover -s tests -p 'test*.py'
scripts/package-lambda.sh
webhook=$(scripts/terraform-env.sh dev output -raw function_name)
worker=$(scripts/terraform-env.sh dev output -raw worker_function_name)
for function_name in "$webhook" "$worker"; do
  aws lambda update-function-code --function-name "$function_name"     --zip-file fileb://build/lambda.zip --query LastUpdateStatus
  aws lambda wait function-updated --function-name "$function_name"
done
aws logs tail "/aws/lambda/$worker" --follow
```

### Inspeção da DLQ e retomada

Use as métricas nativas `ApproximateNumberOfMessagesVisible` da DLQ e
`ApproximateAgeOfOldestMessage` da fila principal no CloudWatch. Obtenha
as URLs da fila e da DLQ com os outputs `receipt_queue_url` e
`receipt_dlq_url`. Inspecione a DLQ na conta e no ambiente corretos.
Os logs do Worker permitem correlacionar `update_id`, tentativa, estado
e contagem de produtos confirmados. Guarde envelopes de teste localmente
com permissões restritas se precisar reproduzir eventos.

- Para uma falha transitória, corrija a causa e confira o checkpoint na
  tabela do ambiente. Se o estado estiver em `FAILED` ou houver lock
  expirado, verifique a data original no corpo da mensagem e republique
  apenas o envelope selecionado enquanto tiver menos de 14 dias. Confirme
  o envio antes de remover a cópia da DLQ. Consulte o Notion e os logs
  se o checkpoint estiver ausente. Um evento antigo exige revisão manual.
- Em `NEEDS_REVIEW`, compare o `in_flight_index` com o prefixo
  `confirmed_count` e consulte a base pelo identificador exato
  `update_id:índice`. Preserve a intenção se houver zero resultados ou
  duplicatas por resolver. Após confirmar uma única página correta, use
  uma atualização condicional no DynamoDB exigindo `NEEDS_REVIEW`, o mesmo
  `updated_at` e o mesmo índice. Avance `confirmed_count`, limpe
  `in_flight_index` com valor nulo e marque `FAILED` para retomar somente
  os itens restantes. Uma base de destino alterada exige reconciliação
  com a base original antes de liberar a retomada.
- Se o estado estiver `COMPLETED`, `REJECTED` ou for um registro legado
  já processado, trate a entrega na DLQ como encerrada. Para falhas
  definitivas ou casos sem notificação automática, confirme o resultado
  no Notion e avise o usuário pelo canal de suporte, usando a contagem já
  confirmada. Reserve o redrive para mensagens triadas individualmente.

Para voltar ao fluxo síncrono, pause o receptor, drene a fila com o
Worker ativo e resolva as pendências da DLQ antes de desativar o consumo.
Aplique `worker_enabled=false` para restaurar a política de deduplicação
do receptor e publique o ZIP síncrono anterior. Restaure a concorrência
somente depois de confirmar o handler e as permissões. Se houver
pendências que impeçam drenar, mantenha o fluxo assíncrono e corrija o
Worker preservando a fila e os checkpoints.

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
