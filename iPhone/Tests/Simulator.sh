#!/bin/bash
set -euo pipefail

# Use a disposable hosted simulator. Install a Debug build with a local
# silent fixture. None of this path is compiled into the device build.
DEVICE=$(xcrun simctl list devices available -j | python3 -c '
import sys, json
options = [(tuple(int(x) for x in k.split("iOS-")[-1].split("-")), d["udid"])
           for k, group in json.load(sys.stdin)["devices"].items() if "iOS-" in k
           for d in group if d["name"].startswith("iPhone") and d["isAvailable"]]
print(max(options)[1])')
APP=com.elenwath.dijiang.playlist
products="$RUNNER_TEMP/simulator"
trap 'xcrun simctl shutdown "$DEVICE" || true' EXIT
xcrun simctl boot "$DEVICE"
xcodebuild -quiet -project Dijiang.xcodeproj -target Dijiang -configuration Debug -sdk iphonesimulator \
    ARCHS=arm64 ONLY_ACTIVE_ARCH=NO CONFIGURATION_BUILD_DIR="$products" \
    CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO build
xcrun simctl bootstatus "$DEVICE" -b
xcrun simctl install "$DEVICE" "$products/Dijiang.app"
docs="$(xcrun simctl get_app_container "$DEVICE" "$APP" data)/Documents"
xcrun simctl launch "$DEVICE" "$APP" -DijiangSmoke
for attempt in $(seq 1 70); do
    if test -f "$docs/failure.txt"; then
        cat "$docs/failure.txt"; exit 1
    fi
    if test -f "$docs/smoke.txt"; then
        grep -qx OK "$docs/smoke.txt"
        echo "PASS: launched on iOS, loaded synthetic library, checked stored metadata, seek, EQ, play, pause"
        exit 0
    fi
    sleep 1
done
echo "No completion flag from the iOS simulator"
exit 1
