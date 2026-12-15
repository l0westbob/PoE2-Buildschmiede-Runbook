#!/bin/sh
# Buildschmiede Runbook for macOS.
#
# Start:   double-click in the Finder (opens a Terminal window), or
#          sh Buildschmiede-Runbook-starten.command      (works even without the executable flag)
# Option:  POE2_SCALE=1.25 sh Buildschmiede-Runbook-starten.command   (larger HUD)
#
# The Runbook keeps running when this starter ends: the Terminal window can be closed.
# Errors appear in the terminal, without one as a dialog, and in app/userdata/start.log.

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

# Release: app/ next to this starter. Working copy: Mac/ next to app/.
app="$here/app"
[ -f "$app/poe2_standalone_overlay.py" ] || app="$here/../app"

# Archives unpacked by other tools lose the executable flag: restore it quietly.
chmod +x "$here"/*.command 2>/dev/null

say() {
    printf '%s\n' "$1" >&2
    [ -t 2 ] || osascript -e 'on run argv' \
        -e 'display alert "Buildschmiede Runbook" message (item 1 of argv) as critical' \
        -e 'end run' "$1" >/dev/null 2>&1
}

if [ ! -f "$app/poe2_standalone_overlay.py" ]; then
    say "Der Ordner \"app\" fehlt neben dem Starter.
Das Archiv vollständig in einen eigenen Ordner entpacken und den Starter dort ausführen."
    exit 1
fi

usable() {
    path=$(command -v "$1" 2>/dev/null) || return 1
    # Without Apple's developer tools /usr/bin/python3 only opens their installer dialog.
    if [ "$path" = /usr/bin/python3 ] && ! xcode-select -p >/dev/null 2>&1; then
        return 1
    fi
    "$path" -c "import sys, tkinter; assert sys.version_info >= (3, 10)" >/dev/null 2>&1
}

python=""
for candidate in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 \
    /Library/Frameworks/Python.framework/Versions/Current/bin/python3 python; do
    if usable "$candidate"; then
        python=$(command -v "$candidate")
        break
    fi
done
if [ -z "$python" ]; then
    say "Python 3.10 oder neuer mit Tkinter fehlt.
Installer von https://www.python.org/downloads/macos/ (Tkinter ist enthalten)
oder mit Homebrew: brew install python python-tk"
    exit 1
fi

mkdir -p "$app/userdata" 2>/dev/null
log="$app/userdata/start.log"
{
    printf '=== %s · %s · macOS %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$("$python" --version 2>&1)" \
        "$(sw_vers -productVersion 2>/dev/null)"
} >>"$log" 2>/dev/null

# Its own session takes the Runbook out of the Terminal window, which would close it along.
"$python" -B -c 'import os, sys; os.setsid(); os.execv(sys.executable, [sys.executable, "-B", *sys.argv[1:]])' \
    "$app/poe2_standalone_overlay.py" "$@" </dev/null >/dev/null 2>>"$log" &
pid=$!

# A start that fails does so within moments. Otherwise the Runbook is left running.
sleep 3
if kill -0 "$pid" 2>/dev/null; then
    exit 0
fi
wait "$pid"
status=$?
if [ "$status" -ne 0 ]; then
    say "Das Runbook wurde mit Fehler $status beendet.
Details: $log
$(tail -n 8 "$log" 2>/dev/null)"
fi
exit "$status"
