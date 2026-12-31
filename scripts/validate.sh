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

schemas=(-schema-location default -schema-location 'https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json')

if [[ "${CLUSTER:-}" ]]; then
  kubeconform -ignore-filename-pattern '.*[/\\]flux-system[/\\].*' -ignore-filename-pattern kustomization.yaml "${schemas[@]}" -summary ./clusters
fi

# kubeconform skips these kinds: the catalogs publish no schema for them.
SKIP_KINDS="CustomResourceDefinition,TalosUpgrade,KubernetesUpgrade,KeycloakOIDCClient"

kustomize_config="kustomization.yaml"

if [[ "${KUSTOMIZE:-}" ]]; then
  rendered=$(mktemp -d)
  trap 'rm -rf "$rendered"' EXIT
  export rendered
  # Four builds at a time, each into a directory of the same name; xargs fails
  # when one of them fails.
  find . \( -path './.worktrees' -o -path './.claude' -o -path './.git' -o -path './tmp' \) -prune -o -type f -name "$kustomize_config" -print0 | while IFS= read -r -d $'\0' file;
    do
      # A component builds only inside the kustomizations that list it.
      if grep -q '^kind: Component$' "$file"; then continue; fi
      printf '%s\0' "${file%/"$kustomize_config"}"
  done | xargs -0 -n 1 -P 4 bash -c '
    echo "INFO - Building kustomization $1"
    mkdir -p "$rendered/$1"
    kustomize build "$1" > "$rendered/$1/build.yaml" || { echo "ERROR - $1 does not build" >&2; exit 1; }
  ' _
  # One run for all of them, so each schema is downloaded once.
  kubeconform -n 16 -skip "$SKIP_KINDS" "${schemas[@]}" -summary "$rendered"
fi
