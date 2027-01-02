#!/usr/bin/env bash
# Runs a command in a pod of its own in the box's sandbox:
#   job.sh [-m MEMORY] [-c CPU] [-s STORAGE] [-d DIR] [-i IMAGE] NAME -- COMMAND...
# DIR (default: the current one) goes to /work and back. Git and agent settings go
# neither way, so code there cannot plant hooks beside the box's credentials.
set -euo pipefail
ns=${SANDBOX:?}
skip="--exclude=./.git --exclude=./.claude --exclude=./.codex --exclude=./.gemini --exclude=./.agents --exclude=./.cursor --exclude=./.opencode --exclude=./.venv"
mem=4Gi cpu=50m disk=10Gi dir=. image=
while getopts "m:c:s:d:i:" opt; do
  case $opt in
    m) mem=$OPTARG ;; c) cpu=$OPTARG ;; s) disk=$OPTARG ;; d) dir=$OPTARG ;; i) image=$OPTARG ;;
    *) exit 2 ;;
  esac
done
shift $((OPTIND - 1))
[ "${1:-}" ] && [ "${2:-}" = "--" ] && [ "${3:-}" ] \
  || { echo "usage: job.sh [-m MEMORY] [-c CPU] [-s STORAGE] [-d DIR] [-i IMAGE] NAME -- COMMAND..." >&2; exit 2; }
name="job-$1"; shift 2
[ -d "$dir" ] || { echo "no such directory: $dir" >&2; exit 2; }
if [ -z "$image" ]; then
  image=$(kubectl -n "$ns" get configmap box-job -o jsonpath='{.data.image}') && [ "$image" ] \
    || { echo "cannot read the default image from the ConfigMap box-job in $ns; pass -i IMAGE" >&2; exit 1; }
fi
cmd=$(printf '%q ' "$@")
# Half the limit, the least the sandbox allows: 5Gi -> 2.5Gi.
request=$(awk -v m="$mem" 'BEGIN { n = m + 0; sub(/^[0-9.]+/, "", m); print n / 2 m }')

kubectl -n "$ns" apply -f - >/dev/null <<EOF
apiVersion: v1
kind: Pod
metadata:
  name: $name
  labels:
    app.kubernetes.io/managed-by: box-job
spec:
  restartPolicy: Never
  # The node with room for what the job uses above its request.
  nodeSelector:
    kubernetes.io/hostname: homelab
  securityContext:
    runAsUser: 1000
    runAsGroup: 1000
    fsGroup: 1000
  containers:
    - name: job
      image: $image
      workingDir: /work
      env:
        - name: HOME
          value: /tmp/home
        - name: CMD
          value: $(printf '%s' "$cmd" | jq -Rs .)
      command:
        - bash
        - -c
        - |
          mkdir -p "\$HOME" && cd /work
          while [ ! -e /work/.start ]; do sleep 1; done
          set +e; bash -c "\$CMD"; echo \$? > /work/.exit
          sleep 3600
      resources:
        requests:
          cpu: "$cpu"
          memory: $request
          ephemeral-storage: 256Mi
        limits:
          memory: $mem
          ephemeral-storage: $disk
      volumeMounts:
        - name: work
          mountPath: /work
  volumes:
    - name: work
      emptyDir: {}
EOF
trap 'kubectl -n "$ns" delete pod "$name" --ignore-not-found --wait=false >/dev/null 2>&1' EXIT
# Fail fast when no node has room, instead of waiting for the image pull.
for _ in $(seq 1 12); do
  sched=$(kubectl -n "$ns" get pod "$name" -o jsonpath='{.status.conditions[?(@.type=="PodScheduled")].status}') || true
  [ "$sched" = True ] && break
  sleep 5
done
if [ "$sched" != True ]; then
  kubectl -n "$ns" get pod "$name" -o jsonpath='{.status.conditions[?(@.type=="PodScheduled")].message}{"\n"}' >&2
  echo "job pod $name cannot be scheduled; ask for less memory (-m), CPU (-c) or disk (-s)" >&2
  exit 1
fi
kubectl -n "$ns" wait --for=condition=Ready "pod/$name" --timeout=15m >/dev/null
pack() { (cd "$1" && shift && find . -mindepth 1 -maxdepth 1 -print0 | tar "$@" -cf - --null -T -); }
pack "$dir" $skip | kubectl -n "$ns" exec -i "$name" -- tar -C /work -xf -
kubectl -n "$ns" exec "$name" -- touch /work/.start
kubectl -n "$ns" logs -f "$name" &
logs=$!
while ! status=$(kubectl -n "$ns" exec "$name" -- cat /work/.exit 2>/dev/null); do
  # Only an empty answer means that the pod is gone; an API error is tried again.
  phase=$(kubectl -n "$ns" get pod "$name" --ignore-not-found -o jsonpath='{.status.phase}') || { sleep 5; continue; }
  case $phase in
    Running|Pending) sleep 5 ;;
    *) kill "$logs" 2>/dev/null || true
       kubectl -n "$ns" get pod "$name" -o jsonpath='{.status.containerStatuses[0].state}{"\n"}' 2>/dev/null || true
       echo "job pod $name ended (${phase:-Gone}) before the command finished" >&2
       exit 1 ;;
  esac
done
sleep 1; kill "$logs" 2>/dev/null || true; wait "$logs" 2>/dev/null || true
kubectl -n "$ns" exec "$name" -- sh -c "cd /work && find . -mindepth 1 -maxdepth 1 -print0 | tar --exclude=./.start --exclude=./.exit $skip -cf - --null -T -" | tar -C "$dir" -xf -
exit "$status"
