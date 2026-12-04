#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
UPSTREAM=573f16a8f36387bed3844696bc03402ff06ba639
SRC="$ROOT/botw_m55_workdir"
DIST="$ROOT/botw_m55_dist"
: "${ANDROID_HOME:?Android SDK required}"
export ANDROID_NDK="$ANDROID_HOME/ndk/30.0.16248370"
export ANDROID_NDK_LINUX="$ANDROID_NDK"
export PATH="$ANDROID_HOME/cmake/3.30.4/bin:$PATH"
export CMAKE_BUILD_PARALLEL_LEVEL=2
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
python3 - <<'PY'
from pathlib import Path
def replace(path, before, after, count=1):
    p = Path(path)
    s = p.read_text()
    assert s.count(before) == count, f"Unexpected source: {path}"
    p.write_text(s.replace(before, after))
# Use Google's documented HTTPS mirror for Maven Central in both repository scopes.
replace("android/botwrecompandroid/settings.gradle.kts", "mavenCentral()",
        'maven { url = uri("https://maven-central.storage-download.googleapis.com/maven2/") }', 2)
base = "android/botwrecompandroid/app/"
replace(base+"src/main/cpp/CMakeLists.txt",
        "target_compile_options(main PRIVATE -O2 -g -fno-strict-aliasing",
        "target_compile_options(main PRIVATE -O3 -mtune=cortex-a710 -g -fno-strict-aliasing")
replace(base+"build.gradle.kts", 'applicationId = "com.botwrecomp.android"',
        'applicationId = "com.botwrecomp.android.m55"')
replace(base+"build.gradle.kts", 'versionName = "0.6.2-beta"',
        'versionName = "0.6.2-beta-m55-v1"')
replace(base+"src/main/AndroidManifest.xml", 'android:label="BOTWRecompAndroid"',
        'android:label="BOTWRecomp M55 V1"')
replace(base+"src/main/res/xml/shortcuts.xml", 'android:targetPackage="com.botwrecomp.android"',
        'android:targetPackage="com.botwrecomp.android.m55"', 3)
PY
git diff --check
git diff > "$DIST/m55-v1.patch"
test -s "$DIST/m55-v1.patch"
git submodule status --recursive > "$DIST/submodules.txt"
printf '%s\n' "$UPSTREAM" > "$DIST/upstream-commit.txt"
# Preserve upstream source and licenses, including LSFG and submodules.
# No game assets, user data, or proprietary Lossless.dll are fetched.
tar --exclude-vcs -czf "$DIST/BOTWRecomp-M55-V1-source.tar.gz" -C "$SRC" .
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
cp "$APK" "$DIST/BOTWRecomp-M55-V1.apk"
BT="$ANDROID_HOME/build-tools/36.0.0"
"$BT/apksigner" verify --verbose "$DIST/BOTWRecomp-M55-V1.apk"
"$BT/aapt" dump badging "$DIST/BOTWRecomp-M55-V1.apk" | tee "$DIST/apk-badging.txt"
grep -F "package: name='com.botwrecomp.android.m55'" "$DIST/apk-badging.txt"
python3 - "$DIST/BOTWRecomp-M55-V1.apk" <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    for lib in ("libmain.so", "libSDL3.so", "libshaderc_shared.so", "libzig.so", "libpymain.so", "libavcodec.so"):
        assert "lib/arm64-v8a/" + lib in z.namelist(), lib
PY
(cd "$DIST" && sha256sum BOTWRecomp-M55-V1.apk > SHA256SUMS)
