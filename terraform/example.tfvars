# Copy to winnowbox.tfvars (git ignores it) and fill in.
project_id           = "your-project-id"
region               = "us-central1"
github_repository_id = "123456789" # gh api repos/YOU/winnowbox --jq .id

# A new project with nothing set up: true. A project that already deploys from GitHub without keys: false,
# and then fill in the three existing values below (see docs/SETUP.md).
create_deployer = true

# Only when create_deployer = false:
# workload_identity_pool_id = "existing-pool-name"
# deployer_service_account  = "existing-deployer@your-project-id.iam.gserviceaccount.com"
# builder_service_account   = "existing-builder@your-project-id.iam.gserviceaccount.com"
