"""scripts/deploy.sh (with a fake gcloud and curl), plus checks on terraform/*.tf, the Dockerfile and the deploy job."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from tests.scripts.conftest import ROOT
from tests.scripts.fakes import Fakes

NUMBER = "7654321"
BASE = {
    "PROJECT_ID": "test-project",
    "REGION": "test-region1",
    "RUNTIME_SA": "runtime@test-project.iam.gserviceaccount.com",
    "BUILDER_SA": "builder@test-project.iam.gserviceaccount.com",
    "WIF_PROVIDER": f"projects/{NUMBER}/locations/global/workloadIdentityPools/pool/providers/prov",
    "CHECK_DELAY": "0",
}
URL = f"https://winnowbox-{NUMBER}.test-region1.run.app"


def deploy(fakes: Fakes, **extra: str) -> subprocess.CompletedProcess[str]:
    fakes.set_service_url(URL)
    env = {**fakes.env, **BASE, **extra}
    return subprocess.run(
        ["bash", str(ROOT / "scripts" / "deploy.sh")], env=env, capture_output=True, text=True, timeout=60
    )


def deploy_args(fakes: Fakes) -> list[str]:
    (args,) = [a for a in fakes.calls("gcloud") if a[:2] == ["run", "deploy"]]
    return args


def value_of(args: list[str], flag: str) -> str:
    return args[args.index(flag) + 1]


def test_deploy_flags(fakes: Fakes) -> None:
    done = deploy(fakes, GMAIL_MODE="real", RUNNER_MODE="disabled")
    assert done.returncode == 0, done.stderr
    args = deploy_args(fakes)
    assert args[2] == "winnowbox"
    assert value_of(args, "--max-instances") == "1"
    assert value_of(args, "--min-instances") == "0"
    assert value_of(args, "--memory") == "512Mi"
    assert value_of(args, "--cpu") == "1"
    assert value_of(args, "--service-account") == BASE["RUNTIME_SA"]
    assert value_of(args, "--build-service-account") == f"projects/test-project/serviceAccounts/{BASE['BUILDER_SA']}"
    assert "--no-invoker-iam-check" in args


def test_secrets_are_references_and_modes_are_plain_settings(fakes: Fakes) -> None:
    assert deploy(fakes, GMAIL_MODE="real", RUNNER_MODE="routine", RUNNER_DELIVERY="connector").returncode == 0
    args = deploy_args(fakes)
    refs = dict(item.split("=", 1) for item in value_of(args, "--set-secrets").split(","))
    assert refs == {
        "WINNOWBOX_CORE": "winnowbox-core:latest",
        "WINNOWBOX_GMAIL": "winnowbox-gmail:latest",
        "WINNOWBOX_CLAUDE": "winnowbox-claude:latest",
    }
    env = dict(item.split("=", 1) for item in value_of(args, "--set-env-vars").split(","))
    assert env == {
        "GMAIL_MODE": "real",
        "RUNNER_MODE": "routine",
        "RUNNER_DELIVERY": "connector",
        "PUBLIC_BASE_URL": URL,
        "SIGNUPS_OPEN": "0",
        "LLM_MODE": "off",
    }
    assert "TEST_HOOKS" not in " ".join(args)


def test_the_hugging_face_secret_is_named_only_when_it_is_used(fakes: Fakes) -> None:
    assert deploy(fakes, SIGNUPS_OPEN="1", LLM_MODE="huggingface", LLM_MODEL="org/model:provider").returncode == 0
    args = deploy_args(fakes)
    assert "WINNOWBOX_HF=winnowbox-hf:latest" in value_of(args, "--set-secrets")
    env = value_of(args, "--set-env-vars").split(",")
    assert {"SIGNUPS_OPEN=1", "LLM_MODE=huggingface", "LLM_MODEL=org/model:provider"} <= set(env)
    for bad in ({"SIGNUPS_OPEN": "yes"}, {"LLM_MODE": "fake"}, {"LLM_MODEL": "a,TEST_HOOKS=1"}):
        assert deploy(fakes, **bad).returncode == 2


def test_the_google_sign_in_secret_is_named_only_when_it_is_used(fakes: Fakes) -> None:
    assert deploy(fakes, GOOGLE_SIGN_IN="1").returncode == 0  # without it: the three only, checked above
    args = deploy_args(fakes)
    assert "WINNOWBOX_GOOGLE=winnowbox-google:latest" in value_of(args, "--set-secrets").split(",")
    assert "GOOGLE_SIGN_IN" not in value_of(args, "--set-env-vars")  # the app reads the secret, not a switch
    assert deploy(fakes, GOOGLE_SIGN_IN="yes").returncode == 2


@pytest.mark.parametrize(("value", "secret", "on"), [("0", False, False), ("paused", True, False), ("1", True, True)])
def test_connecting_gmail_has_a_switch_that_keeps_the_key(fakes: Fakes, value: str, secret: bool, on: bool) -> None:
    assert deploy(fakes, GMAIL_CONNECT=value).returncode == 0
    args = deploy_args(fakes)
    assert ("winnowbox-gmail-connect" in value_of(args, "--set-secrets")) is secret
    assert ("GMAIL_CONNECT=1" in value_of(args, "--set-env-vars")) is on


@pytest.mark.parametrize("value", ["", "off", "clicks", "all"])
def test_ai_on_connected_mail_is_off_unless_said(fakes: Fakes, value: str) -> None:
    assert deploy(fakes, CONNECTED_GMAIL_AI=value).returncode == 0
    env = value_of(deploy_args(fakes), "--set-env-vars").split(",")
    assert [v for v in env if v.startswith("CONNECTED_GMAIL_AI=")] == (
        [f"CONNECTED_GMAIL_AI={value}"] if value in ("clicks", "all") else []
    )
    assert deploy(fakes, CONNECTED_GMAIL_AI="yes,TEST_HOOKS=1").returncode == 2


def test_the_turnstile_secret_is_named_only_when_it_is_used(fakes: Fakes) -> None:
    assert deploy(fakes, TURNSTILE="1", SIGNUP_ALERT_PER_HOUR="25").returncode == 0
    args = deploy_args(fakes)
    assert "WINNOWBOX_TURNSTILE=winnowbox-turnstile:latest" in value_of(args, "--set-secrets").split(",")
    assert "SIGNUP_ALERT_PER_HOUR=25" in value_of(args, "--set-env-vars").split(",")
    for bad in ({"TURNSTILE": "yes"}, {"SIGNUP_ALERT_PER_HOUR": "1,TEST_HOOKS=1"}):
        assert deploy(fakes, **bad).returncode == 2


def test_the_help_assistant_is_named_only_with_its_address(fakes: Fakes) -> None:
    assert deploy(fakes, HELP_URL="https://help.example.com").returncode == 0
    args = deploy_args(fakes)
    assert "HELP_APP_KEY=winnowbox-agents-app-key:latest" in value_of(args, "--set-secrets").split(",")
    assert "HELP_URL=https://help.example.com" in value_of(args, "--set-env-vars").split(",")
    for bad in ("http://help.example.com", "https://a.example.com,TEST_HOOKS=1"):
        assert deploy(fakes, HELP_URL=bad).returncode == 2


def test_defaults_are_demo_and_blank_variables_count_as_unset(fakes: Fakes) -> None:
    assert deploy(fakes, GMAIL_MODE="", RUNNER_MODE="", RUNNER_DELIVERY="").returncode == 0
    env = dict(item.split("=", 1) for item in value_of(deploy_args(fakes), "--set-env-vars").split(","))
    assert (env["GMAIL_MODE"], env["RUNNER_MODE"], env["RUNNER_DELIVERY"]) == ("demo", "demo", "callback")


@pytest.mark.parametrize(
    "extra",
    [
        {"GMAIL_MODE": "real", "RUNNER_MODE": "demo"},
        {"GMAIL_MODE": "maybe"},
        {"RUNNER_MODE": "everything"},
        {"RUNNER_DELIVERY": "carrier-pigeon"},
        {"WIF_PROVIDER": "not-a-provider-path"},
    ],
)
def test_bad_settings_stop_before_gcloud(fakes: Fakes, extra: dict[str, str]) -> None:
    done = deploy(fakes, **extra)
    assert done.returncode == 2
    assert fakes.calls("gcloud") == []


def test_the_log_never_shows_the_address_or_project_number(fakes: Fakes) -> None:
    done = deploy(fakes)
    assert done.returncode == 0, done.stderr
    shown = (done.stdout + done.stderr).splitlines()
    mask_lines = [line for line in shown if line.startswith("::add-mask::")]
    assert mask_lines == [f"::add-mask::{NUMBER}"]
    rest = "\n".join(line for line in shown if not line.startswith("::add-mask::"))
    assert NUMBER not in rest
    assert "run.app" not in rest


def test_the_check_requests_only_three_paths_and_never_signs_in(fakes: Fakes) -> None:
    assert deploy(fakes).returncode == 0
    paths = {a[-1].removeprefix(URL) for a in fakes.calls("curl")}
    assert paths == {"/api/health", "/", "/api/inbox"}
    for args in fakes.calls("curl"):
        assert "-X" not in args
        assert "--data" not in args
        assert "--header" not in args
        assert "-H" not in args


def test_inbox_must_answer_401(fakes: Fakes) -> None:
    fakes.set_curl_codes({"/api/inbox": 200})
    done = deploy(fakes)
    assert done.returncode == 1
    assert "/api/inbox" in done.stderr
    fakes.set_curl_codes({"/api/health": 503})
    assert deploy(fakes).returncode == 1


def test_a_page_that_is_not_the_app_fails_the_check(fakes: Fakes) -> None:
    fakes.set_curl_codes({"/api/inbox": 401, "body": "<html>something else</html>"})
    assert deploy(fakes).returncode == 1


def test_inbox_401_passes(fakes: Fakes) -> None:
    fakes.set_curl_codes({"/api/inbox": 401})
    assert deploy(fakes).returncode == 0


def test_the_address_stays_fixed_when_cloud_run_reports_its_other_one(fakes: Fakes) -> None:
    fakes.set_curl_codes({"/api/inbox": 401})
    fakes.set_service_url("https://elsewhere.example.com")
    env = {**fakes.env, **BASE}
    done = subprocess.run(
        ["bash", str(ROOT / "scripts" / "deploy.sh")], env=env, capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    assert not [a for a in fakes.calls("gcloud") if a[:3] == ["run", "services", "update"]]
    (deploy,) = [a for a in fakes.calls("gcloud") if a[:2] == ["run", "deploy"]]
    assert "elsewhere.example.com" not in " ".join(deploy)
    assert "PUBLIC_BASE_URL=https://winnowbox-" in value_of(deploy, "--set-env-vars")


@pytest.mark.parametrize("migrates", [True, False])
def test_separate_logins_migrate_as_the_owner_before_deploying(fakes: Fakes, tmp_path: Path, migrates: bool) -> None:
    owner = "postgresql://owner:pw@db.example.com/winnowbox"
    assert deploy(fakes, DB_LOGINS="split").returncode != 0  # no owner address: stop before anything
    log = tmp_path / "python.log"
    fake = tmp_path / "bin" / "python3"  # stands in for making the venv that the migrations run in
    fake.parent.mkdir()
    fake.write_text(
        "#!/bin/sh\n"
        'mkdir -p "$3/bin"\n'
        'printf "#!/bin/sh\\n" > "$3/bin/pip"\n'
        f'printf \'#!/bin/sh\\necho "$*" >> {log}\\nexit {0 if migrates else 1}\\n\' > "$3/bin/python"\n'
        'chmod +x "$3/bin/pip" "$3/bin/python"\n'
    )
    fake.chmod(0o755)
    fakes.set_curl_codes({"/api/inbox": 401})
    path = f"{fake.parent}{os.pathsep}{fakes.env['PATH']}"
    done = deploy(fakes, DB_LOGINS="split", DATABASE_OWNER_URL=owner, PATH=path)
    assert (done.returncode == 0) is migrates, done.stderr
    assert log.read_text().split() == ["-m", "app.core.migrate"]
    deploys = [a for a in fakes.calls("gcloud") if a[:2] == ["run", "deploy"]]
    assert len(deploys) == (1 if migrates else 0)
    assert owner not in str(fakes.calls("gcloud")) + done.stdout + done.stderr


# ---- the terraform files (not applied here)

TF = {path.name: path.read_text() for path in (ROOT / "terraform").glob("*.tf")}
ALL_TF = "\n".join(TF.values())


def test_terraform_never_holds_a_secret_value() -> None:
    assert "google_secret_manager_secret_version" not in ALL_TF
    assert "secret_data" not in ALL_TF
    assert "sensitive" not in ALL_TF  # nothing needs hiding because nothing secret is here


def test_terraform_makes_exactly_the_three_secrets_and_gives_the_runtime_account_only_those() -> None:
    assert re.search(r'toset\(\["winnowbox-core", "winnowbox-gmail", "winnowbox-claude"\]\)', TF["main.tf"])
    assert ALL_TF.count('resource "google_secret_manager_secret"') == 1
    grants = re.findall(r'resource "(google_\w+_iam_\w+)" "(\w+)"', ALL_TF)
    assert ("google_secret_manager_secret_iam_member", "runtime") in grants
    # no project-wide grant to the runtime account, and nothing authoritative that could remove other grants
    assert 'member   = "serviceAccount:${google_service_account.runtime.email}"' not in re.sub(
        r'resource "google_secret_manager_secret_iam_member".*?\n}\n', "", ALL_TF, flags=re.S
    )
    assert not re.search(r'resource "google_\w+_iam_(policy|binding)"', ALL_TF)
    assert "secretAccessor" in TF["main.tf"]
    assert ALL_TF.count("secretAccessor") == 1


def test_terraform_trust_admits_one_repo_id_on_main_pushes_only() -> None:
    condition = re.search(r"attribute_condition = (.*)", TF["deployer.tf"])
    assert condition
    text = condition.group(1)
    assert "assertion.repository_id == '${var.github_repository_id}'" in text
    assert "assertion.ref == 'refs/heads/main'" in text
    assert "'push'" in text
    assert "pull_request" not in text


def test_terraform_changes_nothing_that_exists_when_create_deployer_is_false() -> None:
    # every resource that touches the shared deploy accounts or the pool is gated on create_deployer
    for kind in ("google_service_account", "google_project_iam_member", "google_iam_workload_identity_pool"):
        for match in re.finditer(
            rf'resource "{kind}" "(deployer|builder|github)" \{{(.*?)\n\}}\n', TF["deployer.tf"], re.S
        ):
            assert "var.create_deployer" in match.group(2), match.group(1)
    assert 'data "google_iam_workload_identity_pool" "existing"' in TF["deployer.tf"]
    assert "create_deployer" in TF["variables.tf"]
    block = re.search(r'variable "create_deployer" \{.*?\n\}', TF["variables.tf"], re.S)
    assert block is not None
    assert not re.search(r"^\s*default\s*=", block.group(0), re.M)  # the owner must choose


def test_terraform_outputs_the_six_github_secrets() -> None:
    for name in (
        "GCP_PROJECT_ID",
        "GCP_REGION",
        "GCP_RUNTIME_SA",
        "GCP_BUILDER_SA",
        "GCP_DEPLOYER_SA",
        "GCP_WIF_PROVIDER",
    ):
        assert name in TF["outputs.tf"]


# ---- the deploy job in ci.yml

WORKFLOW = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())
TEST_JOBS = ["lint", "types", "pytest", "web", "e2e", "docker"]


def test_deploy_job_runs_only_on_main_pushes_with_deploy_true_after_the_tests() -> None:
    job = WORKFLOW["jobs"]["deploy"]
    condition = job["if"]
    assert "github.ref == 'refs/heads/main'" in condition
    assert "github.event_name == 'push'" in condition
    assert "vars.DEPLOY == 'true'" in condition
    for name in TEST_JOBS:
        assert name in job["needs"]
    # every other job in the file (the test jobs and the smoke Playwright job) must be a dependency
    others = [name for name in WORKFLOW["jobs"] if name != "deploy"]
    assert sorted(job["needs"]) == sorted(others), "add every test job to the deploy job's needs"


def test_the_quick_test_jobs_run_in_parallel_and_the_smoke_subsets() -> None:
    jobs = WORKFLOW["jobs"]
    for name in TEST_JOBS:
        assert "needs" not in jobs[name], f"{name} should not wait for another job"
    runs = [step.get("run", "") for step in jobs["pytest"]["steps"]]
    assert "pytest --smoke-strict" in runs  # the smoke subset, failing on a stale list
    assert not any("--all" in run for job in jobs.values() for step in job["steps"] for run in [step.get("run", "")])


def test_full_tests_workflow_never_deploys() -> None:
    raw = (ROOT / ".github" / "workflows" / "full-tests.yml").read_text()
    full = yaml.safe_load(raw)
    triggers = full.get("on", full.get(True))
    assert set(triggers) == {"workflow_dispatch", "push"}  # never a pull request
    assert triggers["push"] == {"branches": ["main"]}  # pushes to main only
    assert "deploy" not in full["jobs"]
    assert "secrets." not in raw and "id-token" not in raw
    assert "scripts/deploy.sh" not in raw


def test_deploy_job_has_least_permissions_and_pinned_actions() -> None:
    job = WORKFLOW["jobs"]["deploy"]
    assert job["permissions"] == {"contents": "read", "id-token": "write"}
    assert WORKFLOW["permissions"] == {"contents": "read"}
    for step in job["steps"]:
        if "uses" in step:
            assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", step["uses"]), step["uses"]
    checkout = next(step for step in job["steps"] if step.get("uses", "").startswith("actions/checkout"))
    assert checkout["with"]["persist-credentials"] is False


def test_untrusted_pull_requests_cannot_reach_the_deploy_credentials() -> None:
    raw = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert "pull_request_target" not in raw
    assert "workflow_run" not in raw
    triggers = WORKFLOW.get("on", WORKFLOW.get(True))
    assert set(triggers) <= {"push", "pull_request", "workflow_dispatch"}
    # only the deploy job uses the GCP secrets
    for name, job in WORKFLOW["jobs"].items():
        if name != "deploy":
            assert "secrets." not in yaml.safe_dump(job)


def test_the_project_number_is_masked_before_anything_that_could_print_it() -> None:
    steps = WORKFLOW["jobs"]["deploy"]["steps"]
    first = steps[0]
    assert "::add-mask::" in first["run"]
    assert "uses" not in first


def test_deploy_job_passes_the_six_secrets_and_the_known_variables_only() -> None:
    job = WORKFLOW["jobs"]["deploy"]
    used = set(re.findall(r"secrets\.(\w+)", yaml.safe_dump(job)))
    assert used == {
        "GCP_PROJECT_ID",
        "GCP_REGION",
        "GCP_BUILDER_SA",
        "GCP_RUNTIME_SA",
        "GCP_WIF_PROVIDER",
        "GCP_DEPLOYER_SA",
        "DATABASE_OWNER_URL",  # only for the deploy step, and only with separate database logins
    }
    assert set(re.findall(r"vars\.(\w+)", yaml.safe_dump(job))) == {
        "DEPLOY",
        "GMAIL_MODE",
        "RUNNER_MODE",
        "RUNNER_DELIVERY",
        "SIGNUPS_OPEN",
        "LLM_MODE",
        "LLM_MODEL",
        "GOOGLE_SIGN_IN",
        "DB_LOGINS",
        "TURNSTILE",
        "GMAIL_CONNECT",
        "SIGNUP_ALERT_PER_HOUR",
        "HELP_URL",
        "SKILLS_AI",
        "CONNECTED_GMAIL_AI",
        "HOSTED_AI",
        "HOSTED_AI_DAILY_USD",
        "HOSTED_AI_DAILY_USD_ALL",
    }


# ---- the container


def test_dockerfile_runs_as_a_non_root_user_and_ships_no_secrets_or_scripts() -> None:
    text = (ROOT / "Dockerfile").read_text()
    assert re.search(r"^USER 10001", text, re.M)
    assert "COPY . " not in text
    ignored = (ROOT / ".dockerignore").read_text()
    for line in ("terraform", "scripts", ".env*", "*.tfstate*", "client_secret*.json"):
        assert line in ignored.splitlines()


def test_scripts_are_executable_and_parse() -> None:
    for name in ("deploy.sh", "set_secrets.py", "gmail_connect.py"):
        assert (ROOT / "scripts" / name).stat().st_mode & 0o100, name
    assert subprocess.run(["bash", "-n", str(ROOT / "scripts" / "deploy.sh")], check=False).returncode == 0


def test_env_names_match_the_apps_config() -> None:
    from app.core.config import SECRET_ENV_NAMES

    script = (ROOT / "scripts" / "deploy.sh").read_text()
    for env_name in SECRET_ENV_NAMES.values():
        assert f"{env_name}=winnowbox-" in script
