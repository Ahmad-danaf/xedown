#!/usr/bin/env bash
# Verifies that xed shuts down cleanly after each lifecycle scenario.
#
# scripts/run-integration-tests.sh runs one long sequence, so it can only
# ever observe one shutdown -- and since that sequence disables the plugin
# near the end, the shutdown it observes is one where xedown is no longer
# active. This script covers the shutdown paths that leaves out: each
# scenario gets its own xed launch, is left in its own end state, and is
# then closed the way a user closes a window (a real window-manager close
# request, never a signal, so xed runs its normal shutdown and plugin-unload
# path). Every scenario's stderr is checked independently.
#
# Usage:
#   scripts/run-shutdown-tests.sh                 # all scenarios
#   scripts/run-shutdown-tests.sh close-tab       # one or more by name
#   XEDOWN_CONTROL=1 scripts/run-shutdown-tests.sh move-tab
#       ^ runs WITHOUT xedown installed at all, to establish whether a given
#         message comes from xed itself. This is the evidence the single
#         allowlisted assertion below depends on; re-run it whenever that
#         allowlist is questioned. xedown is reinstalled from the working
#         tree on the way out either way, so this never leaves the editor
#         configured to load a plugin that is no longer on disk.
#
#   XEDOWN_INSTALL_FROM_ARCHIVE=dist/xedown-1.1.0.tar.gz scripts/run-shutdown-tests.sh
#       ^ installs the release archive instead of the working tree, so the
#         thing being tested is the artifact users download. Build it with
#         scripts/build-release.sh first. The archive is staged and
#         validated in a scratch directory before anything already
#         installed is touched, so a mistyped path (the path embeds a
#         version number) cannot destroy a working install.
#
# Other knobs, all for investigating a failure rather than everyday use:
#   XEDOWN_KEEP_LOGS=1              keep each scenario's xed.log on success
#   XEDOWN_SHUTDOWN_GRACE_SECONDS=N how long a window may take to close (15)
#   XEDOWN_CLOSE_RESEND_SECONDS=N   how often to re-send the close request
#                                   (3; 0 sends it exactly once)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLUGIN_DIR="$HOME/.local/share/xed/plugins"
WORKDIR="$(mktemp -d)"
STAGE="$(mktemp -d)"
SAVED_PLUGINS=""
XED_PID=""
CONTROL="${XEDOWN_CONTROL:-0}"

READY_TIMEOUT_SECONDS=90
SHUTDOWN_GRACE_SECONDS="${XEDOWN_SHUTDOWN_GRACE_SECONDS:-15}"
# How often to re-send the window-close request while waiting; 0 sends it
# exactly once (see the comment at the send site).
RESEND_TICKS=$(( ${XEDOWN_CLOSE_RESEND_SECONDS:-3} * 2 ))

ALL_SCENARIOS=(
  close-tab
  close-many-tabs
  multi-window
  move-tab
  disable-plugin
  preview-active
  split-active
  settings-window
  settings-configurable
  close-with-fetches-in-flight
  re-enable
  restart
  cycle
)

if [ "$#" -gt 0 ]; then
  SCENARIOS=("$@")
else
  SCENARIOS=("${ALL_SCENARIOS[@]}")
fi

# The one and only allowlisted message. Anchored end to end on purpose: it
# matches a whole log line and nothing else, so it cannot swallow a second
# warning printed on the same line, a different assertion inside the same
# gtk_action_group_get_action call, or the same assertion raised at a
# different log level. A confirmed xed 3.8.9 core bug -- reproduced with
# xedown not installed at all, which is what XEDOWN_CONTROL=1 above exists
# to re-demonstrate on demand. Do not widen this pattern. If a new message
# appears, it is a release blocker until proven otherwise by a control run.
KNOWN_XED_CORE_ASSERTION="^\(xed:[0-9]+\): Gtk-CRITICAL \*\*: [0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}: gtk_action_group_get_action: assertion 'GTK_IS_ACTION_GROUP \(action_group\)' failed$"

# Anything matching this is a release blocker unless it is the line above.
BAD_PATTERN='(CRITICAL \*\*|WARNING \*\*|ERROR \*\*|Traceback \(most recent|Segmentation fault|\*\*\* stack smashing|core dumped)'

if [ -z "${DISPLAY:-}" ] && [ -z "${WAYLAND_DISPLAY:-}" ]; then
  echo "No display available. These tests need a running desktop session." >&2
  exit 1
fi

if pgrep -x xed >/dev/null 2>&1; then
  echo "xed is already running. Close it first — the harness drives its own instance." >&2
  exit 1
fi

if ! command -v wmctrl >/dev/null 2>&1; then
  echo "wmctrl is required: it is how this harness asks xed to close the way a" >&2
  echo "user does. Without it no shutdown output can be captured at all." >&2
  exit 1
fi

# Does $1 hold exactly a usable xedown/xedown.plugin pair and nothing else at
# its top level? Used to gate the install below, and again by cleanup() to
# decide whether the staging directory it already validated is still safe to
# fall back to -- so cleanup() never has to re-extract (and re-trust) an
# archive on its own. Kept byte-for-byte identical to the copy in
# run-integration-tests.sh; the two scripts are meant to stay in step here.
plugin_staged_ok() {
  local dir="$1"
  [ -f "$dir/xedown.plugin" ] && [ -d "$dir/xedown" ] || return 1
  local unexpected
  unexpected="$(find "$dir" -mindepth 1 -maxdepth 1 -not -name 'xedown' -not -name 'xedown.plugin')"
  [ -z "$unexpected" ]
}

# Total RSS in KB and process count for xed and every descendant. WebKit
# runs its Web and Network processes as children, so a reading taken
# inside the Python process cannot see the memory that matters most.
# Report-only: no threshold, nothing here ever sets STATUS.
sample_tree() {
  local root="$1"
  local pids
  # `-T` hides threads, and it is load bearing. `pstree -p` renders a
  # thread as `{name}(tid)`, so the id pattern below collects every TID as
  # well as every PID -- and /proc/<tid>/status exists and reports the
  # WHOLE PROCESS's VmRSS, so the sum came out as (process RSS x thread
  # count) rather than the tree's memory. Measured on this machine:
  # `pstree -p 1` yields 558 id-like entries against `pstree -pT 1`'s 136,
  # and xed with WebKit's Web and Network processes is far more threaded
  # than init's tree. Section 6.3 of the lifecycle design and its success
  # criterion #5 are entirely this number, so an inflated one is worse
  # than none.
  #
  # `|| true` on both command substitutions below: this whole function runs
  # under this script's own `set -euo pipefail`, and either one -- pstree
  # finding nothing (the root already gone), or a child's /proc entry
  # vanishing between the listing and the read -- exits non-zero. Without
  # the guard that would abort the entire harness run over a report-only
  # measurement, exactly the kind of failure this is not supposed to cause.
  pids="$(pstree -pT "$root" 2>/dev/null | grep -oP '\(\K[0-9]+' | tr '\n' ' ')" || true
  [ -n "$pids" ] || pids="$root"
  local total=0 count=0
  for pid in $pids; do
    local rss
    rss="$(awk '/^VmRSS:/ {print $2}' "/proc/$pid/status" 2>/dev/null)" || true
    [ -n "$rss" ] || continue
    total=$((total + rss))
    count=$((count + 1))
  done
  echo "$count $total"
}

cleanup() {
  # This trap must run to completion no matter what fails inside it. Under
  # this script's own `set -e`, a single failing command in here would
  # silently skip everything after it, including the XED_PID kill check and
  # (worse) the gsettings restore. Disabling errexit for the rest of this
  # function is the fix -- every step below already reports its own failure
  # instead of relying on `set -e` to stop the script, the same `set +e`
  # idiom this file already uses around `wait "$XED_PID"` in run_scenario()
  # for the identical reason.
  set +e
  local restore_failed=0
  if [ -n "$SAVED_PLUGINS" ]; then
    gsettings set org.x.editor.plugins active-plugins "$SAVED_PLUGINS"
    local current
    current="$(gsettings get org.x.editor.plugins active-plugins)"
    if [ "$current" != "$SAVED_PLUGINS" ]; then
      echo "FAILED TO RESTORE org.x.editor.plugins active-plugins:" >&2
      echo "  wanted: $SAVED_PLUGINS" >&2
      echo "  got:    $current" >&2
      restore_failed=1
    fi
  fi
  rm -rf "$PLUGIN_DIR/xedown_shutdown_probe" \
         "$PLUGIN_DIR/xedown_shutdown_probe.plugin" \
         "$PLUGIN_DIR/leakcheck"

  # A control run deliberately uninstalls xedown for its scenarios. Put it
  # back unconditionally: active-plugins still lists xedown (it is restored
  # just above), so leaving the directory missing would hand back an editor
  # configured to load a plugin that is no longer on disk.
  #
  # Restore whichever copy was being tested -- but never at the cost of
  # deleting a working install to make room for nothing. Preference order:
  #   1. The copy this run already staged and validated in $STAGE (covers a
  #      normal run, a control run's own reinstall, and one interrupted
  #      after validation but before/during the copy into $PLUGIN_DIR).
  #   2. The working tree, if $STAGE never held a valid copy -- e.g.
  #      XEDOWN_INSTALL_FROM_ARCHIVE named a missing file, a corrupt
  #      archive, or one with unexpected entries, so the run never got past
  #      validation. Getting the release-archive case wrong is worse than it
  #      looks: the release checklist has you install the archive, run this
  #      harness, and then work through 24 manual rows by hand -- but a
  #      run that never validated the archive has nothing safe to restore
  #      from except the working tree anyway.
  #   3. Neither: touch nothing. Deleting an install we cannot replace is
  #      strictly worse than leaving whatever is there.
  # Every branch confirms its source is good BEFORE removing the live copy,
  # never the other way round.
  if plugin_staged_ok "$STAGE"; then
    rm -rf "$PLUGIN_DIR/xedown" "$PLUGIN_DIR/xedown.plugin"
    cp -r "$STAGE/xedown" "$STAGE/xedown.plugin" "$PLUGIN_DIR/"
  elif [ -d "$ROOT/plugin/xedown" ] && [ -f "$ROOT/plugin/xedown.plugin" ]; then
    rm -rf "$PLUGIN_DIR/xedown" "$PLUGIN_DIR/xedown.plugin"
    cp -r "$ROOT/plugin/xedown" "$ROOT/plugin/xedown.plugin" "$PLUGIN_DIR/"
  else
    echo "WARNING: no valid staged copy and no working-tree copy to fall" >&2
    echo "  back to; leaving whatever is currently installed at" >&2
    echo "  $PLUGIN_DIR/xedown untouched." >&2
  fi
  rm -rf "$STAGE"

  if [ -n "$XED_PID" ] && kill -0 "$XED_PID" 2>/dev/null; then
    echo "xed (pid $XED_PID) is still running at exit; killing it." >&2
    kill -KILL "$XED_PID" 2>/dev/null || true
  fi
  if [ "$restore_failed" -ne 0 ]; then
    exit 1
  fi
}
trap cleanup EXIT

mkdir -p "$PLUGIN_DIR"
# Always re-copy: an edited working tree with a stale installed copy silently
# tests the wrong code, which has bitten this project before.
if [ "$CONTROL" = "1" ]; then
  echo "### CONTROL RUN: xedown is NOT installed for these scenarios ###"
  rm -rf "$PLUGIN_DIR/xedown" "$PLUGIN_DIR/xedown.plugin"
else
  if [ -n "${XEDOWN_INSTALL_FROM_ARCHIVE:-}" ]; then
    # Test the artifact users actually download, not the working tree it was
    # built from. The two are supposed to be identical; this is how you find
    # out when they are not.
    if [ ! -f "$XEDOWN_INSTALL_FROM_ARCHIVE" ]; then
      echo "No such archive: $XEDOWN_INSTALL_FROM_ARCHIVE" >&2
      exit 1
    fi
    echo "### Staging release archive: $XEDOWN_INSTALL_FROM_ARCHIVE ###"
    if ! tar -xzf "$XEDOWN_INSTALL_FROM_ARCHIVE" -C "$STAGE"; then
      echo "That file is not a valid gzipped tar archive: $XEDOWN_INSTALL_FROM_ARCHIVE" >&2
      exit 1
    fi
  else
    cp -r "$ROOT/plugin/xedown" "$ROOT/plugin/xedown.plugin" "$STAGE/"
  fi

  # Validate the staged copy before touching the live plugin directory at
  # all -- same stage/validate/commit shape as scripts/build-release.sh. A
  # mistyped archive path, one that isn't a valid archive at all, or one
  # that doesn't unpack into a usable plugin, must never take down whatever
  # is already installed there; the checks below run entirely against
  # $STAGE, so nothing under $PLUGIN_DIR is touched until they pass.
  # plugin_staged_ok() is the same check cleanup() uses above to decide
  # whether this staged copy is still safe to fall back to.
  if [ ! -f "$STAGE/xedown.plugin" ] || [ ! -d "$STAGE/xedown" ]; then
    echo "That archive did not unpack into a usable plugin." >&2
    exit 1
  fi
  # Nothing but the plugin itself should land in a user's plugins directory
  # -- catches a malformed archive that also drops something else at its
  # root alongside the two entries expected.
  UNEXPECTED="$(find "$STAGE" -mindepth 1 -maxdepth 1 -not -name 'xedown' -not -name 'xedown.plugin')"
  if [ -n "$UNEXPECTED" ]; then
    echo "Refusing to install: unexpected entries alongside the plugin:" >&2
    printf '%s\n' "$UNEXPECTED" | sed 's/^/  /' >&2
    exit 1
  fi

  if [ -n "${XEDOWN_INSTALL_FROM_ARCHIVE:-}" ]; then
    echo "### Installing from release archive: $XEDOWN_INSTALL_FROM_ARCHIVE ###"
  fi
  rm -rf "$PLUGIN_DIR/xedown" "$PLUGIN_DIR/xedown.plugin"
  cp -r "$STAGE/xedown" "$STAGE/xedown.plugin" "$PLUGIN_DIR/"
fi
rm -rf "$PLUGIN_DIR/xedown_shutdown_probe" "$PLUGIN_DIR/xedown_shutdown_probe.plugin" \
       "$PLUGIN_DIR/leakcheck"
cp -r "$ROOT/tests/integration/xedown_shutdown_probe" \
      "$ROOT/tests/integration/xedown_shutdown_probe.plugin" "$PLUGIN_DIR/"
# The probe imports `leakcheck` at module level (before xedown), and it is
# copied into $PLUGIN_DIR alongside the probe rather than shipped inside it,
# for the same reason the probe itself lives outside plugin/: it is loaded
# from here, not from the repo -- see cleanup() above for the matching
# removal on exit.
cp -r "$ROOT/tests/integration/leakcheck" "$PLUGIN_DIR/"

SAVED_PLUGINS="$(gsettings get org.x.editor.plugins active-plugins)"

STATUS=0
declare -a SUMMARY=()

# `kill -0` alone is not "is it still running": a child that has crashed stays
# a zombie until it is reaped, and kill -0 keeps succeeding for it. That made
# a real SIGSEGV present itself as "the window never closed", which is a very
# different bug report from "xed died". Check the process state too.
xed_alive() {
  [ -n "${XED_PID:-}" ] || return 1
  kill -0 "$XED_PID" 2>/dev/null || return 1
  local state
  # Strip through the last ')' first: /proc/PID/stat's comm field is
  # parenthesised and may itself contain spaces.
  state="$(sed 's/.*) //' "/proc/$XED_PID/stat" 2>/dev/null | awk '{print $1}')"
  [ "$state" != "Z" ]
}

# Polls $2 (a report file) for a line matching the extended regex $1, up to
# $3 seconds, the same way the main wait loop in run_scenario() already
# polls for READY/FAILED -- reused here so a scenario can signal a point
# partway through its own step sequence, not just its terminal state.
# Returns failure early, without waiting out the rest of the timeout, if
# the probe has already reached ITS OWN terminal state (READY/FAILED)
# without ever writing the marker -- e.g. a crash before the scenario got
# that far -- since the marker will then never come.
wait_for_marker() {
  local pattern="$1" report="$2" timeout_s="$3"
  local i
  for ((i = 0; i < timeout_s * 2; i++)); do
    if [ -f "$report" ]; then
      if grep -qE "$pattern" "$report"; then
        return 0
      fi
      if grep -qE '^(READY|FAILED)' "$report"; then
        return 1
      fi
    fi
    if ! xed_alive; then
      return 1
    fi
    sleep 0.5
  done
  return 1
}

run_scenario() {
  local scenario="$1"
  local phase="${2:-}"
  local label="${scenario}${phase:+-$phase}"
  local dir="$WORKDIR/$scenario"
  local report="$dir/report${phase:+-$phase}.txt"
  local log="$dir/xed${phase:+-$phase}.log"
  local sample="$dir/main.md"

  mkdir -p "$dir"
  # Same content every call -- restart's two launches share this $dir, and
  # this must stay idempotent so the second launch does not overwrite
  # anything the first one left for it to find.
  printf '# %s\n\nOpening document for the %s scenario.\n' "$scenario" "$scenario" > "$sample"

  if [ "$CONTROL" = "1" ]; then
    gsettings set org.x.editor.plugins active-plugins "['xedown_shutdown_probe']"
  else
    gsettings set org.x.editor.plugins active-plugins "['xedown', 'xedown_shutdown_probe']"
  fi

  echo
  echo "=============================================================="
  echo "SCENARIO: $label"
  echo "=============================================================="

  XEDOWN_SHUTDOWN_SCENARIO="$scenario" \
  XEDOWN_SHUTDOWN_REPORT="$report" \
  XEDOWN_SHUTDOWN_TMPDIR="$dir" \
  XEDOWN_SHUTDOWN_CONTROL="$([ "$CONTROL" = "1" ] && echo 1 || echo 0)" \
  XEDOWN_SHUTDOWN_PHASE="$phase" \
  XEDOWN_CONFIG_DIR="$dir/config" \
    xed --new-window "$sample" > "$log" 2>&1 &
  XED_PID=$!

  # `cycle`'s own assertions are made by the probe; this is the check that
  # can only be made from outside, on the process tree -- WebKit's Web and
  # Network processes are children of xed, invisible to a reading taken
  # inside the Python process. Report-only: generous by construction, since
  # there is no threshold at all here, just the numbers and their delta.
  # `pstree` is optional -- `wmctrl` is this harness's one hard dependency
  # already, and this measurement is not worth adding a second.
  #
  # The baseline has to be taken from HERE, before the big READY/FAILED
  # wait loop below -- not after it. `cycle`'s own terminal READY, like
  # every other scenario's, only appears once its WHOLE step sequence
  # (all twenty open/close cycles, plus the closing assertions) is over;
  # gating the baseline on it would take that reading AFTER the churn, not
  # before, and measure a few hundred ms of idle time rather than the
  # churn itself. `cycle` writes a `cycle-churn-starting` marker as the
  # very first thing it does instead, specifically so this can poll for
  # that moment -- reusing the same poll-the-report-file pattern the big
  # wait loop already uses, rather than inventing a fixed sleep.
  local cycle_pstree_ok=0
  local cycle_count_before=0 cycle_rss_before=0
  if [ "$scenario" = "cycle" ]; then
    if command -v pstree >/dev/null 2>&1; then
      # A third of the main timeout, not the whole thing: if this scenario
      # is going to fail outright, the big wait loop below still applies
      # its own full timeout, and there is no reason for a doomed run to
      # pay for both in full.
      if wait_for_marker '^PASS cycle-churn-starting' "$report" \
           "$((READY_TIMEOUT_SECONDS / 3))"; then
        cycle_pstree_ok=1
        read -r cycle_count_before cycle_rss_before < <(sample_tree "$XED_PID")
        echo "CYCLE MEMORY: baseline ${cycle_count_before} processes, ${cycle_rss_before} KB RSS"
      else
        echo "NOTE [$label]: cycle-churn-starting marker never appeared;" \
             "skipping baseline sample." >&2
      fi
    else
      echo "NOTE [$label]: pstree not found; skipping process-tree memory sampling." >&2
    fi
  fi

  local ready=0
  for ((i = 0; i < READY_TIMEOUT_SECONDS * 2; i++)); do
    if [ -f "$report" ] && grep -qE '^(READY|FAILED)' "$report"; then
      ready=1
      break
    fi
    if ! xed_alive; then
      echo "xed exited on its own before the scenario was set up." >&2
      break
    fi
    sleep 0.5
  done

  if [ "$ready" -eq 0 ]; then
    echo "FAIL [$label]: setup did not complete within ${READY_TIMEOUT_SECONDS}s." >&2
    STATUS=1
  fi

  if [ -f "$report" ]; then
    cat "$report"
  fi

  # Close every window this process owns, one at a time, waiting for each --
  # the way a user closes windows, and the only way xed's own shutdown and
  # plugin-unload output gets produced at all.
  local shutdown_captured=0
  if xed_alive; then
    if [ "$cycle_pstree_ok" -eq 1 ]; then
      # By this point the big wait loop above already confirmed the
      # terminal READY/FAILED line, which done() only writes after this
      # marker -- so this should already be true. Polled anyway, briefly,
      # rather than assumed outright, and skipped gracefully if it somehow
      # isn't (an earlier crash-in-step, say, that still left the process
      # alive long enough for xed_alive above to be true).
      if wait_for_marker '^PASS cycle-churn-finished' "$report" 5; then
        local cycle_count_after cycle_rss_after
        read -r cycle_count_after cycle_rss_after < <(sample_tree "$XED_PID")
        echo "CYCLE MEMORY: after churn ${cycle_count_after} processes, ${cycle_rss_after} KB RSS" \
             "(delta $((cycle_rss_after - cycle_rss_before)) KB)"
      else
        echo "NOTE [$label]: cycle-churn-finished marker missing;" \
             "skipping after-churn sample." >&2
      fi
    fi
    echo "--> closing window(s) gracefully"
    while :; do
      local ids win remaining closed
      ids="$(wmctrl -lp 2>/dev/null | awk -v pid="$XED_PID" '$3 == pid {print $1}')"
      [ -n "$ids" ] || break
      win="$(echo "$ids" | head -n1)"
      closed=0
      for ((i = 0; i < SHUTDOWN_GRACE_SECONDS * 2; i++)); do
        # Re-send periodically rather than once. A single _NET_CLOSE_WINDOW
        # that lands while the window is still settling is simply dropped,
        # and waiting on a request nobody is going to answer looks exactly
        # like a hang in the application. A user clicks the close button
        # again; this is the same thing. A window that keeps ignoring
        # repeated requests really is stuck, which is what the failure
        # below means.
        #
        # XEDOWN_CLOSE_RESEND_SECONDS=0 restores the old send-once
        # behaviour. That exists so this can be A/B tested against a
        # control run: masking a genuine shutdown hang behind a retry would
        # be far worse than the flake it was introduced to remove.
        if ((i == 0 || (RESEND_TICKS > 0 && i % RESEND_TICKS == 0))); then
          wmctrl -ic "$win" || true
        fi
        remaining="$(wmctrl -lp 2>/dev/null | awk -v pid="$XED_PID" -v w="$win" '$1 == w && $3 == pid')"
        if [ -z "$remaining" ] || ! xed_alive; then
          closed=1
          break
        fi
        sleep 0.5
      done
      if [ "$closed" -eq 0 ]; then
        echo "FAIL [$label]: window $win did not close within ${SHUTDOWN_GRACE_SECONDS}s." >&2
        echo "    windows still owned by pid $XED_PID:" >&2
        wmctrl -lp 2>/dev/null | awk -v pid="$XED_PID" '$3 == pid' | sed 's/^/      /' >&2
        echo "    process state:" >&2
        ps -o pid,stat,wchan:20,etime,comm -p "$XED_PID" 2>/dev/null | sed 's/^/      /' >&2
        STATUS=1
        break
      fi
    done
    for ((i = 0; i < SHUTDOWN_GRACE_SECONDS * 2; i++)); do
      if ! xed_alive; then
        shutdown_captured=1
        break
      fi
      sleep 0.5
    done
  else
    shutdown_captured=1
  fi

  local we_killed=0
  local dead_pid="$XED_PID"
  if xed_alive; then
    echo "FAIL [$label]: xed did not exit after every window was closed; killing." >&2
    kill -KILL "$XED_PID" 2>/dev/null || true
    we_killed=1
    STATUS=1
  fi

  # Reap it and keep the status. A crash reports as 128+signal, and it must
  # be named as a crash: the segfault notice bash prints goes to this
  # script's stderr, never into xed's own log, so BAD_PATTERN below cannot
  # see it. Without this, xed dying on SIGSEGV was only caught indirectly,
  # by the shutdown-not-captured check, and reported as if the window had
  # merely refused to close.
  set +e
  wait "$XED_PID" 2>/dev/null
  local wait_status=$?
  set -e
  XED_PID=""

  # --- the actual check -------------------------------------------------
  local scenario_status="clean"

  # Two ways to learn xed crashed, and both are needed. The exit status is
  # the direct one -- except when the crash is slow: dumping a 10 MB core
  # keeps the process running and un-reaped for long enough that the close
  # wait times out first, this script kills it, and the crash then hides
  # behind our own SIGKILL. That case looked exactly like a hang until the
  # core dumps were checked, so ask for them explicitly rather than
  # inferring. A missing coredumpctl just means the second route is
  # unavailable; it never turns a failure into a pass.
  local signal_number=0
  if [ "$we_killed" -eq 0 ] && [ "$wait_status" -gt 128 ]; then
    signal_number=$((wait_status - 128))
  elif [ "$we_killed" -eq 1 ] && command -v coredumpctl >/dev/null 2>&1; then
    # Poll rather than ask once. systemd-coredump compresses the image
    # before registering it, which for a 10 MB xed core takes long enough
    # that an immediate lookup reliably misses and the crash gets filed as
    # a hang -- the exact misdiagnosis this block exists to prevent.
    for ((i = 0; i < 15; i++)); do
      if coredumpctl list "$dead_pid" >/dev/null 2>&1; then
        signal_number=11
        echo "    (a core dump exists for pid $dead_pid: this was a crash, not a hang)" >&2
        break
      fi
      sleep 1
    done
  fi

  if [ "$signal_number" -ne 0 ]; then
    echo "FAIL [$label]: xed died on signal $signal_number." >&2
    echo "    Before assuming either way, get the stack:" >&2
    echo "      coredumpctl info $dead_pid" >&2
    echo "    A stack with no xedown, Python or libpeas frames is xed's own bug;" >&2
    echo "    confirm with XEDOWN_CONTROL=1 $0 $scenario, which runs the same" >&2
    echo "    scenario with xedown not installed at all." >&2
    STATUS=1
    scenario_status="CRASHED (signal $signal_number)"
  fi

  # Order matters: a scenario whose shutdown was never observed has NOT been
  # shown to shut down cleanly, and must not be summarised as if it had. An
  # empty log is the expected reading of a killed process, so "no warnings
  # found" here means nothing at all.
  if [ "$shutdown_captured" -eq 0 ]; then
    echo "FAIL [$label]: shutdown output was not captured; nothing below is trustworthy." >&2
    STATUS=1
    # "it crashed" is the more specific diagnosis and outranks "we could not
    # watch it finish", which is merely the consequence.
    if [ "$scenario_status" = "clean" ]; then
      scenario_status="NOT OBSERVED"
    fi
  fi

  if [ ! -f "$report" ] || ! grep -q '^READY' "$report"; then
    echo "FAIL [$label]: the probe did not report READY." >&2
    STATUS=1
    if [ "$scenario_status" = "clean" ] || [ "$scenario_status" = "NOT OBSERVED" ]; then
      scenario_status="setup-failed"
    fi
  fi

  local matches unexpected
  matches="$(grep -E "$BAD_PATTERN" "$log" || true)"
  unexpected="$(printf '%s\n' "$matches" | grep -Ev "$KNOWN_XED_CORE_ASSERTION" | grep -Ev '^$' || true)"

  if [ -n "$unexpected" ]; then
    echo "FAIL [$label]: xed's log contains output that blocks the release:" >&2
    printf '%s\n' "$unexpected" | sed 's/^/    /' >&2
    echo "    (full log: $log)" >&2
    STATUS=1
    scenario_status="BLOCKER"
  elif [ -n "$matches" ]; then
    echo "NOTE [$label]: only the known xed-core assertion appeared:" >&2
    printf '%s\n' "$matches" | sed 's/^/    /' >&2
    if [ "$scenario_status" = "clean" ]; then
      scenario_status="clean (known xed assertion)"
    fi
  elif [ "$scenario_status" = "clean" ]; then
    echo "OK [$label]: no warnings, criticals, tracebacks or crashes."
  fi

  SUMMARY+=("$(printf '%-18s %s' "$label" "$scenario_status")")
}

for scenario in "${SCENARIOS[@]}"; do
  if [ "$scenario" = "restart" ]; then
    # Two launches against the same $dir (run_scenario's own report/log
    # naming keeps their output separate) -- $dir/config is what carries
    # the mode store and settings from phase 1 into phase 2, which is the
    # whole point of this scenario.
    run_scenario restart 1
    run_scenario restart 2
  else
    run_scenario "$scenario"
  fi
done

echo
echo "=============================================================="
echo "SUMMARY$([ "$CONTROL" = "1" ] && echo "  (CONTROL RUN — xedown not installed)")"
echo "=============================================================="
for line in "${SUMMARY[@]}"; do
  echo "  $line"
done
echo

if [ "$STATUS" -ne 0 ]; then
  echo "Shutdown tests FAILED. Logs kept under: $WORKDIR" >&2
  exit 1
fi

if [ "${XEDOWN_KEEP_LOGS:-0}" = "1" ]; then
  echo "Logs kept under: $WORKDIR"
  exit 0
fi

rm -rf "$WORKDIR"
echo "Shutdown tests passed."
