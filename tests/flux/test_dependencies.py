import unittest
from pathlib import Path

from flux_build import kustomizations


REPO_ROOT = Path(__file__).resolve().parents[2]


def dependency_names(name):
    return [dependency["name"] for dependency in kustomizations()[name].get("dependsOn", [])]


class FluxDependencyGraphTest(unittest.TestCase):
    def test_prod_depends_on_infrastructure_and_the_shared_postgresql(self):
        self.assertEqual(
            dependency_names("prod"),
            ["infrastructure", "postgresql"],
        )

    def test_shared_postgresql_is_applied_once_before_both_clusters(self):
        # apps/base/postgresql is applied only by its own Kustomization.
        self.assertEqual(dependency_names("postgresql"), ["infrastructure"])
        self.assertEqual(kustomizations()["postgresql"]["path"], "./apps/base/postgresql")
        for overlay in ("production", "dev"):
            text = (REPO_ROOT / "apps" / overlay / "postgresql" / "kustomization.yaml").read_text(
                encoding="utf-8"
            )
            self.assertIn("  - ../../base/postgresql/cluster\n", text)
            self.assertNotRegex(text, r"(?m)^  - \.\./\.\./base/postgresql$")

    def test_infrastructure_waits_for_sources_and_cert_issuers(self):
        self.assertEqual(
            dependency_names("infrastructure"),
            ["sources", "cert-issuers"],
        )

    def test_cert_issuers_wait_for_cert_manager_and_external_secrets(self):
        self.assertEqual(
            dependency_names("cert-issuers"),
            ["cert-manager", "external-secrets"],
        )

    def test_external_secrets_waits_only_for_sources(self):
        self.assertEqual(
            dependency_names("external-secrets"),
            ["sources"],
        )

    def test_infrastructure_configs_wait_for_infrastructure(self):
        self.assertEqual(
            dependency_names("infrastructure-configs"),
            ["infrastructure"],
        )

    def test_dev_depends_on_infrastructure_and_the_shared_postgresql(self):
        self.assertEqual(
            dependency_names("dev"),
            ["infrastructure", "postgresql"],
        )

    def test_democratic_csi_depends_on_general_infrastructure(self):
        self.assertEqual(
            dependency_names("democratic-csi"),
            ["infrastructure"],
        )

    def test_prod_applies_without_waiting_for_all_workloads(self):
        self.assertIsNot(kustomizations()["prod"].get("wait"), True)

    def test_infrastructure_has_single_owners_for_sources_and_cert_manager(self):
        text = (REPO_ROOT / "infrastructure" / "kustomization.yaml").read_text(
            encoding="utf-8"
        )
        self.assertNotRegex(text, r"(?m)^\s+- sources$")
        self.assertNotRegex(text, r"(?m)^\s+- cert-manager$")

    def test_health_waits_stay_on_stateful_boundaries(self):
        self.assertIs(kustomizations()["democratic-csi"].get("wait"), True)

    def test_media_apps_are_part_of_prod(self):
        self.assertFalse((REPO_ROOT / "clusters" / "homelab" / "media-truenas.yaml").exists())
        self.assertFalse((REPO_ROOT / "apps" / "production" / "media-truenas").exists())


if __name__ == "__main__":
    unittest.main()
