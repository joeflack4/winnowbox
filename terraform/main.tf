# The Google Cloud side of Winnowbox. It never holds a secret's value: scripts/set_secrets.py adds those afterwards,
# so no password, token or key is ever in Terraform state.
#
# What this adds (and nothing else), when create_deployer = false:
#   google_service_account.runtime                       the account the app runs as
#   google_secret_manager_secret.app[3]                  winnowbox-core, winnowbox-gmail, winnowbox-claude (empty)
#   google_secret_manager_secret_iam_member.runtime[3]   that account may read those three secrets only
#   google_service_account_iam_member.deployer_uses_runtime   the existing deploy account may deploy as that account
#   google_iam_workload_identity_pool_provider.github    a new trust entry for this repo (deployer.tf)
#   google_service_account_iam_member.github_uses_deployer    lets that entry's identities act as the deploy account
#   google_project_service.api[1]                        secretmanager (already on is fine; never turned off)
terraform {
  required_version = ">= 1.9"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 7.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

locals {
  secrets = toset(["winnowbox-core", "winnowbox-gmail", "winnowbox-claude"])
  apis = var.enable_apis ? toset(concat(["secretmanager.googleapis.com"], var.create_deployer ? [
    "run.googleapis.com", "cloudbuild.googleapis.com", "artifactregistry.googleapis.com",
    "iam.googleapis.com", "iamcredentials.googleapis.com", "sts.googleapis.com",
  ] : [])) : toset([])
  deployer = var.create_deployer ? google_service_account.deployer[0].email : var.deployer_service_account
  builder  = var.create_deployer ? google_service_account.builder[0].email : var.builder_service_account
}

resource "google_project_service" "api" {
  for_each           = local.apis
  service            = each.value
  disable_on_destroy = false
}

# The app's own account. It can read these three secrets and nothing else.
resource "google_service_account" "runtime" {
  account_id   = "winnowbox-runtime"
  display_name = "Winnowbox app"
  depends_on   = [google_project_service.api]
}

resource "google_secret_manager_secret" "app" {
  for_each  = local.secrets
  secret_id = each.value
  replication {
    auto {}
  }
  depends_on = [google_project_service.api]
}

# One grant per secret, never project-wide. "member" grants are additive: they leave other grants alone.
resource "google_secret_manager_secret_iam_member" "runtime" {
  for_each  = google_secret_manager_secret.app
  secret_id = each.value.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.runtime.email}"
}

# Deploying a service that runs as an account needs the right to act as that account. Only this one.
resource "google_service_account_iam_member" "deployer_uses_runtime" {
  service_account_id = google_service_account.runtime.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${local.deployer}"
}
