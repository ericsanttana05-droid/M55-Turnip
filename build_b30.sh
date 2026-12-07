#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
: "${M55_PROFILE:?Select v39-a710-o2-flight}"
case "$M55_PROFILE" in v39-a710-o2-flight) ;; *) exit 2 ;; esac
export M55_PROFILE
RECIPE_SHA=1112e4ed3328905fad247baa3bbb35cc6e04940a
export MESA_COMMIT=2648b2059f1a412d64a8700dbbb75bbb4a768b0e
export VARIANT=a8xx-gen8
export BUILD_VERSION=30
RECIPE="$ROOT/v39_recipe"
DIST="$ROOT/dist"
mkdir -p "$DIST"
test ! -e "$RECIPE"
git init -q "$RECIPE"
git -C "$RECIPE" remote add origin https://github.com/StevenMXZ/Adreno-Tools-Drivers.git
git -C "$RECIPE" fetch --depth=1 origin "$RECIPE_SHA"
git -C "$RECIPE" checkout --detach FETCH_HEAD
test "$(git -C "$RECIPE" rev-parse HEAD)" = "$RECIPE_SHA"
# Release asset is an independent reference. Check its published digest.
curl --fail --location --retry 3 --output "$ROOT/v39-reference.zip" \
  https://github.com/StevenMXZ/Adreno-Tools-Drivers/releases/download/v39/Turnip_Gen8_V39.zip
echo "572e415c11b636ea2a4c4968c60a9b24e459302549c8ea38e814dbd07e40654d  $ROOT/v39-reference.zip" | sha256sum -c -
unzip -tq "$ROOT/v39-reference.zip"
# Preserve B29 recipe, A710 O2 and compatibility patches; apply B30 last.
cp "$ROOT/m55_b30_flight.py" "$RECIPE/"
python3 - "$RECIPE/build_turnip.sh" <<'PY'
from pathlib import Path
import sys, os
p=Path(sys.argv[1]); s=p.read_text()
# The pinned recipe references an obsolete directory name. All six files
# exist in patchsv3 in the same pinned Git tree. Verify before editing.
old='local dd="$REPO_ROOT/patches/Compatibility"'
new='local dd="$REPO_ROOT/patches/patchsv3"'
assert s.count(old)==1
for rel in (
    "scripts/a8xx_gpu_ids.py",
    "scripts/apply_a8xx_cat4_rpt.py",
    "scripts/process_heap_usage.py",
    "lrz/0001-tu-a8xx-lrz-reset-cntl-after-flush.patch",
    "nir/0001-nir-lower-explicit-io-keep-32bit-offset-wrap.patch",
    "fdl/0001-fdl-a8xx-buffer-num-elements.patch",
):
    assert (p.parent/"patches/patchsv3"/rel).is_file(), rel
s=s.replace(old,new,1)
p.write_text(s)
print("PASS: B30 recipe path repaired; all six compatibility files present")
if os.environ["M55_PROFILE"]=="v39-a710-o2-flight":
    anchor="endian = 'little'\nEOF"
    assert s.count(anchor)==2
    s=s.replace(anchor,"endian = 'little'\n\n[built-in options]\nc_args = ['-mtune=cortex-a710']\ncpp_args = ['-mtune=cortex-a710']\nEOF",1)
    anchor="-Dbuildtype=release"
    assert s.count(anchor)==1
    s=s.replace(anchor,anchor+" -Doptimization=2 -Db_lto=false",1)
    p.write_text(s)
anchor="    apply_android_ndk_fixes\n    build_android"
assert s.count(anchor)==1
s=s.replace(anchor, "    apply_android_ndk_fixes\n    python3 -B \"$REPO_ROOT/m55_b30_flight.py\" \"$PWD\"\n    build_android",1)
p.write_text(s)
PY
git -C "$RECIPE" diff --check
git -C "$RECIPE" diff --binary > "$DIST/recipe-adaptation.patch"
bash -n "$RECIPE/build_turnip.sh"
bash "$RECIPE/build_turnip.sh"
MESA="$RECIPE/turnip_workdir/mesa"
test "$(git -C "$MESA" rev-parse HEAD)" = "$MESA_COMMIT"
test -s "$MESA/m55-b30-flight.patch"
cp "$MESA/m55-b30-flight.patch" "$ROOT/m55_b30_flight.py" "$DIST/"
git -C "$MESA" add -N -- src include meson.build
git -C "$MESA" diff --binary -- src include meson.build > "$DIST/v39-mesa-source.patch"
git -C "$MESA" diff --stat > "$DIST/v39-mesa-changes.txt"
cp "$RECIPE/build_turnip.sh" "$DIST/v39-build-recipe.sh"
cp "$MESA/android-aarch64.txt" "$DIST/"
cp "$MESA/build-android-aarch64/meson-info/intro-buildoptions.json" "$DIST/"
python3 - "$MESA/build-android-aarch64" "$ROOT/v39-reference.zip" "$RECIPE/turnip_workdir" "$DIST" <<'PY'
import hashlib,json,os,re,struct,sys,zipfile
from pathlib import Path
build,reference,work,dist=map(Path,sys.argv[1:])
profile=os.environ["M55_PROFILE"]
options={x["name"]:x["value"] for x in json.loads((build/"meson-info/intro-buildoptions.json").read_text())}
cmds=json.loads((build/"compile_commands.json").read_text())
target=[x for x in cmds if re.search(r"aarch64-linux-android\d+-clang",x.get("command"," ".join(x.get("arguments",[])))) and "/freedreno/" in x["file"]]
assert target,"No Android Freedreno compile commands"
for x in target:
    c=x.get("command"," ".join(x.get("arguments",[])))
    if profile=="v39-a710-o2-flight":
        assert "-mtune=cortex-a710" in c and "-flto" not in c and "-ffast-math" not in c
        flags=re.findall(r"(?<!\S)-O(?:[0-3sgz]|fast)(?!\S)",c)
        assert flags and flags[-1]=="-O2",(x["file"],flags)
if profile=="v39-a710-o2-flight":
    assert str(options["optimization"])=="2" and options["b_lto"] is False
def read_zip(path):
    with zipfile.ZipFile(path) as z:
        assert sorted(z.namelist())==["libvulkan_freedreno.so","meta.json"]
        assert z.testzip() is None
        return z.read("libvulkan_freedreno.so"),json.loads(z.read("meta.json"))
def elf_info(data):
    assert data[:6]==b"\x7fELF\x02\x01" and struct.unpack_from("<H",data,18)[0]==183
    notes={}
    shoff=struct.unpack_from("<Q",data,40)[0]
    entsize,count=struct.unpack_from("<HH",data,58)
    for i in range(count):
        sh=struct.unpack_from("<IIQQQQIIQQ",data,shoff+i*entsize)
        if sh[1]!=7:continue
        off,end=sh[4],sh[4]+sh[5]
        while off+12<=end:
            namesz,descsz,typ=struct.unpack_from("<III",data,off);off+=12
            name=data[off:off+namesz].rstrip(b"\0");off+=(namesz+3)&~3
            desc=data[off:off+descsz];off+=(descsz+3)&~3
            if name==b"Android" and typ==1 and len(desc)>=68:
                notes["api"]=struct.unpack_from("<I",desc)[0]
                notes["ndk"]=desc[4:68].split(b"\0")[0].decode()
            if name==b"GNU" and typ==3:notes["build_id"]=desc.hex()
    return {"sha256":hashlib.sha256(data).hexdigest(),"bytes":len(data),**notes}
ref,refmeta=read_zip(reference)
zips=list(work.glob("Turnip_*.zip"));assert len(zips)==1,zips
data,meta=read_zip(zips[0])
original=elf_info(ref);candidate=elf_info(data)
assert candidate.get("ndk")=="r29" and candidate.get("api")==35,candidate
assert original["sha256"]=="398b838b5d0b82b46ba2a209f8c2bd47bf3245c1059d5eed950b1db342b5cb39"
assert candidate["sha256"]!="44b33a8c0497658346d13e9508bbb5bfabd7576c0c6d444ff52dd078d7714d5b", "B30 must differ from B29 O2"
meta.update(name="M55 Turnip B30 "+profile,packageVersion="30",
            description="V39 A710 O2 compute single-flight; Mesa 2648b2059f1a412d64a8700dbbb75bbb4a768b0e; recipe 1112e4ed3328905fad247baa3bbb35cc6e04940a; "+profile,
            author="StevenMXZ and Mesa contributors; M55 experimental build")
out=dist/("M55-Turnip-B30-"+profile+".zip")
with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED,compresslevel=9) as z:
    z.writestr("meta.json",json.dumps(meta,indent=2)+"\n")
    z.writestr("libvulkan_freedreno.so",data)
assert read_zip(out)[0]==data
audit={"profile":profile,"reference":original,"reference_meta":refmeta,
       "candidate":candidate,"binary_identical":data==ref,"candidate_meta":meta,
       "optimization":options["optimization"],"b_lto":options["b_lto"],
       "android_freedreno_commands":len(target),"sample":target[0]}
(dist/"v39-binary-audit.json").write_text(json.dumps(audit,indent=2)+"\n")
print("PASS: B30 ARM64 ZIP verified; binary identical to official V39:",data==ref)
print(json.dumps(audit,indent=2))
PY
cp "$ROOT/build_b30.sh" "$ROOT/docs/m55-turnip-build30.md" "$DIST/"
(cd "$DIST" && sha256sum * > SHA256SUMS)
