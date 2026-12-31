// Checks every pull request and pushes its image; after the merge main releases
// that image. A repository's Jenkinsfile names only what is its own:
//
//   @Library('homelab') _
//   imagePipeline(
//       image: 'tahta',                      // ghcr.io/barissekerciler/tahta
//       dependencies: 'Cargo.toml Cargo.lock', // what the Dockerfile's stage "deps" is built from
//       check: 'check',                      // the Dockerfile's stage that checks the code
//       // Only for tests that need more than BuildKit: the files of the stage
//       // "check" names land in tests-bin, and this container runs the script.
//       containers: '''YAML list''',
//       test: [container: 'tests', script: '''...'''])
//
// The Dockerfile needs a stage "deps" with the compiled dependencies; a change
// above the end of its FROM line, or in "dependencies", builds them again.
// A new image also needs a job (apps/production/jenkins/jcasc.yaml) and a
// Receiver (flux-image-scan.yaml and flux-image-scan-secret.yaml there).
def call(Map project) {
    // A misspelled or empty "test" would push an image nobody tested.
    def unknown = project.keySet() - ['image', 'dependencies', 'check', 'containers', 'test']
    def missing = ['image', 'dependencies', 'check'].findAll { !project[it] }
    if (project.containsKey('test') && !(project.test?.container && project.test?.script)) {
        missing << 'the container or script of test'
    }
    if (unknown || missing) {
        error("imagePipeline: unknown ${unknown}, missing ${missing}")
    }

    pipeline {
        agent {
            kubernetes {
                yaml buildPod(project.image, project.containers)
            }
        }
        options {
            skipDefaultCheckout()
            timeout(time: 60, unit: 'MINUTES')
            disableConcurrentBuilds()
            buildDiscarder(logRotator(numToKeepStr: '20'))
            timestamps()
        }
        stages {
            stage('Checkout') {
                steps {
                    script {
                        def source = checkout scm
                        def time = sh(returnStdout: true, script: 'git log -1 --format=%ct').trim()
                        // The dependencies change with these files only.
                        def deps = sh(returnStdout: true, script: "(sed '/AS deps\$/q' Dockerfile; cat ${project.dependencies}) | sha256sum").trim()
                        // A pull request's image is named after its tree, which main
                        // has too after the merge. Flux takes main's names only.
                        def tree = sh(returnStdout: true, script: 'git rev-parse "HEAD^{tree}"').trim()
                        def image = "ghcr.io/barissekerciler/${project.image}"
                        env.CACHE = "${image}:deps-${deps.take(16)}"
                        env.TESTED = "${image}:tree-${tree}"
                        env.TARGET = env.BRANCH_NAME == 'main' ? "${image}:main-${time}-${source.GIT_COMMIT.take(8)}" : env.TESTED
                        env.CHECK = project.check
                    }
                }
            }
            // The image of the pull request is built and tested, so main gives it a
            // second name. Without one of the same tree, main builds its own.
            stage('Reuse') {
                steps {
                    container('push') {
                        script {
                            env.REUSED = env.BRANCH_NAME == 'main' &&
                                sh(returnStatus: true, script: 'skopeo copy "docker://${TESTED}" "docker://${TARGET}"') == 0
                        }
                    }
                }
            }
            stage('Build and test') {
                when { environment name: 'REUSED', value: 'false' }
                stages {
                    // The cache is private, so the push container moves it and BuildKit
                    // sees only a directory.
                    stage('Cache') {
                        steps {
                            container('push') {
                                script {
                                    env.CACHED = sh(returnStatus: true, script: 'skopeo copy "docker://${CACHE}" "oci:${WORKSPACE}/cache:latest"') == 0
                                }
                            }
                        }
                    }
                    stage('Dependencies') {
                        when { environment name: 'CACHED', value: 'false' }
                        steps {
                            container('buildkit') {
                                sh '''
                                    set -eu
                                    rm -rf "${WORKSPACE}/cache"
                                    buildctl-daemonless.sh build \
                                        --frontend=dockerfile.v0 \
                                        --local context="${WORKSPACE}" \
                                        --local dockerfile="${WORKSPACE}" \
                                        --opt target=deps \
                                        --export-cache "type=local,dest=${WORKSPACE}/cache,mode=max,image-manifest=true,oci-mediatypes=true,compression=zstd" \
                                        --progress=plain
                                '''
                            }
                            container('push') {
                                sh 'skopeo copy "oci:${WORKSPACE}/cache:latest" "docker://${CACHE}"'
                            }
                        }
                    }
                    stage('Build') {
                        steps {
                            container('buildkit') {
                                sh '''
                                    set -eu
                                    build() {
                                        buildctl-daemonless.sh build \
                                            --frontend=dockerfile.v0 \
                                            --local context="${WORKSPACE}" \
                                            --local dockerfile="${WORKSPACE}" \
                                            --import-cache "type=local,src=${WORKSPACE}/cache" \
                                            --progress=plain "$@"
                                    }
                                    build --opt "target=${CHECK}"''' + (project.test ? ' --output "type=local,dest=${WORKSPACE}/tests-bin"' : '') + '''
                                    build --output "type=oci,dest=${WORKSPACE}/image.tar"
                                '''
                            }
                        }
                    }
                    stage('Test') {
                        when { expression { project.test } }
                        steps {
                            container(project.test.container) {
                                sh project.test.script
                            }
                        }
                    }
                    // Only what passed the checks gets here.
                    stage('Push') {
                        steps {
                            container('push') {
                                sh '''
                                    set -eu
                                    skopeo copy "oci-archive:${WORKSPACE}/image.tar" "docker://${TARGET}"
                                    echo "pushed ${TARGET}"
                                '''
                            }
                        }
                    }
                }
            }
            // Flux deploys the image without waiting for its hourly scan, which
            // still finds it when this fails: the build is then unstable.
            stage('Flux scan') {
                when { branch 'main' }
                steps {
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
}
