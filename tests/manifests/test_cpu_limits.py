"""Every active container has a CPU ceiling no larger than half of a four-core node."""

from functools import lru_cache
from pathlib import Path
import re
import subprocess

import pytest
import yaml
from private_values import need


ROOT = Path(__file__).resolve().parents[2]
NODE_HALF_MILLICORES = 2000
# Containers allowed above half a node, with the reason.
CPU_CEILING_EXCEPTIONS: dict[str, int] = {}
WORKLOAD_KINDS = {"Deployment", "StatefulSet", "DaemonSet", "Job", "CronJob"}

# Helm values paths that render a container, per active Flux HelmRelease.
HELM_RESOURCES = [
    ("infrastructure/cilium/release.yaml", ""),
    ("infrastructure/cilium/release.yaml", "operator"),
    ("infrastructure/cert-manager/controller/release.yaml", ""),
    ("infrastructure/cert-manager/controller/release.yaml", "cainjector"),
    ("infrastructure/cert-manager/controller/release.yaml", "webhook"),
    ("infrastructure/cert-manager/controller/release.yaml", "startupapicheck"),
    ("infrastructure/traefik/release.yaml", ""),
    ("infrastructure/flux-operator/release.yaml", ""),
    ("infrastructure/reloader/release.yaml", "reloader.deployment"),
    ("infrastructure/oauth2-proxy/home-bariss-dev/release.yaml", ""),
    ("apps/production/immich/release.yaml", "server.controllers.main.containers.main"),
    ("apps/production/immich/release.yaml", "machine-learning.controllers.main.containers.main"),
    ("apps/production/immich/release.yaml", "valkey.controllers.main.containers.main"),
    ("apps/production/media/jellyfin/release.yaml", ""),
    ("apps/production/vikunja/release.yaml", "vikunja"),
    ("apps/production/openbao/release.yaml", "server"),
    ("infrastructure/external-secrets/controller/release.yaml", ""),
    ("infrastructure/external-secrets/controller/release.yaml", "webhook"),
    ("infrastructure/external-secrets/controller/release.yaml", "certController"),
    ("apps/production/jenkins/release.yaml", "controller"),
    ("apps/production/jenkins/release.yaml", "controller.sidecars.configAutoReload"),
    ("apps/production/jenkins/release.yaml", "agent"),
    ("infrastructure/monitoring/kube-prometheus-stack/release.yaml", "prometheusOperator"),
    ("infrastructure/monitoring/kube-prometheus-stack/release.yaml",
     "prometheusOperator.prometheusConfigReloader"),
    ("infrastructure/monitoring/kube-prometheus-stack/release.yaml", "prometheus.prometheusSpec"),
    ("infrastructure/monitoring/kube-prometheus-stack/release.yaml", "kube-state-metrics"),
    ("infrastructure/monitoring/kube-prometheus-stack/release.yaml", "prometheus-node-exporter"),
    ("infrastructure/monitoring/kube-prometheus-stack/release.yaml", "prometheus-node-exporter.kubeRBACProxy"),
    ("infrastructure/monitoring/grafana/release.yaml", ""),
    ("infrastructure/monitoring/grafana/release.yaml", "sidecar"),
    ("infrastructure/cloudnative-pg/release.yaml", ""),
    ("infrastructure/cloudnative-pg/barman-cloud.yaml", ""),
] + [
    (f"infrastructure/democratic-csi/{driver}/release.yaml", key)
    for driver in ("iscsi", "nfs")
    for key in (
        "controller.driver", "controller.externalAttacher", "controller.externalProvisioner",
        "controller.externalResizer", "controller.externalSnapshotter",
        "node.driver", "node.driverRegistrar", "node.cleanup", "csiProxy",
    )
]


def millicores(value):
    value = str(value)
    if value.endswith("m"):
        return int(value[:-1])
    return int(float(value) * 1000)


def assert_bounded(resources, where):
    requests = (resources or {}).get("requests") or {}
    limits = (resources or {}).get("limits") or {}
    assert "cpu" in limits, f"{where} has no CPU limit"
    # Without an explicit request Kubernetes reserves the whole limit.
    assert "cpu" in requests, f"{where} has no CPU request"
    ceiling = CPU_CEILING_EXCEPTIONS.get(where, NODE_HALF_MILLICORES)
    assert millicores(requests["cpu"]) <= millicores(limits["cpu"]) <= ceiling, where


