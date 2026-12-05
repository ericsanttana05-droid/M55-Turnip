#!/usr/bin/env bash
set -euo pipefail

green='\033[0;32m'
red='\033[0;31m'
nocolor='\033[0m'

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKDIR="$REPO_ROOT/turnip_workdir"
INSTALL_DIR="$WORKDIR/install"
NDKVER="android-ndk-r29"
NDK="$WORKDIR/$NDKVER/toolchains/llvm/prebuilt/linux-x86_64/bin"
MIN_API=28
ANDROID_API="${ANDROID_API:-28}"
EXPERIMENTAL_PATCHES="${EXPERIMENTAL_PATCHES:-0}"
MESA_COMMIT="${MESA_COMMIT:-c5ef4bdfabf2e1a76d5e41ab8e5d75ddbc121275}"

log() { echo -e "${green}$*${nocolor}"; }
die() { echo -e "${red}$*${nocolor}" >&2; exit 1; }

check_deps() {
    local deps="git meson ninja unzip curl flex bison zip glslangValidator python3"
    for dep in $deps; do
        command -v "$dep" >/dev/null 2>&1 || die "Falta a dependência: $dep"
    done
}

prepare_workdir() {
    mkdir -p "$WORKDIR"
    if [ ! -d "$WORKDIR/$NDKVER" ]; then
        log "Baixando Android NDK r29..."
        curl -fsSL "https://dl.google.com/android/repository/${NDKVER}-linux.zip" -o "$WORKDIR/${NDKVER}-linux.zip"
        unzip -q "$WORKDIR/${NDKVER}-linux.zip" -d "$WORKDIR"
    fi

    rm -rf "$WORKDIR/mesa"
    mkdir -p "$WORKDIR/mesa"
    git -C "$WORKDIR/mesa" init -q
    git -C "$WORKDIR/mesa" remote add origin https://gitlab.freedesktop.org/mesa/mesa.git

    if [ -n "$MESA_COMMIT" ]; then
        log "Buscando Mesa fixado em $MESA_COMMIT..."
        git -C "$WORKDIR/mesa" fetch -q --depth=1 origin "$MESA_COMMIT"
    else
        log "Buscando Mesa main..."
        git -C "$WORKDIR/mesa" fetch -q --depth=1 origin refs/heads/main
    fi
    git -C "$WORKDIR/mesa" checkout -q --detach FETCH_HEAD
}

apply_patch() {
    local patch_file="$REPO_ROOT/patches/$1"
    log "Aplicando $1..."
    git apply --check "$patch_file"
    git apply "$patch_file"
}

apply_unified_patches() {
    local script patch_file

    apply_patch a8xx/0001-device-compatibility.patch
    for script in a8xx/apply_a8xx_gpus.py a8xx/a8xx_gpu_ids.py \
                  a7xx/apply_a7xx_gen1_quirks.py \
                  android/fix_gralloc_flushall.py android/add_aimapper_gralloc.py \
                  android/add_ubwc_swapchain_usage.py; do
        python3 -B "$REPO_ROOT/patches/$script"
    done

    for patch_file in "$REPO_ROOT"/patches/a8xx/mesh-and-compute/*.patch; do
        apply_patch "a8xx/mesh-and-compute/$(basename "$patch_file")"
    done
    apply_patch a8xx/0002-scope-pipeline-and-mesh-to-a8xx.patch
    apply_patch a7xx/0001-oneui-ubwc-hint.patch
    # Keep upstream LRZ behavior until the A6xx workaround is rebased.
    log "M55 baseline: skipping incompatible D32S8 LRZ patch"
    apply_patch a6xx/0002-kgsl-context-recovery.patch
    apply_patch common/tu-vauzi-mutable-ubwc.patch
    python3 -B "$REPO_ROOT/patches/a8xx/restore_gen8_profiles.py"

    for script in a8xx/apply_a8xx_cat4_rpt.py a8xx/a8xx_resolve_cr_cntl.py \
                  a8xx/a8xx_lrz_color_mask.py; do
        python3 -B "$REPO_ROOT/patches/$script"
    done

    grep -Fq 'U_GRALLOC_TYPE_AIMAPPER' src/util/u_gralloc/u_gralloc.h
    grep -Fq 'name="Adreno (TM) 825"' src/freedreno/common/freedreno_devices.py
    grep -Fq '0x44041430' src/freedreno/common/freedreno_devices.py
    grep -Fq '0x44051431' src/freedreno/common/freedreno_devices.py
    grep -Fq 'vk_memory_budget_used(physical_device->memory_budget, 0)' src/freedreno/vulkan/tu_device.cc
    python3 -m py_compile src/freedreno/common/freedreno_devices.py
}

apply_m55_gmem_tuning() {
    log "Build 12: prefer GMEM on FD644 (0x06060201)"
    python3 - <<'PYGMEM'
from pathlib import Path
p = Path("src/freedreno/vulkan/tu_autotune.cc")
s = p.read_text()
old = """      else if (device->instance->drirc.perf.autotune_algo)
         algo_strv = device->instance->drirc.perf.autotune_algo;

      if (!algo_strv.empty()) {"""
new = """      else if (device->instance->drirc.perf.autotune_algo)
         algo_strv = device->instance->drirc.perf.autotune_algo;

      /* M55 Build 12: prefer GMEM on FD644 only. Preserve explicit
       * environment overrides and non-bandwidth application profiles.
       * Keep all existing render-mode safety checks intact.
       */
      if (!algo_str && (algo_strv.empty() || algo_strv == "bandwidth") &&
          device->physical_device->dev_id.chip_id == 0x06060201) {
         algo_strv = "prefer_gmem";
         mesa_logi("M55 Build 12: FD644 prefer_gmem");
      }

      if (!algo_strv.empty()) {"""
if s.count(old) != 1:
    raise SystemExit("M55 autotune anchor missing or ambiguous; review pinned Mesa")
p.write_text(s.replace(old, new, 1))
PYGMEM
    git diff --check -- src/freedreno/vulkan/tu_autotune.cc
    git diff -- src/freedreno/vulkan/tu_autotune.cc
}

apply_m55_shader_cache() {
    log "Build 12: BOTW private persistent shader cache"
    python3 - <<'PYCACHE'
from pathlib import Path
patches = [
    ("src/util/disk_cache_os.c", [
  [
    "const char *\ndisk_cache_generate_cache_dir(",
    "#if DETECT_OS_ANDROID\n/* Build 12: only the two exact BOTWRecompAndroid main process names, primary user,\n * and an existing writable app-owned cache directory. No environment\n * mutation, root, shared storage, or changes to Android permissions.\n */\nstatic const char *\nm55_botw_private_cache_dir(void)\n{\n   static const char original[] = \"com.botwrecomp.android\";\n   static const char m55[] = \"com.botwrecomp.android.m55.v2\";\n   char process[sizeof(m55) + 1];\n   struct stat st;\n   uid_t uid = getuid();\n\n   if (uid < 10000 || uid >= 20000 || uid != geteuid())\n      return NULL;\n\n   int fd = open(\"/proc/self/cmdline\", O_RDONLY | O_CLOEXEC);\n   if (fd < 0)\n      return NULL;\n   ssize_t n = read(fd, process, sizeof(process));\n   close(fd);\n   const char *path = NULL;\n   if (n == (ssize_t)sizeof(m55) && memcmp(process, m55, sizeof(m55)) == 0)\n      path = \"/data/user/0/com.botwrecomp.android.m55.v2/cache\";\n   else if (n == (ssize_t)sizeof(original) && memcmp(process, original, sizeof(original)) == 0)\n      path = \"/data/user/0/com.botwrecomp.android/cache\";\n   if (!path)\n      return NULL;\n\n   if (lstat(path, &st) != 0 || !S_ISDIR(st.st_mode) ||\n       st.st_uid != uid || access(path, W_OK | X_OK) != 0)\n      return NULL;\n\n   return path;\n}\n#endif\n\nconst char *\ndisk_cache_generate_cache_dir("
  ],
  [
    "   if (path) {\n      path = concatenate_and_mkdir(mem_ctx, path, cache_dir_name, mkdir);",
    "#if DETECT_OS_ANDROID\n   if (!path)\n      path = m55_botw_private_cache_dir();\n#endif\n\n   if (path) {\n      path = concatenate_and_mkdir(mem_ctx, path, cache_dir_name, mkdir);"
  ],
  [
    "#if defined(SHADER_CACHE_DISABLE_BY_DEFAULT) || DETECT_OS_ANDROID\n   bool disable_by_default = true;",
    "#if DETECT_OS_ANDROID\n   bool disable_by_default = m55_botw_private_cache_dir() == NULL;\n#elif defined(SHADER_CACHE_DISABLE_BY_DEFAULT)\n   bool disable_by_default = true;"
  ]
]),
    ("src/util/disk_cache.c", [
  [
    "   cache->stats.enabled = debug_get_bool_option(\"MESA_SHADER_CACHE_SHOW_STATS\",\n                                                false);",
    "   bool m55_cache = false;\n#if DETECT_OS_ANDROID\n   static const char original_prefix[] = \"/data/user/0/com.botwrecomp.android/cache/\";\n   static const char m55_prefix[] = \"/data/user/0/com.botwrecomp.android.m55.v2/cache/\";\n   m55_cache = strncmp(cache->path, m55_prefix, sizeof(m55_prefix) - 1) == 0 ||\n               strncmp(cache->path, original_prefix, sizeof(original_prefix) - 1) == 0;\n#endif\n   cache->stats.enabled = debug_get_bool_option(\"MESA_SHADER_CACHE_SHOW_STATS\",\n                                                m55_cache);"
  ],
  [
    "   cache->path_init_failed = false;\n\n path_fail:",
    "   cache->path_init_failed = false;\n   if (m55_cache)\n      mesa_logi(\"M55 Build 12: BOTW persistent shader cache active\");\n\n path_fail:"
  ]
]),
]
for filename, edits in patches:
    p = Path(filename)
    s = p.read_text()
    for old, new in edits:
        if s.count(old) != 1:
            raise SystemExit("Build 12 anchor missing or ambiguous: " + filename + ": " + old)
        s = s.replace(old, new, 1)
    p.write_text(s)
PYCACHE
    git diff --check -- src/util/disk_cache_os.c src/util/disk_cache.c
    git diff -- src/util/disk_cache_os.c src/util/disk_cache.c
}

apply_m55_pipeline_pool() {
    log "Build 12: FD644/KGSL pipeline and shader BO pool 512 KiB"
    python3 - <<'PYPOOL'
from pathlib import Path
p = Path("src/freedreno/vulkan/tu_device.cc")
s = p.read_text()
old = """   tu_bo_suballocator_init(
      &device->pipeline_suballoc, device, 128 * 1024,
      static_cast<enum tu_bo_alloc_flags>(TU_BO_ALLOC_GPU_READ_ONLY |
                                          TU_BO_ALLOC_ALLOW_DUMP |
                                          TU_BO_ALLOC_INTERNAL_RESOURCE),
      "pipeline_suballoc");"""
new = """   /* M55 Build 12: pack long-lived shader and pipeline allocations in
    * moderately larger BOs on FD644/KGSL. Keep upstream allocation,
    * alignment, lifetime, refcount and synchronization semantics.
    */
   {
      const bool m55_pipeline_pool =
         is_kgsl(physical_device->instance) &&
         physical_device->dev_id.chip_id == 0x06060201;
      const uint32_t pipeline_pool_size =
         m55_pipeline_pool ? 512 * 1024 : 128 * 1024;
      if (m55_pipeline_pool)
         mesa_logi("M55 Build 12: FD644 pipeline pool 512 KiB");

      tu_bo_suballocator_init(
         &device->pipeline_suballoc, device, pipeline_pool_size,
         static_cast<enum tu_bo_alloc_flags>(TU_BO_ALLOC_GPU_READ_ONLY |
                                             TU_BO_ALLOC_ALLOW_DUMP |
                                             TU_BO_ALLOC_INTERNAL_RESOURCE),
         "pipeline_suballoc");
   }"""
if s.count(old) != 1:
    raise SystemExit("Build 12 pipeline pool anchor missing or ambiguous")
p.write_text(s.replace(old, new, 1))
PYPOOL
    git diff --check -- src/freedreno/vulkan/tu_device.cc
    git diff -- src/freedreno/vulkan/tu_device.cc
}

apply_android_ndk_fixes() {
    log "Aplicando fixes Android/NDK r29..."
    sed -i 's/typedef const native_handle_t\* buffer_handle_t;/typedef void* buffer_handle_t;/g' include/android_stub/cutils/native_handle.h || true
    sed -i 's/, hnd->handle/, (void *)hnd->handle/g' src/util/u_gralloc/u_gralloc_fallback.c || true
    sed -i -E 's/([a-z_]+)->handle->/((const native_handle_t *)\1->handle)->/g' src/vulkan/runtime/vk_android.c || true
    sed -i 's/anb->handle->/((const native_handle_t *)anb->handle)->/g' src/vulkan/runtime/vk_android.c || true
    sed -i "/-Werror=gnu-empty-initializer/d" meson.build || true
}

build_android() {
    local cver="$ANDROID_API"
    [ -f "$NDK/aarch64-linux-android${cver}-clang" ] || die "Clang Android aarch64 API $cver não encontrado"

    mkdir -p "$WORKDIR/bin"
    ln -sf "$NDK/clang" "$WORKDIR/bin/cc"
    ln -sf "$NDK/clang++" "$WORKDIR/bin/c++"

    export PATH="$WORKDIR/bin:$NDK:$PATH"
    export CC=clang
    export CXX=clang++
    export AR=llvm-ar
    export RANLIB=llvm-ranlib
    export STRIP=llvm-strip
    export OBJDUMP=llvm-objdump
    export OBJCOPY=llvm-objcopy
    export LDFLAGS="-fuse-ld=lld"
    export CFLAGS="-D__ANDROID__ -Wno-error -Wno-error=gnu-empty-initializer -Wno-gnu-empty-initializer -Wno-deprecated-declarations -Wno-incompatible-pointer-types-discards-qualifiers -Wno-incompatible-pointer-types"
    export CXXFLAGS="-D__ANDROID__ -Wno-error -Wno-error=gnu-empty-initializer -Wno-gnu-empty-initializer -Wno-deprecated-declarations -Wno-incompatible-pointer-types-discards-qualifiers -Wno-incompatible-pointer-types"

    cat > android-aarch64.txt <<EOF
[binaries]
ar = '$NDK/llvm-ar'
c = ['$NDK/aarch64-linux-android${cver}-clang']
cpp = ['$NDK/aarch64-linux-android${cver}-clang++', '-fno-exceptions', '-fno-unwind-tables', '-fno-asynchronous-unwind-tables', '--start-no-unused-arguments', '-static-libstdc++', '--end-no-unused-arguments']
c_ld = '$NDK/ld.lld'
cpp_ld = '$NDK/ld.lld'
strip = '$NDK/llvm-strip'
pkg-config = ['env', 'PKG_CONFIG_LIBDIR=$NDK/pkg-config', '/usr/bin/pkg-config']

[host_machine]
system = 'android'
cpu_family = 'aarch64'
cpu = 'armv8'
endian = 'little'
EOF

    cat > native.txt <<EOF
[build_machine]
c = ['clang']
cpp = ['clang++']
ar = 'llvm-ar'
strip = 'llvm-strip'
c_ld = 'ld.lld'
cpp_ld = 'ld.lld'
system = 'linux'
cpu_family = 'x86_64'
cpu = 'x86_64'
endian = 'little'
EOF

    local build_dir="build-android-aarch64"
    rm -rf "$build_dir" "$INSTALL_DIR"

    meson setup "$build_dir" \
        --cross-file android-aarch64.txt \
        --native-file native.txt \
        --prefix "$INSTALL_DIR" \
        --libdir lib \
        -Dbuildtype=release \
        -Dstrip=true \
        -Db_lto=false \
        -Dshader-cache=enabled \
        -Dshader-cache-max-size=256M \
        -Dc_args=-mtune=cortex-a710 \
        -Dcpp_args=-mtune=cortex-a710 \
        -Dplatforms=android \
        -Dvideo-codecs= \
        -Dplatform-sdk-version="$ANDROID_API" \
        -Dandroid-stub=true \
        -Dgallium-drivers= \
        -Dvulkan-drivers=freedreno \
        -Dvulkan-beta=true \
        -Dfreedreno-kmds=kgsl \
        -Degl=disabled \
        -Dandroid-libbacktrace=disabled

    ninja -C "$build_dir" install

    [ -f "$INSTALL_DIR/lib/libvulkan_freedreno.so" ] || die "libvulkan_freedreno.so não foi gerada"
}

package_driver() {
    local mesa_sha header_version output_dir archive
    mesa_sha="$(git rev-parse HEAD)"
    header_version="$(awk '$2 == "VK_HEADER_VERSION" {print $3}' include/vulkan/vulkan_core.h)"
    [[ "$header_version" =~ ^[0-9]+$ ]] || die "VK_HEADER_VERSION inválido"
    output_dir="$INSTALL_DIR/lib"
    archive="$WORKDIR/Turnip_v27.0.0-R3.zip"

    python3 - "$mesa_sha" "$header_version" "$MIN_API" "$output_dir/meta.json" <<'PYMETA'
import json
import sys
from pathlib import Path

commit, header_version, min_api, output = sys.argv[1:]
meta = {
    "schemaVersion": 1,
    "name": "M55 Turnip Build 18 Submit Efficiency",
    "description": f"Mesa {commit}; FD644 hybrid bandwidth + big_gmem (upstream safety checks); BOTW original and M55 private persistent shader cache; 256M default cache budget; FD644/KGSL 512 KiB shader and pipeline BO pool; upstream IR3 adaptive wavesize; Cortex-A710 tuning; FD644/KGSL main/draw initial BO 32 KiB; oversized idle suballoc BO recycling limit 4x default; wide KGSL mmap offset; robust private-cache argv0 routing; optional bounded FD644 IR3 statistics; FD644/KGSL direct single UBO descriptor update; eight inline KGSL command objects per FD644 submit",
    "author": "StevenMXZ",
    "packageVersion": "18",
    "vendor": "Mesa",
    "driverVersion": f"Vulkan 1.4.{header_version}",
    "minApi": int(min_api),
    "libraryName": "libvulkan_freedreno.so",
}
Path(output).write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
PYMETA

    rm -f "$archive"
    (cd "$output_dir" && zip -9 -q "$archive" libvulkan_freedreno.so meta.json)
    "$NDK/llvm-readelf" -h -d -n "$output_dir/libvulkan_freedreno.so"
    unzip -tq "$archive"
    python3 -c 'import sys,zipfile; z=zipfile.ZipFile(sys.argv[1]); assert sorted(z.namelist()) == ["libvulkan_freedreno.so", "meta.json"]' "$archive"
    log "Gerado: $archive"
}

main() {
    check_deps
    prepare_workdir
    cd "$WORKDIR/mesa"

    log "Mesa: $(git rev-parse HEAD)"
    if [ "$EXPERIMENTAL_PATCHES" = 1 ]; then
        apply_unified_patches
    else
        log "Diagnostic baseline: upstream Mesa without experimental patches"
    fi
    apply_m55_gmem_tuning
    apply_m55_shader_cache
    apply_m55_pipeline_pool
    log "Build 12: upstream IR3 adaptive wavesize (wave64/wave128), no forced fragment waves"
    apply_android_ndk_fixes
    python3 "$REPO_ROOT/tests/m55_build13_cs.py" "$WORKDIR/mesa"
    python3 "$REPO_ROOT/tests/m55_build14_gmem.py" "$WORKDIR/mesa"
    python3 "$REPO_ROOT/tests/m55_build15_memory.py" "$WORKDIR/mesa"
    python3 "$REPO_ROOT/tests/m55_build16_ir3.py" "$WORKDIR/mesa"
    python3 "$REPO_ROOT/tests/m55_build17_ubo.py" "$WORKDIR/mesa"
    python3 "$REPO_ROOT/tests/m55_build18_submit.py" "$WORKDIR/mesa"
    git diff --check
    git diff --binary > "$WORKDIR/m55-build18.patch"
    python3 "$REPO_ROOT/tests/test_build16_cache.py" "$WORKDIR/mesa"
    build_android
    package_driver
}

main "$@"
