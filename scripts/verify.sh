#!/usr/bin/env bash
# ChatDev × ACPs-R 复核：pytest → demo → 独立 oracle check-trace → verify-ledger。
#
# 输出同时写入 evidence/verify-output.txt；任一步失败即非零退出。
# 证据里的产物路径一律为仓库相对路径（相对运行本脚本的检出），`root` 打印主检出路径，
# 因此 ticket worktree 跑出的证据不会把 `.worktrees/...` 绝对路径带进提交。
# 可选环境变量：
#   CHATDEV_PYTHON      运行 pytest / chatdev_acps 的 Python
#                       （默认 $ROOT/.venv/bin/python；worktree 回退到主检出 .venv）
#   ACPS_TESTTOOLS_DIR  zhangruiyi-felix-testtools 目录
#                       （默认 $ROOT/../zhangruiyi-felix-testtools；worktree 回退主检出同级）
#   ACPS_ORACLE_PYTHON  testtools 的 Python（默认 $ACPS_TESTTOOLS_DIR/.venv/bin/python）
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
mkdir -p "$ROOT/evidence"
OUT="$ROOT/evidence/verify-output.txt"

# git worktree 没有自己的 .venv 与 ../zhangruiyi-felix-testtools：用 common git dir
# 找到主检出，复用主检出的虚拟环境与同级 testtools。
GIT_COMMON_DIR="$(git -C "$ROOT" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)"
MAIN_ROOT=""
if [[ -n "$GIT_COMMON_DIR" ]]; then
  MAIN_ROOT="$(dirname "$GIT_COMMON_DIR")"
fi
# 主检出（证据显示用）；实际执行与产物写入相对运行本脚本的检出（ROOT）。
PROJECT_ROOT="${MAIN_ROOT:-$ROOT}"

PYTHON="${CHATDEV_PYTHON:-}"
if [[ -z "$PYTHON" ]]; then
  if [[ -x "$ROOT/.venv/bin/python" ]]; then
    PYTHON="$ROOT/.venv/bin/python"
  elif [[ -n "$MAIN_ROOT" && -x "$MAIN_ROOT/.venv/bin/python" ]]; then
    PYTHON="$MAIN_ROOT/.venv/bin/python"
  else
    PYTHON="$(command -v python3 || true)"
  fi
fi
if [[ -z "$PYTHON" || ! -x "$PYTHON" ]]; then
  echo "verify: error: no Python found (set CHATDEV_PYTHON)" >&2
  exit 2
fi

TESTTOOLS="${ACPS_TESTTOOLS_DIR:-$ROOT/../zhangruiyi-felix-testtools}"
if [[ ! -d "$TESTTOOLS/src/acps_oracle" && -n "$MAIN_ROOT" && -d "$MAIN_ROOT/../zhangruiyi-felix-testtools/src/acps_oracle" ]]; then
  TESTTOOLS="$MAIN_ROOT/../zhangruiyi-felix-testtools"
fi
if [[ ! -d "$TESTTOOLS/src/acps_oracle" ]]; then
  echo "verify: error: cannot find zhangruiyi-felix-testtools at $TESTTOOLS (set ACPS_TESTTOOLS_DIR)" >&2
  exit 2
fi
TESTTOOLS="$(cd "$TESTTOOLS" && pwd -P)"
ORACLE_PYTHON="${ACPS_ORACLE_PYTHON:-$TESTTOOLS/.venv/bin/python}"
if [[ ! -x "$ORACLE_PYTHON" ]]; then
  echo "verify: error: oracle Python not executable: $ORACLE_PYTHON (set ACPS_ORACLE_PYTHON)" >&2
  exit 2
fi

{
  echo "== ChatDev × ACPs-R verify =="
  echo "root: $PROJECT_ROOT"
  echo "paths: repo-relative (evidence/)"
  echo "python: $PYTHON"
  echo "testtools: $TESTTOOLS"
  echo "oracle python: $ORACLE_PYTHON"
  echo
  echo "== 1/4 pytest =="
  ( cd "$ROOT" && PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" -m pytest -o addopts= -q )
  echo
  echo "== 2/4 demo =="
  ( cd "$ROOT" && PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" -m chatdev_acps.cli demo --out evidence/demo )
  echo
  echo "== 3/4 oracle check-trace =="
  ( cd "$ROOT" && PYTHONPATH="$TESTTOOLS/src" "$ORACLE_PYTHON" -m acps_oracle.cli check-trace evidence/demo/conformance-cases.json --out evidence/demo/oracle-check-trace.json )
  echo
  echo "== 4/4 oracle verify-ledger =="
  ( cd "$ROOT" && PYTHONPATH="$TESTTOOLS/src" "$ORACLE_PYTHON" -m acps_oracle.cli verify-ledger evidence/demo/audit-ledger.jsonl --out evidence/demo/oracle-verify-ledger.json )
  echo
  echo "verify: PASS"
} 2>&1 | tee "$OUT"

exit "${PIPESTATUS[0]}"
