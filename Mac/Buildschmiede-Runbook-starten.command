#!/bin/sh
# Buildschmiede Runbook for macOS.
#
# Start:   double-click in the Finder (opens a Terminal window), or
#          sh Buildschmiede-Runbook-starten.command      (works even without the executable flag)
# Option:  POE2_SCALE=1.25 sh Buildschmiede-Runbook-starten.command   (larger HUD)
#
# The Runbook keeps running when this starter ends: the Terminal window can be closed.
# Errors appear in the terminal, without one as a dialog, and in app/userdata/start.log.
#
# With Apple's developer tools the starter builds "Buildschmiede Runbook.app" in app/userdata once and starts
# the Runbook through it, so that macOS grants permissions to the Runbook and not to the terminal.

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

# As an app of its own the Runbook gets its permissions (accessibility, screen recording) under its own name.
# Started as a plain script macOS grants them to the terminal, and with it to everything else that runs there.
# The app needs a small compiled launcher, so Apple's developer tools: without them the Runbook starts as a script.
bundle="$app/userdata/Buildschmiede Runbook.app"
launcher="$bundle/Contents/MacOS/Buildschmiede Runbook"
source="$here/Buildschmiede-Runbook.c"
built="$app/userdata/Buildschmiede-Runbook.c"

info() {
    # No version number in here: macOS ties granted permissions to the exact content of the app.
    cat <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleExecutable</key><string>Buildschmiede Runbook</string>
    <key>CFBundleIdentifier</key><string>de.buildschmiede.runbook</string>
    <key>CFBundleName</key><string>Buildschmiede Runbook</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleVersion</key><string>1</string>
    <key>LSUIElement</key><true/>
    <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
EOF
}

build_app() {
    [ -f "$source" ] || return 1
    # Unchanged launcher and description: keep the app, a rebuilt one may have to be granted its permissions again.
    if [ -x "$launcher" ] && cmp -s "$source" "$built" \
        && [ "$(info)" = "$(cat "$bundle/Contents/Info.plist" 2>/dev/null)" ]; then
        return 0
    fi
    # Without the developer tools cc only opens their installer dialog.
    xcode-select -p >/dev/null 2>&1 || return 1
    mkdir -p "$bundle/Contents/MacOS" || return 1
    # The copy of the source beside the app marks a finished build: it goes first and comes back last.
    rm -f "$built"
    cc -O2 -o "$launcher.new" "$source" && mv -f "$launcher.new" "$launcher" \
        && info >"$bundle/Contents/Info.plist" \
        && codesign --force --sign - --identifier de.buildschmiede.runbook "$bundle" >/dev/null 2>&1 \
        && cp "$source" "$built" && return 0
    rm -f "$launcher.new"
    return 1
}

# Where this Python keeps itself as a library and where it lives. Nothing: it was built without the library.
found=$("$python" -c '
import os, sys, sysconfig
get = sysconfig.get_config_var
for folder, name in ((get("PYTHONFRAMEWORKPREFIX"), get("LDLIBRARY")), (get("LIBDIR"), get("INSTSONAME")),
                     (get("LIBDIR"), get("LDLIBRARY"))):
    path = os.path.join(folder or "", name or "")
    if folder and name and not name.endswith(".a") and os.path.isfile(path):
        print(path)
        print(sys.base_prefix)
        break
' 2>/dev/null)
library=$(printf '%s\n' "$found" | sed -n 1p)
home=$(printf '%s\n' "$found" | sed -n 2p)

# The launcher has to bring up this Python with Tkinter before the Runbook is handed to it.
if [ -n "$library" ] && build_app >>"$log" 2>&1 \
    && "$launcher" "$library" "$home" -c "import tkinter" >/dev/null 2>&1; then
    size=$(wc -c <"$log" 2>/dev/null | tr -d ' ')
    # open starts the app through macOS, apart from this terminal. With -W it waits as long as the Runbook runs.
    open -n -W --stderr "$log" "$bundle" --args "$library" "$home" "$app/poe2_standalone_overlay.py" "$@" \
        >/dev/null 2>&1 &
    waiting=$!
    sleep 3
    if kill -0 "$waiting" 2>/dev/null; then
        # Only the waiting open ends here, the Runbook is left running.
        kill "$waiting" 2>/dev/null
        wait "$waiting" 2>/dev/null
        exit 0
    fi
    if wait "$waiting"; then
        # Ended within moments. A second start that handed over to the running Runbook wrote nothing.
        if [ -n "$(tail -c "+$((${size:-0} + 1))" "$log" 2>/dev/null)" ]; then
            say "Das Runbook wurde mit einem Fehler beendet.
Details: $log
$(tail -n 8 "$log" 2>/dev/null)"
            exit 1
        fi
        exit 0
    fi
    # macOS did not open the app: start as a script.
fi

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
