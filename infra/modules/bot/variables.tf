variable "name" {
  type = string
}

variable "artifact" {
  type = string
}

variable "settings" {
  type      = map(string)
  sensitive = true
  validation {
    condition = (
      (
        toset(keys(var.settings)) == toset([
          "TELEGRAM_BOT_TOKEN", "TELEGRAM_SECRET_TOKEN", "OPENAI_API_KEY",
          "AUTHORIZED_USER_IDS", "NOTION_CONFIG_BY_USER"
        ]) ||
        (
          toset(keys(var.settings)) == toset([
            "TELEGRAM_BOT_TOKEN", "TELEGRAM_SECRET_TOKEN", "OPENAI_API_KEY",
            "AUTHORIZED_USER_ID", "NOTION_DATABASE_ID", "NOTION_TOKEN"
          ]) &&
          can(regex("^[0-9]+$", var.settings["AUTHORIZED_USER_ID"]))
        )
      ) &&
      alltrue([for value in values(var.settings) : trimspace(value) != ""]) &&
      can(regex("^[A-Za-z0-9_-]{1,256}$", var.settings["TELEGRAM_SECRET_TOKEN"]))
    )
    error_message = "Provide a complete single-user or legacy configuration and a valid Telegram webhook secret."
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
