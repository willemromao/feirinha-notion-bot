terraform {
  required_version = ">= 1.10, < 2.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
  backend "s3" {
    key                  = "prod/terraform.tfstate"
    workspace_key_prefix = "prod/workspaces"
    use_lockfile         = true
    encrypt              = true
  }
}

variable "region" {
  type = string
}

variable "account_id" {
  type = string
}

variable "log_level" {
  type    = string
  default = "INFO"
}

variable "artifact" {
  type    = string
  default = "../../build/lambda.zip"
}

provider "aws" {
  region              = var.region
  allowed_account_ids = [var.account_id]
}

module "bot" {
  source                      = "../modules/bot"
  name                        = "feirinha-notion-bot-prod"
  artifact                    = var.artifact
  environment                 = "prod"
  log_level                   = var.log_level
  live_versions               = var.live_versions
  use_live_aliases            = var.use_live_aliases
  worker_enabled              = var.worker_enabled
  worker_reserved_concurrency = var.worker_reserved_concurrency
  existing                    = var.existing
}

variable "existing" {
  type = object({
    function_name       = string
    table_name          = string
    role_name           = string
    policy_name         = string
    policy_json         = string
    managed_policy_arn  = string
    api_name            = string
    integration_uri     = string
    permission_id       = string
    permission_source   = string
    log_retention_days  = number
    integration_timeout = optional(number, 30000)
    api_version         = optional(string)
    api_description     = optional(string)
    api_tags            = optional(map(string), {})
    stage_tags          = optional(map(string), {})
    role_tags           = optional(map(string), {})
    function_tags       = optional(map(string), {})
    table_tags          = optional(map(string), {})
    log_tags            = optional(map(string), {})
  })
  nullable = false
}

variable "worker_enabled" {
  type    = bool
  default = false
}

variable "worker_reserved_concurrency" {
  type    = number
  default = -1
  validation {
    condition     = var.worker_reserved_concurrency == -1 || (var.worker_reserved_concurrency >= 2 && floor(var.worker_reserved_concurrency) == var.worker_reserved_concurrency)
    error_message = "The worker must be unreserved (-1) or reserve at least two concurrent executions."
  }
}

variable "live_versions" {
  type = object({
    webhook = string
    worker  = string
  })
  default = null
}

variable "use_live_aliases" {
  type    = bool
  default = false
}
