resource "aws_cloudwatch_log_group" "build" {
  for_each          = local.projects
  name              = "/aws/codebuild/${local.name}-${each.key}"
  retention_in_days = 30
}

resource "aws_codebuild_project" "stage" {
  for_each       = local.projects
  name           = "${local.name}-${each.key}"
  service_role   = aws_iam_role.build[each.key].arn
  build_timeout  = 15
  queued_timeout = 15

  artifacts {
    type = "CODEPIPELINE"
  }

  environment {
    compute_type                = "BUILD_GENERAL1_SMALL"
    image                       = "aws/codebuild/standard:7.0"
    type                        = "LINUX_CONTAINER"
    image_pull_credentials_type = "CODEBUILD"
    privileged_mode             = false

    dynamic "environment_variable" {
      for_each = merge(
        { RELEASE_BUCKET = aws_s3_bucket.artifacts.id },
        each.key == "build" ? { RELEASE_READY = tostring(var.release_ready) } : lookup(local.deploy_env, each.key, {})
      )
      content {
        name  = environment_variable.key
        value = environment_variable.value
      }
    }
  }

  logs_config {
    cloudwatch_logs {
      group_name = aws_cloudwatch_log_group.build[each.key].name
    }
  }

  source {
    type = "CODEPIPELINE"
    buildspec = each.key == "build" ? file("${path.module}/buildspec.yml") : templatefile("${path.module}/deployspec.yml.tftpl", {
      deploy_script = filebase64("${path.module}/../../scripts/ci/deploy_release.py")
    })
  }

  depends_on = [aws_iam_role_policy.build_base, aws_iam_role_policy.deploy]
}

locals {
  action_env = [
    { name = "EXECUTION_ID", value = "#{codepipeline.PipelineExecutionId}", type = "PLAINTEXT" },
    { name = "SOURCE_COMMIT", value = "#{SourceVariables.CommitId}", type = "PLAINTEXT" }
  ]
  deploy_env = {
    for env, target in var.targets : env => {
      DEPLOY_ENV           = env
      PIPELINE_NAME        = local.name
      API_ID               = target.api_id
      API_INTEGRATION_ID   = target.api_integration_id
      QUEUE_MAPPING_ID     = target.queue_mapping_id
      WORKER_FUNCTION      = target.worker_function
      WEBHOOK_FUNCTION     = target.webhook_function
      DEV_WORKER_FUNCTION  = var.targets.dev.worker_function
      DEV_WEBHOOK_FUNCTION = var.targets.dev.webhook_function
    }
  }
}

resource "aws_codepipeline" "app" {
  count          = var.pipeline_enabled ? 1 : 0
  name           = local.name
  role_arn       = aws_iam_role.pipeline.arn
  pipeline_type  = "V2"
  execution_mode = "QUEUED"

  artifact_store {
    location = aws_s3_bucket.artifacts.id
    type     = "S3"
    encryption_key {
      id   = data.aws_kms_alias.s3.target_key_arn
      type = "KMS"
    }
  }

  stage {
    name = "Source"
    action {
      name             = "GitHub"
      category         = "Source"
      owner            = "AWS"
      provider         = "CodeStarSourceConnection"
      version          = "1"
      namespace        = "SourceVariables"
      output_artifacts = ["SourceOutput"]
      configuration = {
        ConnectionArn        = aws_codeconnections_connection.github.arn
        FullRepositoryId     = "willemromao/feirinha-notion-bot"
        BranchName           = "main"
        DetectChanges        = tostring(var.release_ready)
        OutputArtifactFormat = "CODE_ZIP"
      }
    }
  }

  stage {
    name = "BuildTest"
    action {
      name             = "BuildAndTest"
      category         = "Build"
      owner            = "AWS"
      provider         = "CodeBuild"
      version          = "1"
      input_artifacts  = ["SourceOutput"]
      output_artifacts = ["ReleaseManifest"]
      configuration = {
        ProjectName          = aws_codebuild_project.stage["build"].name
        EnvironmentVariables = jsonencode(local.action_env)
      }
    }
  }

  stage {
    name = "DeployDEV"
    action {
      name            = "DeployDEV"
      category        = "Build"
      owner           = "AWS"
      provider        = "CodeBuild"
      version         = "1"
      namespace       = "DevResult"
      input_artifacts = ["ReleaseManifest"]
      configuration = {
        ProjectName          = aws_codebuild_project.stage["dev"].name
        EnvironmentVariables = jsonencode(local.action_env)
      }
    }
  }

  stage {
    name = "Approval"
    action {
      name     = "ApprovePROD"
      category = "Approval"
      owner    = "AWS"
      provider = "Manual"
      version  = "1"
      configuration = {
        CustomData = "Execução #{codepipeline.PipelineExecutionId}, commit #{SourceVariables.CommitId}, checksum #{DevResult.RELEASE_SHA256}. DEV saudável: Worker #{DevResult.WORKER_VERSION}, Webhook #{DevResult.WEBHOOK_VERSION}. Pause a entrada em DeployDEV, aguarde deploys em andamento, confira os dois aliases e teste o bot e o Notion de DEV. Rejeite uma execução obsoleta. Reabra DeployDEV após finalizar."
      }
    }
  }

  stage {
    name = "DeployPROD"
    action {
      name            = "DeployPROD"
      category        = "Build"
      owner           = "AWS"
      provider        = "CodeBuild"
      version         = "1"
      input_artifacts = ["ReleaseManifest"]
      configuration = {
        ProjectName          = aws_codebuild_project.stage["prod"].name
        EnvironmentVariables = jsonencode(local.action_env)
      }
    }
  }

  lifecycle {
    prevent_destroy = true
    precondition {
      condition     = aws_codeconnections_connection.github.connection_status == "AVAILABLE"
      error_message = "Authorize CodeConnections in the AWS console before enabling the pipeline."
    }
  }
  depends_on = [aws_iam_role_policy.pipeline, aws_s3_bucket_versioning.artifacts, aws_s3_bucket_server_side_encryption_configuration.artifacts]
}

output "connection_arn" {
  value = aws_codeconnections_connection.github.arn
}
output "approver_policy_arn" {
  value = aws_iam_policy.approval.arn
}
output "pipeline_name" {
  value = local.name
}
output "artifact_bucket" {
  value = aws_s3_bucket.artifacts.bucket
}
