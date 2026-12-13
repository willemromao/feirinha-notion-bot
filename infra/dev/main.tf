terraform {
  required_version = ">= 1.10, < 2.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
  backend "s3" {
    key                  = "dev/terraform.tfstate"
    workspace_key_prefix = "dev/workspaces"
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

variable "settings" {
  type      = map(string)
  sensitive = true
  validation {
    condition     = contains(keys(var.settings), "AUTHORIZED_USER_ID")
    error_message = "DEV requires AUTHORIZED_USER_ID, NOTION_DATABASE_ID and NOTION_TOKEN."
  }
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
  source   = "../modules/bot"
  name     = "feirinha-notion-bot-dev"
  artifact = var.artifact
  settings = var.settings
}
