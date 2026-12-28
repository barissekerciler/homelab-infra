"""No Service selects the pods of a Job or CronJob."""

from flux_build import PATHS, rendered


def job_pod_labels(row):
    template = (row["spec"]["jobTemplate"]["spec"]["template"] if row["kind"] == "CronJob"
                else row["spec"]["template"])
    return (template.get("metadata") or {}).get("labels") or {}


def test_job_pods_never_become_service_endpoints():
    # A running job pod with an app's labels joins its Service's endpoints and
    # refuses that app's connections while it runs.
    for path in PATHS:
        rows = rendered(path)
        services = [row for row in rows if row["kind"] == "Service" and row["spec"].get("selector")]
        for job in (row for row in rows if row["kind"] in ("Job", "CronJob")):
            labels = job_pod_labels(job)
            namespace = job["metadata"].get("namespace")
            for service in services:
                if service["metadata"].get("namespace") == namespace:
                    assert not service["spec"]["selector"].items() <= labels.items(), (
                        f'{job["metadata"]["name"]} matches Service {service["metadata"]["name"]}')
