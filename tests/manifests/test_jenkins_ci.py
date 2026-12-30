"""homelab-infra's and the tenant's checks run on Jenkins: never for forks, without cluster access."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
JENKINSFILE = (ROOT / "Jenkinsfile").read_text(encoding="utf-8")


def jcasc():
    return yaml.safe_load((ROOT / "apps/production/jenkins/jcasc.yaml").read_text(encoding="utf-8"))


def job_scripts():
    """The repositories' script, which makes one job for each row of its list, and WatchParty's."""
    repositories, watchparty = (job["script"] for job in jcasc()["jobs"])
    return repositories, watchparty


def repositories():
    """The rows of the list, by name."""
    rows = [dict(re.findall(r"(\w+): '([^']*)'", row))
            for row in re.findall(r"^ *\[(name: .*?)\],$", job_scripts()[0], re.M | re.S)]
    return {row["name"]: row for row in rows}


def pods():
    """The agent pods: the checks' and, on main, the image build's."""
    checks, image = re.findall(r"yaml '''\n(.*?)'''", JENKINSFILE, re.S)
    return yaml.safe_load(checks), yaml.safe_load(image)


def test_each_job_builds_its_own_repository_and_never_a_fork():
    rows = repositories()
    # Each repository's owner has its own GitHub App.
    assert {name: (row["owner"], row["credentials"]) for name, row in rows.items()} == {
        "homelab-infra": ("barissekerciler", "github-app"),
        "homelab-private": ("barissekerciler-org", "github-app-org"),
        "tahta": ("barissekerciler", "github-app"),
        "codeview": ("barissekerciler", "github-app")}
    script, watchparty = job_scripts()
    assert re.search(r"^ *repositories\.each \{ repo ->\n *multibranchPipelineJob\(repo\.name\) \{$", script, re.M)
    for line in ("repository(repo.name)", "repoOwner(repo.owner)", "credentialsId(repo.credentials)",
                 "scriptPath('Jenkinsfile')", "gitHubPullRequestDiscovery"):
        assert line in script
    # WatchParty's Jenkinsfile lives in this repository, on main only.
    assert "multibranchPipelineJob('watchparty')" in watchparty and "includes('main')" in watchparty
    for script in job_scripts():
        # A fork's Jenkinsfile would run in the cluster.
        assert "gitHubForkDiscovery" not in script and "ForkPullRequestDiscovery" not in script
        # Configuration as Code reads this as a variable of its own.
        assert "${" not in script


def test_merged_branches_of_tahta_and_codeview_do_not_build_beside_main():
    builds = {name: row.get("builds") for name, row in repositories().items()}
    assert builds == {"homelab-infra": None, "homelab-private": None, "tahta": "main PR-*", "codeview": "main PR-*"}
    assert "includes(repo.builds)" in job_scripts()[0]


def test_jenkins_has_the_job_dsl_plugin():
    release = yaml.safe_load((ROOT / "apps/production/jenkins/release.yaml").read_text(encoding="utf-8"))
    plugins = release["spec"]["values"]["controller"]["additionalPlugins"]
    assert "job-dsl" in plugins


def test_the_pods_have_no_cluster_access():
    checks, image = (pod["spec"] for pod in pods())
    for spec in (checks, image):
        assert spec["automountServiceAccountToken"] is False
        assert "serviceAccountName" not in spec
    assert checks["securityContext"]["runAsNonRoot"] is True
