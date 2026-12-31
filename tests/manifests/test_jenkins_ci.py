"""homelab-infra's and the tenant's checks run on Jenkins: never for strangers, without cluster access."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from flux_build import rendered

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


def test_each_job_builds_its_own_repository():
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
        # Configuration as Code reads this as a variable of its own.
        assert "${" not in script


def test_a_fork_never_brings_its_own_jenkinsfile():
    assert [name for name, row in repositories().items() if "forks" in row] == ["homelab-infra"]
    script, watchparty = job_scripts()
    # TrustNobody: Jenkins takes the target branch's Jenkinsfile, which has the check below.
    assert re.search(r"if \(repo\.forks\) \{\s+gitHubForkDiscovery \{\s+strategyId\(1\)\s+trust \{\s+(//.*\s+)?gitHubTrustNobody\(\)\s+\}", script)
    assert script.count("gitHubForkDiscovery") == script.count("gitHubTrust") == 1
    assert "ForkDiscovery" not in watchparty and "ForkPullRequestDiscovery" not in script + watchparty


def test_a_strangers_pull_request_ends_before_it_gets_a_pod():
    # The first statement of the file, before the pipeline and its pod. Without the author
    # a stranger could delete the fork: Jenkins then sets no CHANGE_FORK.
    code = "\n".join(line for line in JENKINSFILE.splitlines() if not line.startswith("//")).strip()
    assert code.startswith("""if (env.CHANGE_ID && !(env.CHANGE_AUTHOR in ['barissekerciler', 'my-homelab-account']
        && env.CHANGE_FORK in [null, 'my-homelab-account'])) {
    error(""")
    assert re.match(r"[^}]*\}[^}]*\}[^}]*\}\n\npipeline \{", code)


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


@pytest.mark.parametrize("failures, exit_code, runs", [(0, 0, 1), (1, 0, 2), (2, 1, 2)])
def test_a_failed_render_runs_once_more(tmp_path, failures, exit_code, runs):
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash not installed")
    [script] = re.findall(r"stage\('Render'\).*?sh '''(.*?)'''", JENKINSFILE, re.S)
    # Stands in for flate, whose first $FAILURES runs fail, and for sleep. Groovy halves the backslashes.
    fakes = 'flate() { echo run >> "$CALLS"; [ "$(wc -l < "$CALLS")" -gt "$FAILURES" ]; }\nsleep() { :; }\n'
    (tmp_path / "render.sh").write_text(
        fakes + script.replace("/tmp/bin/flate", "flate").replace("\\\\", "\\"), encoding="utf-8", newline="\n")
    calls = tmp_path / "calls"
    result = subprocess.run([bash, str(tmp_path / "render.sh")], cwd=ROOT, capture_output=True, text=True, timeout=60,
                            env={**os.environ, "CALLS": str(calls), "FAILURES": str(failures)})
    assert (result.returncode, len(calls.read_text(encoding="utf-8").splitlines())) == (exit_code, runs), result.stderr


def jenkins(kind, name, namespace="jenkins"):
    rows = [row for row in rendered("apps/production") if row["kind"] == kind and row["metadata"]["name"] == name
            and row["metadata"].get("namespace") == namespace]
    assert len(rows) == 1, f"expected one {kind}/{namespace}/{name}, found {len(rows)}"
    return rows[0]


def test_jenkins_signs_in_with_keycloak():
    controller = jenkins("HelmRelease", "jenkins")["spec"]["values"]["controller"]
    assert "oic-auth" in controller["additionalPlugins"]
    [(kind, realm)] = yaml.safe_load(controller["JCasC"]["securityRealm"]).items()
    client = jenkins("KeycloakOIDCClient", "jenkins", "keycloak")["spec"]
    server = jenkins("Keycloak", "keycloak", "keycloak")["spec"]["hostname"]["hostname"]
    assert kind == "oic" and realm["clientId"] == "jenkins"
    assert realm["serverConfiguration"]["wellKnown"]["wellKnownOpenIDConfigurationUrl"] == (
        f"{server}/realms/{client['realm']}/.well-known/openid-configuration")
    assert realm["userNameField"] == "preferred_username"
    # Left out, Jenkins ignores case in names and warns about it.
    assert realm["userIdStrategy"] == realm["groupIdStrategy"] == "caseSensitive"
    # Jenkins builds the address Keycloak returns to from its own one.
    assert controller["jenkinsUrlProtocol"] == "https"
    host = controller["ingress"]["hostName"]
    assert client["client"]["redirectUris"] == [f"https://{host}/securityRealm/finishLogin"]


def test_jenkins_and_keycloak_read_the_same_generated_secret():
    mine = jenkins("ExternalSecret", "keycloak-jenkins")["spec"]["data"]
    assert mine == jenkins("ExternalSecret", "keycloak-jenkins", "keycloak")["spec"]["data"]
    controller = jenkins("HelmRelease", "jenkins")["spec"]["values"]["controller"]
    env = {row["name"]: row for row in controller["containerEnv"]}
    assert env["KEYCLOAK_CLIENT_SECRET"]["valueFrom"] == {
        "secretKeyRef": {"name": "keycloak-jenkins", "key": mine[0]["secretKey"]}}
    [realm] = yaml.safe_load(controller["JCasC"]["securityRealm"]).values()
    # From the environment: the configuration is a ConfigMap.
    assert realm["clientSecret"] == "${KEYCLOAK_CLIENT_SECRET}"


def test_jenkins_own_account_still_signs_in():
    # The way in while Keycloak is down.
    controller = jenkins("HelmRelease", "jenkins")["spec"]["values"]["controller"]
    [realm] = yaml.safe_load(controller["JCasC"]["securityRealm"]).values()
    [hatch] = [item["escapeHatch"] for item in realm["properties"] if "escapeHatch" in item and isinstance(item, dict)]
    assert (hatch["username"], hatch["secret"]) == ("${chart-admin-username}", "${chart-admin-password}")
    assert controller["admin"]["existingSecret"] == "jenkins-admin-secret"
