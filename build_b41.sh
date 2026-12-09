#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
# Build from a private staging directory; keep the B34 recipe and fingerprint
# script byte-identical. Only the audited wrapper runs after B34 fingerprinting.
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
test ! -e "$ROOT/dist"
cp "$ROOT/build_b34.sh" "$ROOT"/m55_b{23_gmem,24_trace,25_flight,28_bandwidth,31_bandwidth,32_adaptive,33_margin}.py "$STAGE/"
mkdir "$STAGE/docs"
cp "$ROOT/docs/m55-turnip-build34.md" "$STAGE/docs/"
cp "$ROOT/m55_b34_cache.py" "$STAGE/m55_b34_cache_original.py"
cp "$ROOT/m55_b35_rp_key.py" "$STAGE/m55_b35_rp_key_original.py"
cp "$ROOT/m55_b36_lookup.py" "$STAGE/m55_b36_lookup_original.py"
cp "$ROOT/m55_b37_gpu_timing.py" "$STAGE/m55_b37_gpu_timing_original.py"
cp "$ROOT/m55_b38_adaptive.py" "$STAGE/m55_b38_adaptive_original.py"
cp "$ROOT/m55_b39_dynamic.py" "$STAGE/m55_b39_dynamic_original.py"
cp "$ROOT/m55_b40_stability.py" "$STAGE/m55_b40_stability_original.py"
cp "$ROOT/m55_b41_admission.py" "$STAGE/m55_b34_cache.py"
export M55_B40_ORIGINAL="$STAGE/m55_b40_stability_original.py"
case "${M55_B41_PROFILE:-}" in smart|control) ;; *) echo "Invalid B41 profile" >&2; exit 1;; esac
export M55_B39_ORIGINAL="$STAGE/m55_b39_dynamic_original.py"
export M55_B38_ORIGINAL="$STAGE/m55_b38_adaptive_original.py"
export M55_B37_ORIGINAL="$STAGE/m55_b37_gpu_timing_original.py"
export M55_B36_ORIGINAL="$STAGE/m55_b36_lookup_original.py"
export M55_B35_ORIGINAL="$STAGE/m55_b35_rp_key_original.py"
export M55_B34_ORIGINAL="$STAGE/m55_b34_cache_original.py"
export M55_PROFILE=ccu-margin
bash "$STAGE/build_b34.sh"
cp "$STAGE/r3_recipe"/m55-b35-{rp-key.patch,key-test.cc,audit.json} "$STAGE/dist/"
cp "$STAGE/r3_recipe"/m55-b36-{lookup.patch,lookup-test.cc,audit.json} "$STAGE/dist/"
cp "$STAGE/r3_recipe"/m55-b37-{timing.patch,timing-test.cc,audit.json} "$STAGE/dist/"
cp "$STAGE/r3_recipe"/m55-b38-{adaptive.patch,adaptive-test.cc,audit.json} "$STAGE/dist/"
cp "$STAGE/r3_recipe"/m55-b39-{dynamic.patch,dynamic-test.cc,audit.json} "$STAGE/dist/"
cp "$STAGE/r3_recipe"/m55-b40-{stability.patch,stability-test.cc,audit.json} "$STAGE/dist/"
cp "$STAGE/r3_recipe"/m55-b41-{admission.patch,admission-test.cc,audit.json} "$STAGE/dist/"
cp "$ROOT/m55_b34_cache.py" "$STAGE/dist/m55_b34_cache_original.py"
cp "$ROOT/m55_b35_rp_key.py" "$ROOT/m55_b36_lookup.py" "$ROOT/m55_b37_gpu_timing.py" "$ROOT/m55_b38_adaptive.py" "$ROOT/m55_b39_dynamic.py" "$ROOT/m55_b40_stability.py" "$ROOT/m55_b41_admission.py" "$ROOT/build_b41.sh" "$ROOT/docs/m55-turnip-build41.md" "$STAGE/dist/"
python3 - "$STAGE/dist" <<'PY'
import hashlib,json,sys,zipfile
from pathlib import Path
d=Path(sys.argv[1])
expected="790babee11fa5b6c695c10230805c0b78507a871da91e2ae9759b7fb3aac06a1"
m=json.loads((d/"m55-cache-family.json").read_text())
a=json.loads((d/"m55-b35-audit.json").read_text())
assert m["cache_build_id"]==a["base_cache_build_id"]==expected
v=json.loads((d/"m55-b36-audit.json").read_text())
assert v["base_cache_build_id"]==expected
assert v["before_sha256"]==a["after_sha256"]
w=json.loads((d/"m55-b37-audit.json").read_text())
assert w["base_cache_build_id"]==expected
assert w["before_sha256"]==v["after_sha256"]
x=json.loads((d/"m55-b38-audit.json").read_text())
assert x["base_cache_build_id"]==expected
assert x["before_sha256"]==w["after_sha256"]
y=json.loads((d/"m55-b39-audit.json").read_text())
assert y["base_cache_build_id"]==expected
assert y["before_sha256"]==x["after_sha256"]
z40=json.loads((d/"m55-b40-audit.json").read_text())
assert z40["base_cache_build_id"]==expected
assert z40["before_sha256"]==y["after_sha256"]
assert z40["header_sha256"]==y["header_after_sha256"]
z41=json.loads((d/"m55-b41-audit.json").read_text())
assert z41["base_cache_build_id"]==expected
assert z41["before_sha256"]==z40["after_sha256"]
assert z41["header_sha256"]==z40["header_sha256"]
assert hashlib.sha256((d/"m55-b41-admission.patch").read_bytes()).hexdigest()==z41["patch_sha256"]
assert hashlib.sha256((d/"m55-b40-stability.patch").read_bytes()).hexdigest()==z40["patch_sha256"]
assert hashlib.sha256((d/"m55-b39-dynamic.patch").read_bytes()).hexdigest()==y["patch_sha256"]
assert hashlib.sha256((d/"m55-b38-adaptive.patch").read_bytes()).hexdigest()==x["patch_sha256"]
assert hashlib.sha256((d/"m55-b37-timing.patch").read_bytes()).hexdigest()==w["patch_sha256"]
assert hashlib.sha256((d/"m55-b36-lookup.patch").read_bytes()).hexdigest()==v["patch_sha256"]
assert hashlib.sha256((d/"m55_b34_cache_original.py").read_bytes()).hexdigest()==m["fingerprint_script_sha256"]
assert hashlib.sha256((d/"m55-b35-rp-key.patch").read_bytes()).hexdigest()==a["patch_sha256"]
old=d/"M55-Turnip-B34-ccu-margin.zip"
profile=z41["profile"]
assert profile in ("smart","control")
new=d/f"M55-Turnip-B41-{profile}.zip"
with zipfile.ZipFile(old) as z:
    data=z.read("libvulkan_freedreno.so")
    meta=json.loads(z.read("meta.json"))
meta.update(name=f"M55 Turnip B41 {profile}",packageVersion="41",
            description=meta["description"]+f"; B35 stack16 + B36 lookup + B37 timing + B41 {profile} measured admission; verified B34 cache family")
with zipfile.ZipFile(new,"w",zipfile.ZIP_DEFLATED,compresslevel=9) as z:
    z.writestr("meta.json",json.dumps(meta,indent=2)+"\n")
    z.writestr("libvulkan_freedreno.so",data)
with zipfile.ZipFile(new) as z:
    assert z.testzip() is None
    assert z.read("libvulkan_freedreno.so")==data
old.unlink()
(d/"SHA256SUMS").unlink()
print("PASS: B41 package and B34/B35/B36/B37/B38/B39/B40 cache lineage verified")
PY
(cd "$STAGE/dist" && sha256sum * > SHA256SUMS)
mv "$STAGE/dist" "$ROOT/dist"
