variable "project_id" {
  description = "The Google Cloud project to use. It must have billing turned on."
  type        = string
}

variable "region" {
  type    = string
  default = "us-central1"
}

variable "github_repository_id" {
  description = "Numeric ID of your copy of this repo (not its name: an ID can't be taken over by someone else). Find it with: gh api repos/YOU/winnowbox --jq .id"
  type        = string

  validation {
    condition     = can(regex("^[0-9]+$", var.github_repository_id))
    error_message = "github_repository_id must be the repo's numeric ID."
  }
}

variable "create_deployer" {
  description = <<-EOT
    true: create the deploy accounts and the GitHub trust (a new project with nothing set up).
    false: the project already deploys from GitHub without keys. Terraform then touches none of those
    shared resources: it only adds a new trust entry for this repo (see deployer.tf) and lets the
    existing deploy account use the new runtime account. There is no default on purpose: choose.
  EOT
  type        = bool
}

variable "provider_id" {
  description = "Name of the GitHub trust entry (workload identity provider) this repo adds. It admits only this repo's main branch."
  type        = string
  default     = "winnowbox-github"
}

variable "workload_identity_pool_id" {
  description = "The existing pool's short name (not the full path). Only needed when create_deployer is false."
  type        = string
  default     = ""

  validation {
    condition     = var.create_deployer || length(var.workload_identity_pool_id) > 0
    error_message = "Set workload_identity_pool_id when create_deployer is false."
  }
}

variable "deployer_service_account" {
  description = "Email of the existing deploy account. Only needed when create_deployer is false."
  type        = string
  default     = ""

  validation {
    condition     = var.create_deployer || length(var.deployer_service_account) > 0
    error_message = "Set deployer_service_account when create_deployer is false."
  }
}

variable "builder_service_account" {
  description = "Email of the existing build account. Only needed when create_deployer is false."
  type        = string
  default     = ""

  validation {
    condition     = var.create_deployer || length(var.builder_service_account) > 0
    error_message = "Set builder_service_account when create_deployer is false."
  }
}

variable "enable_apis" {
  description = "Turn on the Google services this needs. Harmless if they are already on (and never turned off again). Set false to leave services alone."
  type        = bool
  default     = true
}

variable "alert_email" {
  description = "Where error alerts are emailed. Put it only in your private tfvars (never in the repo). Empty: no alert is created."
  type        = string
  default     = ""
}
