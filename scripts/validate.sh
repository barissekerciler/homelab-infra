#!/usr/bin/env bash
set -Eeuo pipefail

COUNT=$#

while test $# -gt 0; do
  case "$1" in
    -h|--help)
      echo "options:"
      echo "-h, --help                show brief help"
      echo "--cluster                 validate Flux cluster definitions"
      echo "--kustomize               validate kustomize overlays"
      exit 0
      ;;
    --cluster)
      CLUSTER=true
      shift
      ;;
    --kustomize)
      KUSTOMIZE=true
      shift
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

if [ $COUNT -eq 0 ]; then
    CLUSTER=true
    KUSTOMIZE=true
fi

if [[ "${CLUSTER:-}" ]]; then
  kubeconform -ignore-filename-pattern '.*[/\\]flux-system[/\\].*' -ignore-filename-pattern kustomization.yaml -schema-location default -schema-location 'https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json' -summary ./clusters
fi

# kubeconform skips these kinds: the catalogs publish no schema for them.
SKIP_KINDS="CustomResourceDefinition,TalosUpgrade,KubernetesUpgrade,KeycloakOIDCClient"

kustomize_config="kustomization.yaml"

if [[ "${KUSTOMIZE:-}" ]]; then
  find . \( -path './.worktrees' -o -path './.claude' -o -path './.git' -o -path './tmp' \) -prune -o -type f -name "$kustomize_config" -print0 | while IFS= read -r -d $'\0' file;
    do
      # A component builds only inside the kustomizations that list it.
      if grep -q '^kind: Component$' "$file"; then continue; fi
      echo "INFO - Validating kustomization ${file/%$kustomize_config}"
      kustomize build "${file/%$kustomize_config}" | \
        kubeconform -skip "$SKIP_KINDS" -schema-location default -schema-location 'https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json' -summary
  done
fi
