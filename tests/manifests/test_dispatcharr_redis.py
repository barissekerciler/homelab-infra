"""Dispatcharr's Redis runs beside its stream reader, in the web pod."""

from pathlib import Path

import yaml


DIR = Path(__file__).resolve().parents[2] / "apps/production/media/dispatcharr"


def rows(name):
    return [row for row in yaml.safe_load_all((DIR / name).read_text(encoding="utf-8")) if row]


def pod(name):
    return next(row["spec"]["template"]["spec"] for row in rows("deployment.yaml")
                if row["kind"] == "Deployment" and row["metadata"]["name"] == name)


def env(container):
    return {item["name"]: item.get("value") for item in container["env"]}


def test_redis_is_a_native_sidecar_that_keeps_nothing_on_disk():
    init = pod("dispatcharr")["initContainers"]
    assert [c["name"] for c in init][:2] == ["gluetun", "redis"]
    redis = init[1]
    assert redis["restartPolicy"] == "Always"
    # Dispatcharr starts once Redis answers.
    assert redis["startupProbe"]["exec"]["command"] == ["redis-cli", "ping"]
    assert redis["args"] == ["redis-server", "--save", "", "--appendonly", "no"]
    assert "memory" in redis["resources"]["limits"]


def test_web_uses_it_over_loopback_and_the_others_through_its_service():
    web = next(c for c in pod("dispatcharr")["containers"] if c["name"] == "dispatcharr")
    assert env(web)["REDIS_HOST"] == "127.0.0.1"
    service = next(row for row in rows("service.yaml") if row["metadata"]["name"] == "dispatcharr-redis")
    assert service["spec"]["selector"] == {"app": "dispatcharr", "component": "web"}
    assert service["spec"]["ports"][0]["targetPort"] == "redis"
    worker = pod("dispatcharr-celery")["containers"][0]
    job = next(row for row in rows("stream-settings-job.yaml") if row["kind"] == "Job")
    job = job["spec"]["template"]["spec"]["containers"][0]
    for container in (worker, job):
        values = env(container)
        assert values["REDIS_HOST"] == "dispatcharr-redis", container["name"]
        assert "REDIS_DB" not in values, container["name"]
