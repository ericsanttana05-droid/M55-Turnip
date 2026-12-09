#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
test ! -e dist
case "$M55_B42_PROFILE" in
  lean) bash build_b36.sh ;;
  trace) bash build_b37.sh ;;
  *) echo "invalid B42 profile" >&2; exit 1 ;;
esac
python3 - "$M55_B42_PROFILE" <<'PY'
import hashlib,json,sys,zipfile
from pathlib import Path
d=Path("dist");profile=sys.argv[1]
expected="790babee11fa5b6c695c10230805c0b78507a871da91e2ae9759b7fb3aac06a1"
m=json.loads((d/"m55-cache-family.json").read_text())
v=json.loads((d/"m55-b36-audit.json").read_text())
assert m["cache_build_id"]==v["base_cache_build_id"]==expected
assert not any(d.glob("m55-b3[89]-audit.json"))
assert not any(d.glob("m55-b4[01]-audit.json"))
source=v["after_sha256"]
if profile=="trace":
    w=json.loads((d/"m55-b37-audit.json").read_text())
    assert w["before_sha256"]==source and w["base_cache_build_id"]==expected
    assert hashlib.sha256((d/"m55-b37-timing.patch").read_bytes()).hexdigest()==w["patch_sha256"]
    source=w["after_sha256"]
    old=d/"M55-Turnip-B37-gpu-timing.zip"
else:
    assert not (d/"m55-b37-audit.json").exists()
    old=d/"M55-Turnip-B36-rp-lookup.zip"
with zipfile.ZipFile(old) as z:
    assert z.testzip() is None
    binary=z.read("libvulkan_freedreno.so")
    meta=json.loads(z.read("meta.json"))
meta.update(name=f"M55 Turnip B42 {profile.title()}",packageVersion="42",
            description=meta["description"]+f"; B42 {profile}: audited recovery baseline without B38-B41")
new=d/f"M55-Turnip-B42-{profile}.zip"
with zipfile.ZipFile(new,"w",zipfile.ZIP_DEFLATED,compresslevel=9) as z:
    z.writestr("meta.json",json.dumps(meta,indent=2)+"\n")
    z.writestr("libvulkan_freedreno.so",binary)
with zipfile.ZipFile(new) as z:
    assert z.testzip() is None
    assert z.read("libvulkan_freedreno.so")==binary
old.unlink()
(d/"SHA256SUMS").unlink()
(d/"m55-b42-audit.json").write_text(json.dumps({
    "profile":profile,"base_cache_build_id":expected,
    "b36_source_sha256":v["after_sha256"],
    "final_autotune_source_sha256":source,
    "driver_sha256":hashlib.sha256(binary).hexdigest(),
    "b37_timestamp_sampling":profile=="trace",
    "b38_b41_adaptation":False,
    "scope":"rebuild exact existing B36/B37 sources; metadata-only repack"
},indent=2)+"\n")
print("PASS: B42 "+profile+" audited recovery baseline; identical packaged ELF")
PY
cp build_b42.sh docs/m55-turnip-build42.md dist/
(cd dist && sha256sum * > SHA256SUMS)
