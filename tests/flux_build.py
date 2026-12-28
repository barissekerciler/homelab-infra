"""The paths Flux applies from this repository and the objects kustomize renders from them."""

from functools import lru_cache
from pathlib import Path
import subprocess

import yaml

ROOT = Path(__file__).resolve().parents[1]


def kustomizations():
    """The spec of every Flux Kustomization in clusters/homelab, by name."""
    specs = {}
    for path in sorted((ROOT / "clusters/homelab").glob("*.yaml")):
        for document in yaml.safe_load_all(path.read_text(encoding="utf-8")):
            if document and document["kind"] == "Kustomization":
                specs[document["metadata"]["name"]] = document["spec"]
    return specs


# Every path a Flux Kustomization in clusters/homelab applies.
PATHS = sorted({spec["path"].removeprefix("./") for spec in kustomizations().values()})


@lru_cache(maxsize=None)
def rendered(path):
    """The objects of `kustomize build path`; every test shares them, so none may change them."""
    result = subprocess.run(["kustomize", "build", path], cwd=ROOT, capture_output=True,
                            text=True, encoding="utf-8", timeout=120, check=True)
    return [row for row in yaml.safe_load_all(result.stdout) if row]


def resource(rows, kind, name, namespace=None):
    """The one object of that kind and name, in `namespace` when it is given."""
    matches = [row for row in rows if row["kind"] == kind and row["metadata"]["name"] == name
               and namespace in (None, row["metadata"].get("namespace"))]
    assert len(matches) == 1, f"expected one {kind}/{name}, found {len(matches)}"
    return matches[0]


def find(path, kind, name):
    return resource(rendered(path), kind, name)
