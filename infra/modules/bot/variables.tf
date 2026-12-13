variable "name" {
  type = string
}

variable "artifact" {
  type = string
}

variable "environment" {
  type = string
  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "Environment must be dev or prod."
  }
}

variable "log_level" {
  type    = string
  default = "INFO"
  validation {
    condition     = contains(["INFO", "WARNING", "ERROR", "CRITICAL"], var.log_level)
    error_message = "Use INFO, WARNING, ERROR or CRITICAL."
  }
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
  default = null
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
  validation {
    condition = var.live_versions == null ? true : alltrue([
      for version in [var.live_versions.webhook, var.live_versions.worker] : can(regex("^[1-9][0-9]*$", version))
    ])
    error_message = "Both aliases require published numeric Lambda versions."
  }
}

variable "use_live_aliases" {
  type    = bool
  default = false
  validation {
    condition     = !var.use_live_aliases || var.live_versions != null
    error_message = "Create the live aliases before routing traffic to them."
  }
}
