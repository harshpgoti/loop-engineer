: << 'CMDBLOCK'
@echo off
REM Loop Engineer plugin hook launcher. cmd.exe runs this batch part; sh skips it,
REM because ":" is a no-op that swallows everything up to CMDBLOCK.
REM Usage: run-hook.cmd <name>  runs hooks\<name>.py with Python 3.
REM A hook must never fail a session, so a missing Python exits 0 and prints nothing.
if "%~1"=="" exit /b 0
python -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>nul && (
    python "%~dp0%~1.py"
    exit /b 0
)
py -3 -c "import sys" >nul 2>nul && (
    py -3 "%~dp0%~1.py"
    exit /b 0
)
exit /b 0
CMDBLOCK

# sh: run hooks/<name>.py with the first working Python 3; print nothing when there is none.
dir=$(cd "$(dirname "$0")" && pwd)
name=${1:-}
[ -n "$name" ] || exit 0
for py in python3 python; do
  if command -v "$py" >/dev/null 2>&1 && "$py" -c "import sys; sys.exit(sys.version_info < (3, 8))" >/dev/null 2>&1; then
    exec "$py" "$dir/$name.py"
  fi
done
exit 0
