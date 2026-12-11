#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
UPSTREAM=25ff1995a980a4096533eb2bc99a17e046ce4673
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
python3 "$ROOT/tests/m55_v83_upstream.py" "$SRC"
python3 "$ROOT/tests/m55_v72_transfer.py" "$SRC"
python3 "$ROOT/tests/m55_v73_descriptor.py" "$SRC"
python3 "$ROOT/tests/m55_v77_profile.py" "$SRC"
python3 "$ROOT/tests/m55_v77_adpf.py" "$SRC"
python3 "$ROOT/tests/m55_v80_vma.py" "$SRC"
python3 "$ROOT/tests/m55_v81_guest_trace.py" "$SRC"
python3 "$ROOT/tests/m55_v82_ubo.py" "$SRC"
python3 "$ROOT/tests/m55_v83_write_trace.py" "$SRC"
python3 "$ROOT/tests/m55_v84_ubo_pool.py" "$SRC"
python3 "$ROOT/tests/m55_v85_address_cache.py" "$SRC"
python3 "$ROOT/tests/m55_v90_horizon_memory.py" "$SRC"
python3 "$ROOT/tests/m55_v91_horizon_sync.py" "$SRC"
python3 "$ROOT/tests/m55_v92_adaptive.py" "$SRC"
python3 "$ROOT/tests/m55_v93_render_sync.py" "$SRC"
python3 "$ROOT/tests/m55_v94_command_ring.py" "$SRC"
python3 "$ROOT/tests/m55_v95_adaptive_submission.py" "$SRC"
python3 "$ROOT/tests/m55_v96_unified.py" "$SRC"
python3 "$ROOT/tests/m55_v97_immutable.py" "$SRC"
python3 "$ROOT/tests/m55_v98_memory_pressure.py" "$SRC"
python3 "$ROOT/tests/m55_v99_shader_intelligence.py" "$SRC"
python3 "$ROOT/tests/m55_v100_compute_intelligence.py" "$SRC"
python3 "$ROOT/tests/m55_v101_gpu_intelligence.py" "$SRC"
python3 "$ROOT/tests/m55_v102_timestamp_intelligence.py" "$SRC"
python3 "$ROOT/tests/m55_v103_clock_recovery.py" "$SRC"
python3 "$ROOT/tests/m55_v104_adaptive_intelligence.py" "$SRC"
python3 "$ROOT/tests/m55_v105_workload_intelligence.py" "$SRC"
python3 "$ROOT/tests/m55_v106_command_intelligence.py" "$SRC"
python3 "$ROOT/tests/m55_v107_descriptor_fast_path.py" "$SRC"
python3 "$ROOT/tests/m55_v108_dynamic_offset.py" "$SRC"
python3 "$ROOT/tests/m55_v109_offset_intelligence.py" "$SRC"
python3 "$ROOT/tests/m55_v110_draw_intelligence.py" "$SRC"
python3 "$ROOT/tests/m55_v111_resource_intelligence.py" "$SRC"
python3 "$ROOT/tests/m55_v112_memory_intelligence.py" "$SRC"
python3 "$ROOT/tests/m55_v113_strategy_cooldown.py" "$SRC"
python3 "$ROOT/tests/m55_v114_memory_fusion.py" "$SRC"
python3 "$ROOT/tests/m55_v115_pass_intelligence.py" "$SRC"
python3 "$ROOT/tests/m55_v116_pass_lifecycle.py" "$SRC"
python3 "$ROOT/tests/m55_v117_submission_fusion.py" "$SRC"
python3 "$ROOT/tests/m55_v57_remove_keepalive.py" "$SRC"
python3 "$ROOT/tests/m55_v119_selective.py" "$SRC"
python3 "$ROOT/tests/m55_v120_framebuffer.py" "$SRC"
python3 "$ROOT/tests/m55_v121_quiet_inplace.py" "$SRC"
python3 "$ROOT/tests/m55_v122_chunk_sensitivity.py" "$SRC"
python3 "$ROOT/tests/m55_v123_descriptor_collect.py" "$SRC"
python3 "$ROOT/tests/m55_v124_nvn_bind_batch.py" "$SRC"
python3 "$ROOT/tests/m55_v125_nvn_state.py" "$SRC"
python3 "$ROOT/tests/m55_v126_key_memo.py" "$SRC"
python3 "$ROOT/tests/m55_v127_pipeline_sample.py" "$SRC"
python3 "$ROOT/tests/m55_v131_async_eco.py" "$SRC"
python3 "$ROOT/tests/m55_v132_gpu_wake.py" "$SRC"
python3 "$ROOT/tests/m55_v133_fractal_suite.py" "$SRC"
python3 "$ROOT/tests/m55_v134_deep_fusion.py" "$SRC"
python3 "$ROOT/tests/m55_v135_fractal_final.py" "$SRC"
python3 "$ROOT/tests/m55_v136_adaptive_upstream.py" "$SRC"
git diff --check
git diff > "$DIST/m55-v13.6-antutu.patch"
test -s "$DIST/m55-v13.6-antutu.patch"
git submodule status --recursive > "$DIST/submodules.txt"
printf '%s\n' "$UPSTREAM" > "$DIST/upstream-commit.txt"
# Preserve upstream source and licenses, including LSFG and submodules.
# No game assets, user data, or proprietary Lossless.dll are fetched.
tar --exclude-vcs -czf "$DIST/BOTWRecomp-M55-V13.6-AnTuTu-source.tar.gz" -C "$SRC" .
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
cp "$APK" "$DIST/BOTWRecomp-M55-V13.6-AnTuTu.apk"
BT="$ANDROID_HOME/build-tools/36.0.0"
"$BT/apksigner" verify --verbose "$DIST/BOTWRecomp-M55-V13.6-AnTuTu.apk"
"$BT/aapt" dump badging "$DIST/BOTWRecomp-M55-V13.6-AnTuTu.apk" | tee "$DIST/apk-badging.txt"
"$BT/aapt" dump xmltree "$DIST/BOTWRecomp-M55-V13.6-AnTuTu.apk" AndroidManifest.xml > "$DIST/apk-manifest.txt"
! grep -Eq "GameKeepAlive|FOREGROUND_SERVICE_SPECIAL_USE" "$DIST/apk-manifest.txt"
grep -Fq "BuildService" "$DIST/apk-manifest.txt"
grep -F "package: name='com.antutu.ABenchMark' versionCode='138' versionName='0.6.5-beta-m55-v13.6-antutu'" "$DIST/apk-badging.txt"
grep -Fx "application-label:'BOTWRecomp M55 AnTuTu'" "$DIST/apk-badging.txt"
grep -Fq 'android.app.shortcuts' "$DIST/apk-manifest.txt"
python3 - app/build <<'PY'
from pathlib import Path
import sys
from xml.etree import ElementTree

# Release packaging can rename the binary resource path.
# Check the generated inputs before resource names are shortened.
target_package = "{http://schemas.android.com/apk/res/android}targetPackage"
expected = ["com.antutu.ABenchMark"] * 3
for path in Path(sys.argv[1]).rglob("shortcuts.xml"):
    root = ElementTree.parse(path).getroot()
    if [intent.get(target_package) for intent in root.iter("intent")] == expected:
        break
else:
    raise SystemExit("Generated shortcuts do not target the AnTuTu package")
PY
python3 - "$DIST/BOTWRecomp-M55-V13.6-AnTuTu.apk" <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    for lib in ("libmain.so", "libSDL3.so", "libshaderc_shared.so", "libzig.so", "libpymain.so", "libavcodec.so"):
        assert "lib/arm64-v8a/" + lib in z.namelist(), lib
PY
(cd "$DIST" && sha256sum BOTWRecomp-M55-V13.6-AnTuTu.apk > SHA256SUMS)
