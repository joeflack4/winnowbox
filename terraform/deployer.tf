# Keyless deploys from GitHub Actions.
#
# create_deployer = true  : a fresh project. Creates the deploy and build accounts, the pool, and the trust.
# create_deployer = false : the project already has them (for example from another app). Nothing about them is
#   managed or changed. Only these are added: a new trust entry (provider) in the existing pool, and a grant that
#   lets that entry's identities act as the existing deploy account.
#
# Why a new entry and not a change to the old one: an existing entry admits one named repo, and its condition is
# part of that other app. A pool's entries are independent, so this one admits only this repo's main branch.
# The pool is only read (data source) and the existing entry is never touched.

resource "google_service_account" "deployer" {
  count        = var.create_deployer ? 1 : 0
  account_id   = "winnowbox-deployer"
  display_name = "Winnowbox deploys from GitHub"
  depends_on   = [google_project_service.api]
}

resource "google_service_account" "builder" {
  count        = var.create_deployer ? 1 : 0
  account_id   = "winnowbox-builder"
  display_name = "Winnowbox container builds"
  depends_on   = [google_project_service.api]
}

resource "google_project_iam_member" "deployer" {
  for_each = var.create_deployer ? toset(["roles/run.admin", "roles/run.sourceDeveloper", "roles/serviceusage.serviceUsageConsumer"]) : toset([])
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.deployer[0].email}"
}

resource "google_project_iam_member" "builder" {
  count   = var.create_deployer ? 1 : 0
  project = var.project_id
  role    = "roles/run.builder"
  member  = "serviceAccount:${google_service_account.builder[0].email}"
}

resource "google_service_account_iam_member" "deployer_uses_builder" {
  count              = var.create_deployer ? 1 : 0
  service_account_id = google_service_account.builder[0].name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.deployer[0].email}"
}

resource "google_iam_workload_identity_pool" "github" {
  count                     = var.create_deployer ? 1 : 0
  workload_identity_pool_id = "winnowbox-github"
  display_name              = "Winnowbox GitHub Actions"
  depends_on                = [google_project_service.api]
}

# Read only: the existing pool, when there is one.
data "google_iam_workload_identity_pool" "existing" {
  count                     = var.create_deployer ? 0 : 1
  workload_identity_pool_id = var.workload_identity_pool_id
}

locals {
  pool_id   = var.create_deployer ? google_iam_workload_identity_pool.github[0].workload_identity_pool_id : data.google_iam_workload_identity_pool.existing[0].workload_identity_pool_id
  pool_name = var.create_deployer ? google_iam_workload_identity_pool.github[0].name : data.google_iam_workload_identity_pool.existing[0].name
}

# Trusts one repository's main branch, by its numeric ID. Pull requests, other branches and tags are refused, so a
# change that has not been merged can never reach the deploy account.
resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = local.pool_id
  workload_identity_pool_provider_id = var.provider_id
  display_name                       = "Winnowbox main branch"
  attribute_mapping = {
    "google.subject"          = "assertion.sub"
    "attribute.repository_id" = "assertion.repository_id"
  }
  attribute_condition = "assertion.repository_id == '${var.github_repository_id}' && assertion.ref == 'refs/heads/main' && assertion.event_name in ['push', 'workflow_dispatch']"
  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

# Additive: the deploy account's other grants (for another repo) are left as they are.
resource "google_service_account_iam_member" "github_uses_deployer" {
  service_account_id = "projects/${var.project_id}/serviceAccounts/${local.deployer}"
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${local.pool_name}/attribute.repository_id/${var.github_repository_id}"
  depends_on         = [google_service_account.deployer]
}
