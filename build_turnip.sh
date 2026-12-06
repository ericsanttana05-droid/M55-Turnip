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
ANDROID_API="${ANDROID_API:-35}"
case "$ANDROID_API" in 28|35) ;; *) echo "Expected API 28 or 35" >&2; exit 1;; esac
MIN_API="$ANDROID_API"
MESA_COMMIT="c5ef4bdfabf2e1a76d5e41ab8e5d75ddbc121275"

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
    archive="$WORKDIR/M55-Turnip-B19-Clean-API${ANDROID_API}.zip"

    python3 - "$mesa_sha" "$header_version" "$MIN_API" "$output_dir/meta.json" <<'PYMETA'
import json
import sys
from pathlib import Path

commit, header_version, min_api, output = sys.argv[1:]
meta = {
    "schemaVersion": 1,
    "name": f"M55 Turnip B19 Clean API {min_api}",
    "description": f"Mesa {commit}; NDK r29 API {min_api}; upstream performance policy; Android build compatibility fixes only",
    "author": "M55-Turnip project (Mesa upstream)",
    "packageVersion": f"19-api{min_api}",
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
    [ "$(git rev-parse HEAD)" = "$MESA_COMMIT" ] || die "Unexpected Mesa revision"
    log "B19 Clean: Mesa $(git rev-parse HEAD), API $ANDROID_API, no M55 performance patches"
    apply_android_ndk_fixes
    git diff --check
    git diff --name-only > "$WORKDIR/changed-files.txt"
    python3 - "$WORKDIR/changed-files.txt" <<'PY'
import sys
from pathlib import Path
allowed = {"include/android_stub/cutils/native_handle.h", "src/util/u_gralloc/u_gralloc_fallback.c", "src/vulkan/runtime/vk_android.c", "meson.build"}
changed=set(Path(sys.argv[1]).read_text().splitlines())
assert changed <= allowed, changed-allowed
print("PASS: only allowlisted Android build compatibility files changed", sorted(changed))
PY
    git diff --binary > "$WORKDIR/m55-build19-api${ANDROID_API}.patch"
    build_android
    package_driver
    python3 - "$INSTALL_DIR/lib/libvulkan_freedreno.so" "$ANDROID_API" <<'PY'
import struct,sys
from pathlib import Path
data=Path(sys.argv[1]).read_bytes()
assert data[:6]==b"\x7fELF\x02\x01"
assert struct.unpack_from("<H",data,18)[0]==183
# Parse actual ELF64 SHT_NOTE sections to verify Android API and NDK.
shoff=struct.unpack_from("<Q",data,40)[0]
entsize,count=struct.unpack_from("<HH",data,58)
notes=[]
for i in range(count):
    sh=struct.unpack_from("<IIQQQQIIQQ",data,shoff+i*entsize)
    if sh[1]!=7: continue
    off,end=sh[4],sh[4]+sh[5]
    while off+12<=end:
        namesz,descsz,typ=struct.unpack_from("<III",data,off)
        off+=12
        name=data[off:off+namesz].rstrip(b"\0")
        off+=(namesz+3)&~3
        desc=data[off:off+descsz]
        off+=(descsz+3)&~3
        if name==b"Android" and typ==1: notes.append(desc)
assert len(notes)==1 and len(notes[0])>=68
assert struct.unpack_from("<I",notes[0])[0]==int(sys.argv[2]), notes[0][:4]
assert notes[0][4:68].split(b"\0")[0]==b"r29"
print("PASS: ARM64 ELF, Android API",sys.argv[2],"NDK r29")
PY
}

main "$@"
