#!/usr/bin/env bash
# shellcheck disable=SC2317,SC2329  # install_* are called indirectly by name
# Install pinned tools into a cacheable directory and put them on PATH. Every
# download is checked against the sha256 in the calling repository's
# tool-versions.env: NAME_SHA256 on x86_64 (GitHub's runners, the NAS),
# NAME_SHA256_ARM64 on aarch64 (the Mac mini, docs/runners.md).
#
# Usage: install-tools.sh terragrunt trivy tflint terraform-docs
#
# TOOL_VERSIONS  the versions file (default .github/tool-versions.env)
# TOOLS_DIR      where the binaries go (default ~/.cache/iac-tools/bin)
set -euo pipefail

# shellcheck disable=SC1090
source "${TOOL_VERSIONS:-.github/tool-versions.env}"

BIN=${TOOLS_DIR:-$HOME/.cache/iac-tools/bin}
mkdir -p "$BIN"

# The asset names of the machine and the checksum variable that goes with them.
case "$(uname -m)" in
  x86_64) arch=amd64 trivy_arch=64bit sum_suffix= ;;
  aarch64 | arm64) arch=arm64 trivy_arch=ARM64 sum_suffix=_ARM64 ;;
  *) echo "install-tools.sh: no assets for $(uname -m)" >&2; exit 1 ;;
esac

# sum NAME: the pinned sha256 of NAME's asset for this machine.
sum() {
  local var="${1}_SHA256${sum_suffix}"
  if [ -z "${!var:-}" ]; then
    echo "::error::$var is missing in ${TOOL_VERSIONS:-.github/tool-versions.env}: no checksum of $1 for $arch (deps.yml of bearclave/ci adds it)" >&2
    exit 1
  fi
  printf '%s' "${!var}"
}

fetch() {
  local url=$1 want=$2 out=$3
  curl -fsSL --retry 3 "$url" -o "$out"
  echo "$want  $out" | sha256sum -c - >/dev/null
}

# A cached terragrunt is checked again: the apply runs it, and a cache saved
# on main may come from the Mac mini (bearclave/ci docs/runners.md).
install_terragrunt() {
  local want; want=$(sum TERRAGRUNT)
  if [ -x "$BIN/terragrunt" ] && echo "$want  $BIN/terragrunt" | sha256sum -c - >/dev/null 2>&1; then
    return 0
  fi
  fetch "https://github.com/gruntwork-io/terragrunt/releases/download/v${TERRAGRUNT_VERSION}/terragrunt_linux_${arch}" \
        "$want" "$BIN/terragrunt"
}

install_trivy() {
  [ -x "$BIN/trivy" ] && return 0
  local want t; want=$(sum TRIVY); t=$(mktemp -d)
  fetch "https://github.com/aquasecurity/trivy/releases/download/v${TRIVY_VERSION}/trivy_${TRIVY_VERSION}_Linux-${trivy_arch}.tar.gz" \
        "$want" "$t/a.tgz"
  tar -xzf "$t/a.tgz" -C "$t" trivy && mv "$t/trivy" "$BIN/"
}

install_tflint() {
  [ -x "$BIN/tflint" ] && return 0
  local want t; want=$(sum TFLINT); t=$(mktemp -d)
  fetch "https://github.com/terraform-linters/tflint/releases/download/v${TFLINT_VERSION}/tflint_linux_${arch}.zip" \
        "$want" "$t/a.zip"
  unzip -q "$t/a.zip" -d "$t" tflint && mv "$t/tflint" "$BIN/"
}

install_terraform_docs() {
  [ -x "$BIN/terraform-docs" ] && return 0
  local want t; want=$(sum TERRAFORM_DOCS); t=$(mktemp -d)
  fetch "https://github.com/terraform-docs/terraform-docs/releases/download/v${TERRAFORM_DOCS_VERSION}/terraform-docs-v${TERRAFORM_DOCS_VERSION}-linux-${arch}.tar.gz" \
        "$want" "$t/a.tgz"
  tar -xzf "$t/a.tgz" -C "$t" terraform-docs && mv "$t/terraform-docs" "$BIN/"
}

for tool in "$@"; do
  "install_${tool//-/_}"
  chmod +x "$BIN/$tool"
  echo "$tool $("$BIN/$tool" --version 2>&1 | head -1)"
done

[ -n "${GITHUB_PATH:-}" ] && echo "$BIN" >>"$GITHUB_PATH"
exit 0
