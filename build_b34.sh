#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
: "${M55_PROFILE:?Select ccu25-control or ccu-margin}"
case "$M55_PROFILE" in ccu25-control|ccu-margin) ;; *) exit 2 ;; esac
export M55_PROFILE
RECIPE_SHA=4b796491db77b896852354e5484a0ac839e63adc
export MESA_COMMIT=c5ef4bdfabf2e1a76d5e41ab8e5d75ddbc121275
RECIPE="$ROOT/r3_recipe"
DIST="$ROOT/dist"
mkdir -p "$DIST"
test ! -e "$RECIPE"
git init -q "$RECIPE"
git -C "$RECIPE" remote add origin https://github.com/StevenMXZ/Adreno-Tools-Drivers.git
git -C "$RECIPE" fetch --depth=1 origin "$RECIPE_SHA"
git -C "$RECIPE" checkout --detach FETCH_HEAD
test "$(git -C "$RECIPE" rev-parse HEAD)" = "$RECIPE_SHA"
# Keep upstream patch order and SDK36, but select compiler target 35
# matching the uploaded original R3 ELF. No extra M55 performance patches.
python3 - "$RECIPE/build_turnip.sh" <<'PY'
from pathlib import Path
import sys,os
p=Path(sys.argv[1])
s=p.read_text()
old='''    local cver=36
    [ -f "$NDK/aarch64-linux-android${cver}-clang" ] || cver=35
    [ -f "$NDK/aarch64-linux-android${cver}-clang" ] || cver=34'''
assert s.count(old)==1
s=s.replace(old,'    local cver=35')
assert s.count('MIN_API=28')==1
s=s.replace('MIN_API=28','MIN_API=35')
# Apply CPU scheduling tuning ONLY to the Android cross compiler, not native tools.
# No -march or -mcpu expansion, fast-math or unsafe aliasing flags.
profile=os.environ["M55_PROFILE"]
anchor="endian = 'little'\nEOF"
assert s.count(anchor)==2
s=s.replace(anchor, "endian = 'little'\n\n[built-in options]\nc_args = ['-mtune=cortex-a710']\ncpp_args = ['-mtune=cortex-a710']\nEOF",1)
anchor="        -Dbuildtype=release "
assert s.count(anchor)==1
extra="        -Db_lto=false \\\n        -Doptimization=2 \\\n        -Db_ndebug=true \\\n        -Dtu-build-id=\"$M55_CACHE_ID\" \\\n"
line=anchor+"\\\n"
assert s.count(line)==1
s=s.replace(line, line+extra,1)
# Apply the local policy after all original R3 patches and Android fixes.
anchor="    apply_android_ndk_fixes\n    build_android"
assert s.count(anchor)==1
s=s.replace(anchor,"    apply_android_ndk_fixes\n    python3 -B \"$REPO_ROOT/m55_b23_gmem.py\" \"$PWD\" gmem12\n    python3 -B \"$REPO_ROOT/m55_b24_trace.py\" \"$PWD\"\n    python3 -B \"$REPO_ROOT/m55_b25_flight.py\" \"$PWD\"\n    python3 -B \"$REPO_ROOT/m55_b28_bandwidth.py\" \"$PWD\"\n    python3 -B \"$REPO_ROOT/m55_b31_bandwidth.py\" \"$PWD\" ccu50\n    python3 -B \"$REPO_ROOT/m55_b32_adaptive.py\" \"$PWD\" ccu25\n    python3 -B \"$REPO_ROOT/m55_b33_margin.py\" \"$PWD\" \"$M55_PROFILE\"\n    M55_CACHE_ID=$(python3 -B \"$REPO_ROOT/m55_b34_cache.py\" \"$PWD\" \"$NDK\" \"$REPO_ROOT/build_turnip.sh\" \"$REPO_ROOT/m55-cache-family.json\" \"$M55_PROFILE\")\n    export M55_CACHE_ID\n    build_android",1)
p.write_text(s)
PY
cp "$ROOT/m55_b23_gmem.py" "$ROOT/m55_b24_trace.py" "$ROOT/m55_b25_flight.py" "$ROOT/m55_b28_bandwidth.py" "$ROOT/m55_b31_bandwidth.py" "$ROOT/m55_b32_adaptive.py" "$ROOT/m55_b33_margin.py" "$ROOT/m55_b34_cache.py" "$RECIPE/"
git -C "$RECIPE" diff --check
git -C "$RECIPE" diff --binary > "$DIST/r3-recipe-adaptation.patch"
bash -n "$RECIPE/build_turnip.sh"
bash "$RECIPE/build_turnip.sh"
WORK="$RECIPE/turnip_workdir"
MESA="$WORK/mesa"
test "$(git -C "$MESA" rev-parse HEAD)" = "$MESA_COMMIT"
# Capture tracked modifications and added source files (not build outputs).
git -C "$MESA" add -N -- src include meson.build
# The dedicated patcher verifies exactly three source anchors and captures its own delta.
test -s "$MESA/m55-b23-policy.patch"
cp "$MESA/m55-b23-policy.patch" "$DIST/"
cp "$ROOT/m55_b23_gmem.py" "$ROOT/m55_b24_trace.py" "$DIST/"
test -s "$MESA/m55-b24-trace.patch"
cp "$MESA/m55-b24-trace.patch" "$DIST/"
test -s "$MESA/m55-b25-flight.patch"
cp "$MESA/m55-b25-flight.patch" "$ROOT/m55_b25_flight.py" "$DIST/"
test -s "$MESA/m55-b28-bandwidth.patch"
cp "$MESA/m55-b28-bandwidth.patch" "$ROOT/m55_b28_bandwidth.py" "$DIST/"
test -s "$MESA/m55-b31-bandwidth.patch"
cp "$MESA/m55-b31-bandwidth.patch" "$ROOT/m55_b31_bandwidth.py" "$DIST/"
test -s "$MESA/m55-b32-adaptive.patch"
cp "$MESA/m55-b32-adaptive.patch" "$ROOT/m55_b32_adaptive.py" "$DIST/"
test -s "$MESA/m55-b33-margin.patch"
cp "$MESA/m55-b33-margin.patch" "$ROOT/m55_b33_margin.py" "$DIST/"
cp "$RECIPE/m55-cache-family.json" "$ROOT/m55_b34_cache.py" "$DIST/"
test -s "$MESA/m55-b34-cache.patch"
cp "$MESA/m55-b34-cache.patch" "$DIST/"
git -C "$MESA" diff HEAD --binary -- src include meson.build > "$DIST/b34-mesa-source.patch"
git -C "$MESA" diff HEAD --stat > "$DIST/b34-mesa-changes.txt"
cp "$RECIPE/build_turnip.sh" "$DIST/r3-build-recipe.sh"
cp "$RECIPE/CREDITS.md" "$DIST/R3-CREDITS.md"
cp "$MESA/build-android-aarch64/meson-info/intro-buildoptions.json" "$DIST/"
cp "$MESA/android-aarch64.txt" "$DIST/"
# Audit the actual Android compile commands; native build tools are excluded.
python3 - "$MESA/build-android-aarch64" "$DIST" <<'PY'
import json,os,sys
from pathlib import Path
build,dist=map(Path,sys.argv[1:])
cmds=json.loads((build/"compile_commands.json").read_text())
target=[x for x in cmds if "aarch64-linux-android35-clang" in x.get("command"," ".join(x.get("arguments",[]))) and "/freedreno/" in x["file"]]
assert target, "no Android Freedreno compiler commands"
for x in target:
    c=x.get("command"," ".join(x.get("arguments",[])))
    assert "-mtune=cortex-a710" in c, x["file"]
    assert "-ffast-math" not in c, x["file"]
    assert "-flto" not in c, x["file"]
    import re
    flags=re.findall(r"(?<!\S)-O(?:[0-3sgz]|fast)(?!\S)",c)
    assert flags and flags[-1]=="-O2", (x["file"],flags)
options={x["name"]:x["value"] for x in json.loads((build/"meson-info/intro-buildoptions.json").read_text())}
assert options["b_lto"] is False
assert str(options["optimization"])=="2"
assert options["b_ndebug"]=="true"
family=json.loads((dist/"m55-cache-family.json").read_text())
assert options["tu-build-id"]==family["cache_build_id"], (options["tu-build-id"],family)
assert len(family["cache_build_id"])==64
print("PASS: B34 configured shared cache build ID",family["cache_build_id"])
(dist/"m55-compiler-audit.json").write_text(json.dumps({"profile":os.environ["M55_PROFILE"],"freedreno_target_commands":len(target),"sample":target[0],"b_lto":options["b_lto"],"b_lto_mode":options.get("b_lto_mode"),"optimization":options.get("optimization")},indent=2)+"\n")
PY
python3 - "$WORK/install/lib" "$DIST" <<'PY'
import hashlib,json,struct,sys,zipfile,os
from pathlib import Path
lib,dist=map(Path,sys.argv[1:])
data=(lib/"libvulkan_freedreno.so").read_bytes()
assert data[:6]==b"\x7fELF\x02\x01" and struct.unpack_from("<H",data,18)[0]==183
shoff=struct.unpack_from("<Q",data,40)[0]
entsize,count=struct.unpack_from("<HH",data,58)
notes=[]
for i in range(count):
    sh=struct.unpack_from("<IIQQQQIIQQ",data,shoff+i*entsize)
    if sh[1]!=7:continue
    off,end=sh[4],sh[4]+sh[5]
    while off+12<=end:
        namesz,descsz,typ=struct.unpack_from("<III",data,off)
        off+=12
        name=data[off:off+namesz].rstrip(b"\0")
        off+=(namesz+3)&~3
        desc=data[off:off+descsz]
        off+=(descsz+3)&~3
        if name==b"Android" and typ==1:notes.append(desc)
assert len(notes)==1 and len(notes[0])>=68
assert struct.unpack_from("<I",notes[0])[0]==35
assert notes[0][4:68].split(b"\0")[0]==b"r29"
meta=json.loads((lib/"meta.json").read_text())
profile=os.environ["M55_PROFILE"]
meta.update(name="M55 Turnip B34 "+profile,packageVersion="34",minApi=35,
            author="StevenMXZ and Mesa contributors; M55 experimental build",
            description="Mesa c5ef4bdfabf2e1a76d5e41ab8e5d75ddbc121275; StevenMXZ v40; API35 SDK36; -mtune=cortex-a710; profile "+profile)
p=dist/("M55-Turnip-B34-"+profile+".zip")
with zipfile.ZipFile(p,"w",zipfile.ZIP_DEFLATED,compresslevel=9) as z:
    z.writestr("meta.json",json.dumps(meta,indent=2)+"\n")
    z.writestr("libvulkan_freedreno.so",data)
with zipfile.ZipFile(p) as z:
    assert sorted(z.namelist())==["libvulkan_freedreno.so","meta.json"] and z.testzip() is None
ref="4d09d8615018c431896d192fff3fdd770356626e4e2273451df8829e6f637864"
sha=hashlib.sha256(data).hexdigest()
(dist/"binary-comparison.json").write_text(json.dumps({"reference_r3_library_sha256":ref,"rebuilt_library_sha256":sha,"identical":sha==ref,"compiler_api":35,"platform_sdk":36,"ndk":"r29"},indent=2)+"\n")
print("PASS: B34 ARM64 API35 NDK r29, ZIP validated; binary identical to uploaded R3:",sha==ref)
PY
cp "$ROOT/build_b34.sh" "$DIST/"
cp "$ROOT/docs/m55-turnip-build34.md" "$DIST/"
(cd "$DIST" && sha256sum * > SHA256SUMS)
