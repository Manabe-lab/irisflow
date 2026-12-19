#!/bin/sh
# The executable of Irisflow.app: starts the server in the background and opens the browser.
# If IrisFlow is already running, only the browser opens. The server stops by itself 10 minutes after the
# last IrisFlow page in the browser was closed; what was open is then saved (the workspace's own automatic
# save, or ~/Irisflow/workspaces/closed_<time>.autosave.cwb). Messages go to ~/Library/Logs/Irisflow.log.
RES="$(cd "$(dirname "$0")/../Resources" && pwd)"
LOG="$HOME/Library/Logs/Irisflow.log"
mkdir -p "$HOME/Library/Logs"
export PYTHONNOUSERSITE=1
export PYTHONPATH="$RES/app"
export CYTOWB_IDLE_EXIT=600
export CYTOWB_RSCRIPT=none
cd "$RES/app" || exit 1
{ echo; echo "=== $(date) IrisFlow starting"; } >> "$LOG"
nohup "$RES/python/bin/python3" -m cytowb.app --app >> "$LOG" 2>&1 &
PID=$!
sleep 15
if ! kill -0 "$PID" 2>/dev/null && ! tail -5 "$LOG" | grep -q "already running"; then
  osascript -e 'display alert "IrisFlow could not start." message "See ~/Library/Logs/Irisflow.log / IrisFlow を起動できませんでした。ログを確認してください。" as critical' >/dev/null 2>&1
fi
exit 0
