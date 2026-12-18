#!/usr/bin/env bash
set -euo pipefail
# terraform for terragrunt in the apply job (TG_TF_PATH): apply and destroy through a saved plan that deletes only when DESTROY_ALLOWED=true.

real=${TF_REAL:?TF_REAL: the path of terraform}
cmd=${1:-}
case "$cmd" in
  apply | destroy) shift ;;
  *) exec "$real" "$@" ;;
esac

plan_args=(-input=false)
apply_args=(-input=false)
[ "$cmd" = destroy ] && plan_args+=(-destroy)
for a in "$@"; do
  case "$a" in
    -auto-approve | -auto-approve=* | -input=*) ;;
    -lock=* | -lock-timeout=* | -parallelism=* | -no-color | -compact-warnings)
      plan_args+=("$a")
      apply_args+=("$a")
      ;;
    -*) plan_args+=("$a") ;;
    *)
      echo "apply-guard: unexpected argument '$a' to terraform $cmd" >&2
      exit 2
      ;;
  esac
done

dir=$(mktemp -d "${TMPDIR:-/tmp}/apply-guard.XXXXXX")
trap 'rm -rf "$dir"' EXIT
# The plan's own output stays out of the apply log, whose check warnings the
# verification reads: only its summary line shows.
if ! "$real" plan "${plan_args[@]}" -out="$dir/plan" >"$dir/plan.txt" 2>&1; then
  cat "$dir/plan.txt" >&2
  exit 1
fi
grep -E '^(Plan:|No changes\.)' "$dir/plan.txt" || true
"$real" show -json "$dir/plan" >"$dir/plan.json"
deletes=$(plan-deletes.py <"$dir/plan.json")
if [ -n "$deletes" ] && [ "${DESTROY_ALLOWED:-}" != true ]; then
  echo "::error title=Destroy not approved::$PWD: the apply would delete or replace $(tr '\n' ' ' <<<"$deletes")- not approved (the destroy job, or a manual run with allow-destroy)." >&2
  exit 1
fi
# Not exec: the trap removes the saved plan, which holds every sensitive value.
"$real" apply "${apply_args[@]}" "$dir/plan"
