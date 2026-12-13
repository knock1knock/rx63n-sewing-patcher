#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GHIDRA_DIR="${GHIDRA_INSTALL_DIR:-/opt/homebrew/opt/ghidra/libexec}"
JAVA_BIN="${JAVA_HOME:-/opt/homebrew/opt/openjdk@25/libexec/openjdk.jdk/Contents/Home}/bin/java"
JAVAC_BIN="${JAVA_HOME:-/opt/homebrew/opt/openjdk@25/libexec/openjdk.jdk/Contents/Home}/bin/javac"

if [ ! -x "$JAVA_BIN" ]; then
  echo "Error: JDK 25 not found at $JAVA_BIN" >&2
  exit 1
fi

CP="$(find "$GHIDRA_DIR/Ghidra" -name '*.jar' | tr '\n' ':')"

# Compile SewingEmulator.java automatically if needed
if [ ! -f "$SCRIPT_DIR/SewingEmulator.class" ] || [ "$SCRIPT_DIR/SewingEmulator.java" -nt "$SCRIPT_DIR/SewingEmulator.class" ]; then
  echo "Compiling SewingEmulator.java..."
  "$JAVAC_BIN" -cp "$CP" "$SCRIPT_DIR/SewingEmulator.java"
fi

exec "$JAVA_BIN" -Xmx2G -Duser.home=/tmp -Djava.awt.headless=true -cp "$SCRIPT_DIR:$CP" SewingEmulator "$@"
