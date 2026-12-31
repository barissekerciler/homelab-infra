// Checks for every branch, its own pull requests and those of the agents'
// account: validate, tests and a flate render. On main it also builds the
// claude-browser image.

// The repository is public, and the code of a pull request runs in the cluster.
// For a pull request from a fork Jenkins reads this file from the target branch
// (apps/production/jenkins/jcasc.yaml), so a stranger's ends here, before it
// gets a pod. The author counts too: a deleted fork has no CHANGE_FORK.
if (env.CHANGE_ID && !(env.CHANGE_AUTHOR in ['barissekerciler', 'my-homelab-account']
        && env.CHANGE_FORK in [null, 'my-homelab-account'])) {
    error("No build for ${env.CHANGE_AUTHOR}'s pull request from the fork ${env.CHANGE_FORK}")
}

pipeline {
    agent {
        kubernetes {
            defaultContainer 'tools'
            yaml '''
apiVersion: v1
kind: Pod
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  securityContext:
    runAsNonRoot: true
    runAsUser: 1000
    runAsGroup: 1000
    fsGroup: 1000
  containers:
    - name: jnlp
      resources:
        requests:
          cpu: 5m
          memory: 256Mi
        limits:
          memory: 512Mi
    - name: tools
      image: ghcr.io/astral-sh/uv:0.13.7-python3.13-trixie@sha256:6299696d13e91e9d58e910fca4e503e89f217229a2c4c840a11b367dc24816f4
      command: [sleep, infinity]
      env:
        - name: HOME
          value: /tmp
        - name: KUSTOMIZE_VERSION
          value: v5.8.3
        - name: KUBECONFORM_VERSION
          value: v0.8.0
        - name: FLATE_VERSION
          value: v0.7.1
        - name: JQ_VERSION
          value: "1.8.2"
        # Render downloads the charts, Diff reads them from here.
        - name: FLATE_CACHE_DIR
          value: /tmp/flate
      resources:
        requests:
          cpu: 100m
          memory: 512Mi
        limits:
          memory: 3Gi
'''
        }
    }
    options {
        timeout(time: 30, unit: 'MINUTES')
        disableConcurrentBuilds(abortPrevious: true)
        buildDiscarder(logRotator(numToKeepStr: '30'))
        timestamps()
    }
    stages {
        stage('Tools') {
            steps {
                // Release binaries, downloaded at the same time, each checked against
                // its published SHA-256.
                sh '''#!/bin/bash
set -euo pipefail
mkdir -p /tmp/bin /tmp/dl && cd /tmp/dl
fetch() { # release URL, archive, expected sha256, binary in the archive
    curl -fsSL --retry 3 -o "$2" "$1/$2"
    echo "$3  $2" | sha256sum -c -
    tar -xzf "$2" -C /tmp/bin "$4"
}
downloads=()
# The tests' packages, into uv's cache.
uv run --no-project --with pytest --with pyyaml python -c 'import pytest, yaml' & downloads+=($!)
gh=https://github.com
k=$gh/kubernetes-sigs/kustomize/releases/download/kustomize%2F$KUSTOMIZE_VERSION
f=kustomize_${KUSTOMIZE_VERSION}_linux_amd64.tar.gz
fetch "$k" "$f" "$(curl -fsSL "$k/checksums.txt" | awk -v f="$f" '$2 == f { print $1 }')" kustomize & downloads+=($!)
c=$gh/yannh/kubeconform/releases/download/$KUBECONFORM_VERSION
f=kubeconform-linux-amd64.tar.gz
fetch "$c" "$f" "$(curl -fsSL "$c/CHECKSUMS" | awk -v f="$f" '$2 == f { print $1 }')" kubeconform & downloads+=($!)
l=$gh/home-operations/flate/releases/download/$FLATE_VERSION
f=flate_${FLATE_VERSION#v}_linux_amd64.tar.gz
fetch "$l" "$f" "$(curl -fsSL "$l/$f.sha256" | awk '{ print $1 }')" flate & downloads+=($!)
# The tests run the AI box's scripts, which need jq; its release is the bare binary.
j=$gh/jqlang/jq/releases/download/jq-$JQ_VERSION
f=jq-linux-amd64
curl -fsSL --retry 3 -o "$f" "$j/$f" & downloads+=($!)
for download in "${downloads[@]}"; do wait "$download"; done
echo "$(curl -fsSL "$j/sha256sum.txt" | awk -v f="$f" '$2 == f { print $1 }')  $f" | sha256sum -c -
install -m 755 "$f" /tmp/bin/jq
/tmp/bin/kustomize version && /tmp/bin/kubeconform -v && /tmp/bin/flate --version && /tmp/bin/jq --version
'''
            }
        }
        stage('Checks') {
            // Side by side. Each runs to its end, so one log shows every failure.
            parallel {
                stage('Validate') {
                    steps {
                        sh 'PATH=/tmp/bin:$PATH bash scripts/validate.sh'
                    }
                }
                // Tests that need private values from .env are skipped in both.
                stage('Tests') {
                    steps {
                        sh 'PATH=/tmp/bin:$PATH uv run --no-project --with pytest --with pyyaml python -m pytest tests -p no:cacheprovider --ignore=tests/manifests/test_frigate.py'
                    }
                }
                stage('Frigate tests') {
                    // Most of their time they wait for the copy loops they run.
                    steps {
                        sh 'PATH=/tmp/bin:$PATH uv run --no-project --with pytest --with pyyaml python -m pytest tests/manifests/test_frigate.py -p no:cacheprovider'
                    }
                }
                stage('Flux') {
                    stages {
                        stage('Render') {
                            steps {
                                // flate skips what needs Secrets or the private tenant
                                // repository. When a connection to a chart's registry breaks,
                                // it gives up within seconds, so a failed render runs once
                                // more; what the first one downloaded is in the cache.
                                sh '''#!/bin/bash
set -euo pipefail
kube=$(sed -n 's/^ *version: \\(v[0-9.]*\\).*/\\1/p' infrastructure/tuppr/upgrades/kubernetes.yaml)
render() { /tmp/bin/flate test --allow-missing-kinds Secret --kube-version "$kube" --no-progress; }
render || { echo 'The render failed; it runs once more in 15 seconds.'; sleep 15; render; }
'''
                            }
                        }
                        stage('Diff') {
                            when { changeRequest() }
                            steps {
                                // What the pull request changes in the rendered cluster, for
                                // review in this log; it never fails the build.
                                catchError(buildResult: 'SUCCESS', stageResult: 'UNSTABLE') {
                                    sh '''#!/bin/bash
set -euo pipefail
kube=$(sed -n 's/^ *version: \\(v[0-9.]*\\).*/\\1/p' infrastructure/tuppr/upgrades/kubernetes.yaml)
/tmp/bin/flate diff --base "origin/$CHANGE_TARGET" --allow-missing-kinds Secret --kube-version "$kube" --no-progress
'''
                                }
                            }
                        }
                    }
                }
            }
        }
        stage('Browser image') {
            // Built on main when apps/production/ai-box/base/browser/image changed
            // since the last successful build.
            when {
                beforeAgent true
                branch 'main'
                expression {
                    def last = env.GIT_PREVIOUS_SUCCESSFUL_COMMIT
                    return !last || sh(returnStatus: true,
                        script: "git diff --quiet ${last} HEAD -- apps/production/ai-box/base/browser/image") != 0
                }
            }
            agent {
                kubernetes {
                    defaultContainer 'buildkit'
                    yaml '''
apiVersion: v1
kind: Pod
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  containers:
    - name: jnlp
      resources:
        requests:
          cpu: 5m
          memory: 256Mi
        limits:
          memory: 512Mi
    # Rootless BuildKit, unprivileged, without registry credentials.
    - name: buildkit
      image: moby/buildkit:v0.34.1-rootless@sha256:f68752a5a94acfcdad2d07867b7075601a421638e17fc5f28efc1c814d0c4f89
      command: [sleep, infinity]
      env:
        - name: BUILDKITD_FLAGS
          value: --oci-worker-no-process-sandbox
      resources:
        requests:
          cpu: 15m
          memory: 1536Mi
        limits:
          cpu: "2"
          memory: 4Gi
      securityContext:
        runAsUser: 1000
        runAsGroup: 1000
        seccompProfile:
          type: Unconfined
        appArmorProfile:
          type: Unconfined
      volumeMounts:
        - name: buildkitd
          mountPath: /home/user/.local/share/buildkit
    # Pushes the finished image. Only this container mounts ghcr-push.
    - name: push
      image: quay.io/skopeo/stable:v1.25.1@sha256:467edb06cc8e897bd29d5ea3e8b2bba214b7e78d55c117845b9056c5210b51fd
      command: [sleep, infinity]
      env:
        - name: HOME
          value: /tmp
        - name: REGISTRY_AUTH_FILE
          value: /auth/config.json
      resources:
        requests:
          cpu: 5m
          memory: 64Mi
        limits:
          memory: 1Gi
      securityContext:
        runAsUser: 1000
        runAsGroup: 1000
      volumeMounts:
        - name: registry-auth
          mountPath: /auth
          readOnly: true
        - name: flux-scan
          mountPath: /flux-scan
          readOnly: true
  volumes:
    - name: buildkitd
      emptyDir: {}
    # ghcr-push (apps/production/jenkins/ghcr-push-secret.yaml).
    - name: registry-auth
      secret:
        secretName: ghcr-push
        items:
          - key: .dockerconfigjson
            path: config.json
    # The address of the image's Flux Receiver
    # (apps/production/jenkins/flux-image-scan.yaml). Optional, so a missing
    # one fails the scan request and not the pod.
    - name: flux-scan
      secret:
        secretName: flux-image-scan
        optional: true
        items:
          - key: claude-browser
            path: curl.conf
'''
                }
            }
            environment {
                IMAGE = 'ghcr.io/barissekerciler/claude-browser'
            }
            steps {
                // The tag is main-<commit time>-<commit>, and the ImagePolicy
                // `claude-browser` takes the newest.
                sh '''
                    set -eu
                    echo "main-$(git log -1 --format=%ct)-$(git rev-parse HEAD | cut -c1-8)" > "${WORKSPACE}/image.tag"
                    buildctl-daemonless.sh build \
                        --frontend=dockerfile.v0 \
                        --local context=apps/production/ai-box/base/browser/image \
                        --local dockerfile=apps/production/ai-box/base/browser/image \
                        --opt filename=Dockerfile \
                        --output "type=oci,dest=${WORKSPACE}/image.tar" \
                        --progress=plain
                '''
                container('push') {
                    sh '''
                        set -eu
                        tag=$(cat "${WORKSPACE}/image.tag")
                        skopeo copy "oci-archive:${WORKSPACE}/image.tar" "docker://${IMAGE}:${tag}"
                        echo "pushed ${IMAGE}:${tag}"
                    '''
                }
                // Flux deploys the image without waiting for its hourly scan, which
                // still finds it when this fails: the build is then unstable.
                catchError(buildResult: 'UNSTABLE', stageResult: 'FAILURE', catchInterruptions: false,
                        message: 'Flux took no scan request; its hourly scan deploys the image') {
                    container('push') {
                        sh '''
                            curl --config /flux-scan/curl.conf --request POST --fail --silent --show-error \
                                --connect-timeout 5 --max-time 10 --retry 5 --retry-all-errors --retry-max-time 60
                        '''
                    }
                }
            }
        }
    }
}
