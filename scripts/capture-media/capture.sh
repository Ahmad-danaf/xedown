#!/bin/bash
# Recaptures the README and docs media into docs/assets/ from the working tree.
#
# Runs real xed with this checkout's xedown on a nested X display (Xephyr +
# metacity), with a throwaway HOME, dconf, GTK settings and xedown settings
# under a temporary directory, so your desktop, your xed settings and your
# installed plugin are never touched. Needs: Xephyr, metacity, xdotool,
# dbus-run-session, ffmpeg (with x11grab), and python3 with gi and PIL.
#
# Usage: scripts/capture-media/capture.sh [OUTPUT_DIR]   (default docs/assets)
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
OUT=$(realpath -m "${1:-$REPO/docs/assets}")
WORK=$(mktemp -d)
DISP=:61
WIN_W=1200 WIN_H=720
GRAB="/usr/bin/python3 $HERE/grab.py"
HOST_DISPLAY=${DISPLAY:?run this from a desktop session}
export DISPLAY=$DISP
mkdir -p "$OUT"

stop() {
  [ -n "${SESSION:-}" ] && kill "$SESSION" 2>/dev/null || true
  pkill -f "Xephyr $DISP " 2>/dev/null || true
  for _ in $(seq 20); do [ -e "/tmp/.X${DISP#:}-lock" ] || break; sleep 0.5; done
  SESSION=
}
trap 'stop; [ -n "${KEEP:-}" ] || rm -rf "$WORK"' EXIT

# start THEME SCREEN_WxH FILE... : one isolated xed session, window at 20,20.
start() {
  local theme=$1 screen=$2; shift 2
  local root=$WORK/$theme
  rm -rf "$root"
  mkdir -p "$root"/{config/gtk-3.0,data/xed/plugins,xedown,home/Projects}
  cp -r "$REPO/plugin/xedown" "$REPO/plugin/xedown.plugin" "$root/data/xed/plugins/"
  cp -r "$HERE/doc" "$root/home/Projects/garden-monitor"
  printf '[Settings]\ngtk-theme-name=%s\ngtk-icon-theme-name=Mint-Y-Aqua\ngtk-font-name=Ubuntu 11\n' \
    "$theme" > "$root/config/gtk-3.0/settings.ini"
  local scheme=xed; [[ $theme == *Dark* ]] && scheme=oblivion
  DISPLAY=$HOST_DISPLAY Xephyr $DISP -screen "$screen" -nolisten tcp -no-host-grab >"$WORK/xephyr.log" 2>&1 &
  sleep 2
  HOME=$root/home XDG_CONFIG_HOME=$root/config XDG_DATA_HOME=$root/data \
  XEDOWN_CONFIG_DIR=$root/xedown GTK_THEME=$theme \
  dbus-run-session -- bash -c '
    gsettings set org.x.editor.plugins active-plugins "[\"xedown\"]"
    gsettings set org.x.editor.preferences.ui side-panel-visible false
    gsettings set org.x.editor.preferences.editor use-default-font false
    gsettings set org.x.editor.preferences.editor editor-font "DejaVu Sans Mono 11"
    gsettings set org.x.editor.preferences.editor scheme "$0"
    metacity --replace >/dev/null 2>&1 &
    sleep 1
    cd "$HOME/Projects/garden-monitor" && exec xed --standalone "$@"
  ' "$scheme" "$@" >"$WORK/session.log" 2>&1 &
  SESSION=$!
  local w=
  for _ in $(seq 90); do
    w=$(xdotool search --onlyvisible --class xed 2>/dev/null | tail -1 || true)
    [ -n "$w" ] && break; sleep 1
  done
  [ -n "$w" ] || { echo "xed did not appear; see $WORK/session.log" >&2; exit 1; }
  sleep 3
  xdotool windowsize "$w" $WIN_W $WIN_H windowmove "$w" 20 20 windowactivate --sync "$w"
  sleep 2
  xdotool mousemove 5000 5000
}

# click X Y : relative to the window frame's top-left corner.
click() {
  read -r x y _ < <($GRAB box "$WORK/box.png")
  xdotool mousemove $((x + $1)) $((y + $2)) click 1
  sleep 1.5
  xdotool mousemove 5000 5000
  sleep 0.3
}
shot() { $GRAB window "$OUT/$1" ${2:-}; echo "  $1"; }

SCREEN=$((WIN_W + 40))x$((WIN_H + 72))

echo "Light session"
start Mint-Y-Aqua $SCREEN garden.md build-log.md weather.md
shot preview-light.png
click 210 121                       # build-log.md tab
click 55 154                        # Outline button
shot outline.png
xdotool key Escape; sleep 0.5
click 1130 154                      # "1 broken link" chip
shot broken-links.png
xdotool key Escape; sleep 0.5
click 357 121                       # weather.md tab
shot remote-images-blocked.png 520
stop

echo "Dark session"
start Mint-Y-Dark-Aqua $SCREEN garden.md build-log.md weather.md
shot preview-dark.png
stop

echo "Demo recording"
start Mint-Y-Aqua $SCREEN garden.md
xdotool key ctrl+shift+3; sleep 2    # Split
xdotool key ctrl+i; sleep 0.5; xdotool type 12; xdotool key Return; sleep 0.3; xdotool key End
sleep 1
read -r x y w h < <($GRAB box "$WORK/box.png")
ffmpeg -loglevel error -y -f x11grab -framerate 15 -video_size ${w}x${h} -i $DISP+$x,$y \
  -c:v libx264 -crf 12 -preset veryfast -pix_fmt yuv444p "$WORK/demo.mp4" &
REC=$!
sleep 1.2
xdotool key Return; sleep 0.5; xdotool type --delay 75 "Pump tubing, 2 m"; sleep 0.7
xdotool key Return; sleep 0.5; xdotool key Tab; sleep 0.5
xdotool type --delay 75 "Check it reaches the planter"; sleep 0.9
xdotool mousemove $((x + 16)) $((y + 238)); sleep 0.6   # the word "dry"
xdotool click --repeat 2 --delay 80 1; sleep 0.4
xdotool mousemove $((x + 330)) $((y + 640)); sleep 0.4
xdotool type --delay 350 "**"; sleep 2.5
kill -INT $REC; wait $REC || true
# The frame's rounded corners would be black in a GIF: square them off in the
# title bar's colour instead.
ffmpeg -loglevel error -y -i "$WORK/demo.mp4" -vf "drawbox=x=0:y=0:w=10:h=10:color=0xebebed:t=fill,drawbox=x=iw-10:y=0:w=10:h=10:color=0xebebed:t=fill,fps=12,split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle" "$OUT/xedown-demo.gif"
echo "  xedown-demo.gif"
stop

echo "Preferences"
start Mint-Y-Aqua 1000x1500 garden.md
read -r x y _ < <($GRAB box "$WORK/box.png")
xdotool mousemove $((x + 107)) $((y + 46)) click 1; sleep 0.8   # View menu
xdotool key Up Up Return; sleep 2                               # Markdown Preview Settings
d=$(xdotool search --onlyvisible --name "Markdown Preview Settings" | tail -1)
xdotool windowsize "$d" 760 1376 windowmove "$d" 40 40; sleep 1.5
$GRAB region "$OUT/preferences.png" 40 40 760 1408; echo "  preferences.png"
stop
echo "Done: $OUT"
