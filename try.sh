#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [[ -z ${SLURM_JOB_ID:-} || -z ${SLURMD_NODENAME:-} ]]; then
    exec srun --partition=zen4 --nodes=1 --ntasks=1 --cpus-per-task=4 --mem=8G \
        --time=00:45:00 --job-name=nest-try "$PWD/try.sh"
fi

if ! command -v qemu-system-x86_64 >/dev/null; then
    set +u
    source /etc/profile
    module load qemu/10.1.0
    set -u
fi
for tool in python3.11 qemu-system-x86_64 qemu-img curl ssh ssh-keygen scp; do
    if ! command -v "$tool" >/dev/null; then
        printf 'Missing %s on the compute node. See README.md.\n' "$tool" >&2
        exit 1
    fi
done

mkdir -p .try
output=$(mktemp -d "$PWD/.try/run.${SLURM_JOB_ID}.XXXXXXXX")
scratch=$(mktemp -d "${SLURM_TMPDIR:-${TMPDIR:-/tmp}}/nest-try.XXXXXXXX")
cleanup() {
    shopt -s nullglob
    local logs=("$scratch"/*.log)
    if (( ${#logs[@]} )); then
        cp "${logs[@]}" "$output/" || true
    fi
    rm -rf -- "$scratch"
}
trap cleanup EXIT

printf 'Results and logs will be saved to %s\n' "$output"
python3.11 -m venv "$scratch/venv"
PIP_CACHE_DIR="$scratch/pip" "$scratch/venv/bin/python" -m pip \
    --disable-pip-version-check install --quiet 'matplotlib>=3.10,<4' 'pycdlib==1.22.0'
export MPLCONFIGDIR="$scratch/matplotlib"
export MPLBACKEND=Agg
"$scratch/venv/bin/python" -u scripts/try-local.py "$scratch" "$output"
