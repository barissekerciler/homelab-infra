import unittest
from pathlib import Path

import pytest
import yaml

from flux_build import kustomizations


REPO_ROOT = Path(__file__).resolve().parents[2]


def dependency_names(name):
    return [dependency["name"] for dependency in kustomizations()[name].get("dependsOn", [])]


@pytest.mark.parametrize("name, expected", [
    ("external-secrets", ["sources"]),
    ("infrastructure", ["sources", "cert-issuers"]),
    ("democratic-csi", ["infrastructure"]),
    ("prod", ["infrastructure", "postgresql"]),
    ("dev", ["infrastructure", "postgresql"]),
])
def test_kustomization_depends_on(name, expected):
    assert dependency_names(name) == expected


class FluxDependencyGraphTest(unittest.TestCase):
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

    def test_prod_applies_without_waiting_for_all_workloads(self):
        self.assertIsNot(kustomizations()["prod"].get("wait"), True)

    def test_infrastructure_lists_no_path_of_another_kustomization(self):
        text = (REPO_ROOT / "infrastructure" / "kustomization.yaml").read_text(encoding="utf-8")
        owned = {spec["path"].removeprefix("./infrastructure/") for spec in kustomizations().values()}
        self.assertLessEqual({"sources", "cert-manager/controller", "cert-manager/cert-issuers"}, owned)
        self.assertEqual(owned & set(yaml.safe_load(text)["resources"]), set())
