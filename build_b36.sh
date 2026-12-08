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
cp "$ROOT/m55_b36_lookup.py" "$STAGE/m55_b34_cache.py"
export M55_B35_ORIGINAL="$STAGE/m55_b35_rp_key_original.py"
export M55_B34_ORIGINAL="$STAGE/m55_b34_cache_original.py"
export M55_PROFILE=ccu-margin
bash "$STAGE/build_b34.sh"
cp "$STAGE/r3_recipe"/m55-b35-{rp-key.patch,key-test.cc,audit.json} "$STAGE/dist/"
cp "$STAGE/r3_recipe"/m55-b36-{lookup.patch,lookup-test.cc,audit.json} "$STAGE/dist/"
cp "$ROOT/m55_b34_cache.py" "$STAGE/dist/m55_b34_cache_original.py"
cp "$ROOT/m55_b35_rp_key.py" "$ROOT/m55_b36_lookup.py" "$ROOT/build_b36.sh" "$ROOT/docs/m55-turnip-build36.md" "$STAGE/dist/"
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
assert hashlib.sha256((d/"m55-b36-lookup.patch").read_bytes()).hexdigest()==v["patch_sha256"]
assert hashlib.sha256((d/"m55_b34_cache_original.py").read_bytes()).hexdigest()==m["fingerprint_script_sha256"]
assert hashlib.sha256((d/"m55-b35-rp-key.patch").read_bytes()).hexdigest()==a["patch_sha256"]
old=d/"M55-Turnip-B34-ccu-margin.zip"
new=d/"M55-Turnip-B36-rp-lookup.zip"
with zipfile.ZipFile(old) as z:
    data=z.read("libvulkan_freedreno.so")
    meta=json.loads(z.read("meta.json"))
meta.update(name="M55 Turnip B36 RP Lookup",packageVersion="36",
            description=meta["description"]+"; B35 stack16 + B36 FD644 RP lookup; verified B34 cache family")
with zipfile.ZipFile(new,"w",zipfile.ZIP_DEFLATED,compresslevel=9) as z:
    z.writestr("meta.json",json.dumps(meta,indent=2)+"\n")
    z.writestr("libvulkan_freedreno.so",data)
with zipfile.ZipFile(new) as z:
    assert z.testzip() is None
    assert z.read("libvulkan_freedreno.so")==data
old.unlink()
(d/"SHA256SUMS").unlink()
print("PASS: B36 package and B34/B35 cache lineage verified")
PY
(cd "$STAGE/dist" && sha256sum * > SHA256SUMS)
mv "$STAGE/dist" "$ROOT/dist"
