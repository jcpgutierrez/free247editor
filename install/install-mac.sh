#!/bin/bash
# Dropcut + free 24/7 AI Editor: one-paste installer for Mac.
# Paste into Terminal:
#   bash -c "$(curl -fsSL https://raw.githubusercontent.com/jcpgutierrez/free247editor/main/install/install-mac.sh)"
# Installs Homebrew (asks for your Mac password once), Python, ffmpeg, yt-dlp, Node, Git, Pillow and
# HyperFrames, puts Dropcut and the free editor in Documents already connected, picks the
# graphics engine by RAM, and opens Dropcut. Safe to run again.
set -euo pipefail

KIT_REPO="${FREE247_REPO:-https://github.com/jcpgutierrez/free247editor.git}"
KIT_BRANCH="${FREE247_BRANCH:-}"
DOCS="${INSTALL_DIR:-$HOME/Documents}"
PORT="${DROPCUT_PORT:-4220}"

say()  { printf '\n\033[1;33m== %s\033[0m\n' "$1"; }
ok()   { printf '   %s\n' "$1"; }
stop() { printf '\n\033[1;31mINSTALL STOPPED:\033[0m %s\n' "$1"; exit 1; }

[ "$(uname)" = "Darwin" ] || stop "this installer is for Mac. On Windows use the PowerShell line."
mkdir -p "$DOCS"

say "1/6 Homebrew (installs Apple's command line tools too)"
if [ -x /opt/homebrew/bin/brew ]; then eval "$(/opt/homebrew/bin/brew shellenv)"
elif [ -x /usr/local/bin/brew ]; then eval "$(/usr/local/bin/brew shellenv)"; fi
if ! command -v brew >/dev/null 2>&1; then
  ok "Homebrew will ask for your Mac password (the one you log in with). Typing shows no dots; that's normal."
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" < /dev/tty \
    || stop "Homebrew did not install. Run this line again; if a box about 'command line developer tools' appeared, click Install, wait for it, then run again."
  if [ -x /opt/homebrew/bin/brew ]; then eval "$(/opt/homebrew/bin/brew shellenv)"; else eval "$(/usr/local/bin/brew shellenv)"; fi
  RC="$HOME/.zprofile"
  grep -q 'brew shellenv' "$RC" 2>/dev/null || echo "eval \"\$($(command -v brew) shellenv)\"" >> "$RC"
fi
ok "Homebrew: $(brew --version | head -1)"

say "2/6 Python, ffmpeg, Node, Git"
NEED=()
command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; assert sys.version_info >= (3, 9)' 2>/dev/null || NEED+=(python)
command -v ffmpeg  >/dev/null 2>&1 || NEED+=(ffmpeg)
command -v yt-dlp  >/dev/null 2>&1 || NEED+=(yt-dlp)
if ! command -v node >/dev/null 2>&1 || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 22 ]; then NEED+=(node); fi
# /usr/bin/git is a stub until the command line tools exist; Homebrew's install puts them in.
git --version >/dev/null 2>&1 || NEED+=(git)
if [ ${#NEED[@]} -gt 0 ]; then
  ok "Installing: ${NEED[*]} (a few minutes)"
  brew install "${NEED[@]}" || stop "brew install ${NEED[*]} failed. Read the error above."
fi
hash -r
# A python3 earlier on PATH can be left over from a removed install: use Homebrew's if that one doesn't run.
if ! python3 -c 'import sys; assert sys.version_info >= (3, 9)' >/dev/null 2>&1; then
  export PATH="$(brew --prefix)/bin:$PATH"; hash -r
  python3 -c 'import sys; assert sys.version_info >= (3, 9)' >/dev/null 2>&1 || stop "Python 3.9+ still doesn't run. Run: brew reinstall python, then run this line again."
fi
ok "Python $(python3 -c 'import platform; print(platform.python_version())'), $(ffmpeg -version | head -1 | cut -d' ' -f1-3), Node $(node -v), $(git --version)"

say "3/6 Free 24/7 AI Editor -> $DOCS/free247editor"
KIT="$DOCS/free247editor"
if [ -d "$KIT/.git" ]; then
  ok "Already there. Updating it (your videos, style and rules are kept)."
  git -C "$KIT" pull --ff-only --quiet || ok "Could not update (you have local changes). Keeping your copy."
elif [ -e "$KIT" ]; then
  stop "$KIT exists but is not the editor. Rename or move it, then run this line again."
else
  git clone --quiet ${KIT_BRANCH:+--branch "$KIT_BRANCH"} "$KIT_REPO" "$KIT" || stop "could not download the editor. Check your internet and run again."
fi

say "4/6 Dropcut -> $DOCS/Dropcut"
DC="$DOCS/Dropcut"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
# Dropcut is paid, so it is never downloaded from here: the buyer downloads the zip from
# their purchase link first, and this finds the newest one in Downloads.
ZIP="${DROPCUT_ZIP:-$(ls -t "$HOME/Downloads"/Dropcut*.zip 2>/dev/null | grep -vi 'qa' | head -1 || true)}"
[ -n "$ZIP" ] && [ -f "$ZIP" ] || stop "no Dropcut zip in your Downloads folder. Download Dropcut from your purchase link first, then run this line again."
ok "Using $(basename "$ZIP")"
cp "$ZIP" "$TMP/dropcut.zip"
unzip -q "$TMP/dropcut.zip" -d "$TMP/x" || stop "the Dropcut download is damaged. Run again."
SRC="$(dirname "$(find "$TMP/x" -name server.py -maxdepth 3 | head -1)")"
[ -f "$SRC/server.py" ] || stop "the Dropcut download has no server.py."
if [ -d "$DC" ]; then
  OLD="$DOCS/Dropcut-old-$(date +%Y%m%d-%H%M%S)"; mv "$DC" "$OLD"; ok "Your old Dropcut folder is kept as $OLD"
fi
mv "$SRC" "$DC"
chmod +x "$DC/Start Dropcut.command" 2>/dev/null || true
xattr -dr com.apple.quarantine "$DC" 2>/dev/null || true
ok "Dropcut installed."

say "5/6 Connecting the editor to Dropcut"
cp "$DC/for-your-claude/DROPCUT.md" "$KIT/DROPCUT.md"
LINE="After every render, also save project.dropcut.json as described in DROPCUT.md. For every edit request, use live mode from DROPCUT.md. Dropcut is in $DC."
# CLAUDE.md imports AGENTS.md, so one line in AGENTS.md reaches Claude and every other agent.
RULES="$KIT/AGENTS.md"; [ -f "$RULES" ] || RULES="$KIT/CLAUDE.md"
if ! grep -qs "DROPCUT.md" "$KIT/AGENTS.md" "$KIT/CLAUDE.md"; then printf '\n%s\n' "$LINE" >> "$RULES"; fi
ok "Connected: the editor saves every edit as a Dropcut project and shows you the live editing screen."

say "6/6 Graphics engine, Pillow, HyperFrames and a test video"
RAM_GB=$(( ($(sysctl -n hw.memsize) + 536870912) / 1073741824 ))
GFX="${DROPCUT_GRAPHICS:-}"
# On a re-run keep the engine already chosen (the buyer may have switched it on purpose).
[ -z "$GFX" ] && GFX="$(sed -n 's/.*"graphics": *"\([a-z]*\)".*/\1/p' "$KIT/editor-settings.json" 2>/dev/null | head -1 || true)"
if [ -z "$GFX" ]; then if [ "$RAM_GB" -ge 15 ]; then GFX=hyperframes; else GFX=pillow; fi; fi
( cd "$KIT" && node setup.mjs --graphics "$GFX" ) || stop "editor setup stopped. Read the message above, then run this line again."

if [ -z "${DROPCUT_NO_OPEN:-}" ]; then
  if ! curl -s -o /dev/null "http://localhost:$PORT/api/status"; then
    ( cd "$DC" && nohup python3 server.py "$PORT" > "$DC/dropcut.log" 2>&1 & )
    for _ in 1 2 3 4 5 6 7 8 9 10; do curl -s -o /dev/null "http://localhost:$PORT/api/status" && break; sleep 0.5; done
  fi
  open "http://localhost:$PORT"
fi

if [ "$GFX" = pillow ]; then LABEL="light graphics (Pillow)"; else LABEL="full motion graphics (HyperFrames)"; fi
cat <<EOF

========================================================
 DONE. Here's what's set up:
   ${RAM_GB} GB RAM: ${LABEL}
   Editor:  $KIT
   Dropcut: $DC   (open it any time: double-click "Start Dropcut.command")
   Inbox:   $KIT/inbox   (put raw videos here)
 Next:
   1. Open the Claude app > Code > Local > pick the free247editor folder.
   2. Type: start   (it sets up free transcription and your style)
   3. Then drop a video in the inbox and type: edit this
========================================================
EOF
