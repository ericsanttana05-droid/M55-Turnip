#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
UPSTREAM=37a5d50253063e9e8ef8a415a6f6825b756fb148
SRC="$ROOT/botw_m55_workdir"
DIST="$ROOT/botw_m55_dist"
: "${ANDROID_HOME:?Android SDK required}"
export ANDROID_NDK="$ANDROID_HOME/ndk/30.0.16248370"
export ANDROID_NDK_LINUX="$ANDROID_NDK"
export PATH="$ANDROID_HOME/cmake/3.30.4/bin:$PATH"
export CMAKE_BUILD_PARALLEL_LEVEL=2
test -s "$HOME/.botwrecompandroid/keystore.properties" || { echo "Permanent signing key required"; exit 1; }
test -x "$ANDROID_NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/clang"
test ! -e "$SRC" || { echo "Use a fresh checkout (workdir already exists)"; exit 1; }
mkdir -p "$SRC" "$DIST"
git -C "$SRC" init -q
git -C "$SRC" remote add origin https://github.com/mamcjr/BOTWRecompAndroid.git
git -C "$SRC" fetch --depth=1 origin "$UPSTREAM"
git -C "$SRC" checkout --detach FETCH_HEAD
test "$(git -C "$SRC" rev-parse HEAD)" = "$UPSTREAM"
git -C "$SRC" submodule update --init --recursive
cd "$SRC"
python3 - "$SRC" <<'PY'
from pathlib import Path
import sys
root = Path(sys.argv[1])
edits = {
    "android/botwrecompandroid/app/build.gradle.kts": [
        ('applicationId = "com.botwrecomp.android"', 'applicationId = "com.botwrecomp.android.m55.v2"', 1),
        ('versionName = "0.6.4-beta"', 'versionName = "0.6.4-beta-m55-v11.8"', 1),
        ('versionCode = 62', 'versionCode = 123', 1),
    ],
    "android/botwrecompandroid/app/src/main/AndroidManifest.xml": [
        ('android:label="BOTWRecompAndroid"', 'android:label="BOTWRecomp M55"', 1),
    ],
    "android/botwrecompandroid/app/src/main/res/xml/shortcuts.xml": [
        ('android:targetPackage="com.botwrecomp.android"', 'android:targetPackage="com.botwrecomp.android.m55.v2"', 3),
    ],
    "android/botwrecompandroid/settings.gradle.kts": [
        ('mavenCentral()', 'maven { url = uri("https://maven-central.storage-download.googleapis.com/maven2/") }', 2),
    ],
}
for name, pairs in edits.items():
    p = root / name
    s = p.read_text()
    for old, new, count in pairs:
        assert s.count(old) == count, (name, old)
        s = s.replace(old, new)
    p.write_text(s)
import subprocess
changed = set(subprocess.check_output(["git", "-C", str(root), "diff", "--name-only"], text=True).splitlines())
assert changed == set(edits), changed
print("PASS: upstream runtime and compiler flags untouched; packaging-only changes")
PY
git diff --exit-code -- runtime android/botwrecompandroid/app/src/main/cpp
git diff --check
git diff > "$DIST/m55-v11.8.patch"
test -s "$DIST/m55-v11.8.patch"
git submodule status --recursive > "$DIST/submodules.txt"
printf '%s\n' "$UPSTREAM" > "$DIST/upstream-commit.txt"
# Preserve upstream source and licenses, including LSFG and submodules.
# No game assets, user data, or proprietary Lossless.dll are fetched.
tar --exclude-vcs -czf "$DIST/BOTWRecomp-M55-V11.8-source.tar.gz" -C "$SRC" .
bash android/deps/build_deps.sh
bash android/deps/build_ffmpeg.sh
bash android/deps/build_gen_deps.sh
cd android/botwrecompandroid
# Retry transient repository errors only; do not hide real compiler failures.
gradle_log="$DIST/gradle-build.log"
for attempt in 1 2 3; do
    echo "Gradle build attempt $attempt/3"
    if bash gradlew --no-daemon --max-workers=2 :app:assembleRelease 2>&1 | tee "$gradle_log"; then
        break
    fi
    if [ "$attempt" -eq 3 ] || ! grep -Eqi 'status code (429|502|503|504)|Too Many Requests|Read timed out|Connection reset' "$gradle_log"; then
        exit 1
    fi
    delay=$((30 * attempt))
    echo "Transient dependency/network failure; retry in ${delay}s"
    sleep "$delay"
done
APK=app/build/outputs/apk/release/app-release.apk
test -s "$APK"
cp "$APK" "$DIST/BOTWRecomp-M55.apk"
BT="$ANDROID_HOME/build-tools/36.0.0"
"$BT/apksigner" verify --verbose "$DIST/BOTWRecomp-M55.apk"
"$BT/aapt" dump badging "$DIST/BOTWRecomp-M55.apk" | tee "$DIST/apk-badging.txt"
"$BT/aapt" dump xmltree "$DIST/BOTWRecomp-M55.apk" AndroidManifest.xml > "$DIST/apk-manifest.txt"
grep -Fq "BuildService" "$DIST/apk-manifest.txt"
grep -F "package: name='com.botwrecomp.android.m55.v2' versionCode='123'" "$DIST/apk-badging.txt"
python3 - "$DIST/BOTWRecomp-M55.apk" <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    for lib in ("libmain.so", "libSDL3.so", "libshaderc_shared.so", "libzig.so", "libpymain.so", "libavcodec.so"):
        assert "lib/arm64-v8a/" + lib in z.namelist(), lib
PY
(cd "$DIST" && sha256sum BOTWRecomp-M55.apk > SHA256SUMS)
