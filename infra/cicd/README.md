# Entrega contínua

O GitHub Actions verifica PRs para `main`. O CodePipeline `feirinha-cd`
verifica o commit integrado, gera um ZIP, implanta em DEV e aguarda a
aprovação nativa de PROD. As quatro versões de uma release devem ter o
mesmo SHA-256.

## Preparação

1. Use credenciais temporárias da identidade IAM existente, por exemplo
   renovadas com `aws login --profile feirinha`. Configure `AWS_PROFILE`
   e `AWS_REGION` conforme o [guia de infraestrutura](../README.md).
2. Use `inputs.tfvars.example` como modelo. Obtenha os nomes das funções
   pelos outputs `function_name` e `worker_function_name` de cada raiz da
   aplicação. O ID HTTP API vem do host de `webhook_url`; obtenha a integração
   pelo destino da rota `POST /webhook`, e o UUID do mapeamento SQS por
   `aws lambda list-event-source-mappings --function-name NOME_DO_WORKER`.
   Mantenha os inputs versionados em `cicd/inputs.tfvars` no bucket de estado.
3. Gere e revise o plano de `scripts/terraform-env.sh cicd plan` com
   `pipeline_enabled=false`, depois aplique o plano salvo. No console
   **Developer Tools → Connections**, selecione a conexão `feirinha-cd`
   e conclua a autorização da GitHub App apenas para
   `willemromao/feirinha-notion-bot`.
4. A política `feirinha-cd-approve-prod` concede aprovação nativa da ação
   `Approval/ApprovePROD`, consulta ao pipeline e leitura das funções DEV.
   Defina `approver_user_name` para associá-la a um usuário IAM existente,
   ou associe a política à role IAM existente usada pelo aprovador.
   A role CodeBuild PROD pausa e reabre automaticamente apenas a transição
   de entrada de `DeployDEV` durante a publicação. Mantenha a role de
   recuperação manual com permissões separadas da política de aprovação;
   ela precisa de `EnableStageTransition` e `DisableStageTransition` nos
   estágios que administra.

As roles comuns ficam sem `codebuild:StartBuild` no projeto PROD,
`codepipeline:UpdatePipeline`, alteração das roles de deploy e
`iam:PassRole` para CodeBuild. Trate acesso administrativo como recuperação
auditada. O projeto PROD verifica o iniciador, a aprovação da execução
exata e a evidência de DEV antes de publicar.

## Primeira ativação dos aliases

Faça primeiro em DEV e depois em PROD após verificar a rota e o consumo em
DEV. Antes do primeiro pipeline, publique uma versão do código já em
execução para cada função. Confirme os hashes do Webhook e do Worker e
registre os números em `live_versions` nos inputs do ambiente.

```hcl
live_versions = {
  webhook = "1"
  worker  = "1"
}
use_live_aliases = false
```

Aplique um plano que só cria os aliases e a permissão qualificada do
API Gateway. Em seguida, altere `use_live_aliases` para `true`.
Revise que o plano mantém o endpoint, as filas e a tabela, altera a integração
existente e move o mapeamento SQS para o alias. Se o plano indicar substituição
do mapeamento, desative o consumidor antigo, aguarde as invocações em trânsito
e aplique com apenas um consumidor ativo. Mantenha `worker_enabled=true`
nos inputs finais do ambiente.

Valide a rota com um evento vazio e um header inválido. Valide consumo
SQS com uma mensagem sintética inválida, que deve ser reconhecida sem
gravação no Notion. Publique as versões de referência das duas funções antes
de ativar o CodePipeline. Terraform mantém a existência dos aliases e seus
vínculos. Alterações de configuração Lambda em Terraform afetam a próxima
versão publicada. Coordene a publicação das duas funções para levar essa
configuração a `live`.

Na primeira PR, deixe o workflow produzir **Lint and tests** antes de ativar
a proteção. Nas configurações do GitHub, permita somente squash merge,
delete branches temporárias após merge e proteja `main` com PR obrigatório,
check `Lint and tests`, branch atualizada e proteção aplicada também aos
administradores. Bloqueie force push e exclusão da `main`.

Com a conexão disponível, configure `pipeline_enabled=true` e mantenha
`release_ready=false`. Revise e aplique o plano de CI/CD. Essa preparação
mantém o trigger desativado e impede que um build inicial produza artefatos
antes da integração do CI. Pause a transição de entrada em `BuildTest`
até que o PR de CI/CD esteja na `main`.

Com a `main` protegida e os dois ambientes apontando para `live`,
configure `release_ready=true`, aplique o plano e reabra a transição
de `BuildTest`. Inicie uma execução da revisão atual da `main` para
validar tudo. Confirme também que o próximo squash merge dispara uma
execução automaticamente, atualiza DEV e para em `Approval`.

## Aprovação e diagnóstico

1. Na página da execução, anote o SHA do commit, ID da execução, checksum e
   as versões DEV. Confira os aliases `live` e rejeite se qualquer versão
   divergir. A promoção PROD pausa automaticamente a entrada em `DeployDEV`;
   se uma ação DEV já estiver em andamento, PROD falha com segurança e a
   transição é reaberta para permitir uma nova tentativa após o fim da ação.
2. Envie um recibo de teste no Telegram DEV e confira a resposta e a
   base Notion DEV. Use **Review** na ação `ApprovePROD` para aprovar ou
   rejeitar a execução exata, registrando o resultado no comentário. Uma
   aprovação sem resposta por sete dias expira.
3. Para promover, o projeto PROD pausa a transição de entrada em `DeployDEV`,
   revalida aprovação, versões e checksum, publica e sonda as duas funções,
   e reabre a transição se ela estava habilitada antes. Se a execução do
   CodeBuild for interrompida abruptamente ou não conseguir reabrir a
   transição, reabilite-a manualmente após confirmar que PROD terminou.

Em falhas do build, veja o log do projeto de build e corrija em um PR.
Em falha parcial de deploy, mantenha bloqueada a entrada do estágio
afetado. Consulte os logs e os registros `intent`, `failed` e `healthy`
em `releases/<execução>/<commit>/<ambiente>/`. Compare esses registros
com os dois aliases antes de retomar. Se a versão for incompatível com
mensagens ou checkpoints pendentes, planeje a drenagem e a migração
manualmente. Para restaurar um par anterior, siga a issue #9. Não exclua
mensagens ou checkpoints para recuperar uma release.

O bucket retém artefatos e evidências por pelo menos 90 dias, incluindo
versões anteriores do S3. Os logs CodeBuild duram 30 dias. Preserve as
versões Lambda apontadas por aliases ou necessárias à janela de
recuperação. CodeBuild usa capacidade sob demanda com timeout de 15 minutos.
Acompanhe o uso do CodePipeline V2, CodeBuild e S3; o pipeline não usa
capacidade de build reservada nem serviços extras para aprovação.
