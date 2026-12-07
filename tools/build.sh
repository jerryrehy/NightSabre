#!/bin/sh
# Regenerate the watch face, validate it, build the APK and (optionally) install it.
#   tools/build.sh            generate + validate + build
#   tools/build.sh install    ... and install on the connected watch via adb
# Overrides: PYTHON (with tools/requirements.txt), JAVA_HOME (JDK 17+), GENERATE=0 skips the generator.
set -e
cd "$(dirname "$0")/.."
if [ -z "$JAVA_HOME" ] && [ -d /opt/homebrew/opt/openjdk@21 ]; then
  export JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home
fi
JAVA="${JAVA_HOME:+$JAVA_HOME/bin/}java"
SIGNING_ENV="$HOME/.android/nightsabre-release.env"   # release key, kept out of the repo
if [ -z "$SIGNING_KEYSTORE" ] && [ -f "$SIGNING_ENV" ]; then
  set -a; . "$SIGNING_ENV"; set +a
fi
[ -n "$SIGNING_KEYSTORE" ] || echo "warning: no release key, signing with the debug key"

if [ "${GENERATE:-1}" != 0 ]; then
  "${PYTHON:-python3}" tools/gen.py
fi
# Google's Watch Face Format validator (google/watchface); it exits 0 even on errors, so check its output
"$JAVA" -jar tools/wff-validator.jar 2 src/main/res/raw/watchface.xml 2>&1 | tee /dev/stderr | grep -q "PASSED" \
  || { echo "validation failed"; exit 1; }
./gradlew -q :assembleRelease
APK=build/outputs/apk/release/nightsabre-release.apk
echo "APK: $APK"
if [ "$1" = "install" ]; then
  adb install -r "$APK"
fi
