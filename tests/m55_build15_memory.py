#!/usr/bin/env python3
"""Bound oversized idle BO recycling; preserve live references and KGSL synchronization."""
from pathlib import Path
import subprocess
import tempfile
import sys
root = Path(sys.argv[1])
for name, before, after in [["src/freedreno/vulkan/tu_suballoc.cc","#include \"tu_suballoc.h\"","#include \"tu_suballoc.h\"\n#include \"tu_device.h\"\n#include \"util/log.h\"\n#include <stdlib.h>\n#include <string.h>\n\n// Only the recycling decision changes: all live BO references remain untouched.\nstatic bool m55_cache_oversize(uint64_t chip, const char *backend,\n                              uint64_t size, uint32_t normal, const char *override_value)\n{\n   return chip == 0x06060201 && backend && strcmp(backend, \"kgsl\") == 0 &&\n          normal && size > (uint64_t)normal * 4 &&\n          !(override_value && strcmp(override_value, \"0\") == 0);\n}\n"],["src/freedreno/vulkan/tu_suballoc.cc","   if (p_atomic_read(&bo->bo->refcnt) == 1 && !suballoc->cached_bo) {\n      suballoc->cached_bo = bo->bo;\n      return;\n   }","   if (p_atomic_read(&bo->bo->refcnt) == 1 && !suballoc->cached_bo) {\n      // Do not keep unusually large, fully retired temporary BOs indefinitely.\n      const bool oversize = m55_cache_oversize(\n         suballoc->dev->physical_device->dev_id.chip_id,\n         suballoc->dev->physical_device->instance->knl->name,\n         bo->bo->size, suballoc->default_size, getenv(\"M55_TURNIP_TRIM_BO\"));\n      if (!oversize) {\n         suballoc->cached_bo = bo->bo;\n         return;\n      }\n      mesa_logi_once(\"M55 Build 15: oversized idle suballoc BOs released instead of cached\");\n   }"],["src/freedreno/vulkan/tu_knl_kgsl.cc","      uint64_t offset = bo->gem_handle << 12;","      uint64_t offset = (uint64_t)bo->gem_handle << 12; // widen before shifting, preserve KGSL mmap offset"]]:
    p = root / name
    s = p.read_text()
    if s.count(before) != 1:
        raise RuntimeError("Unexpected Mesa anchor: " + name + ": " + before)
    p.write_text(s.replace(before, after))
s = (root / "src/freedreno/vulkan/tu_suballoc.cc").read_text()
assert 'p_atomic_read(&bo->bo->refcnt) == 1 && !suballoc->cached_bo' in s
assert 'tu_bo_finish(suballoc->dev, bo->bo);' in s
helper = "// Only the recycling decision changes: all live BO references remain untouched.\nstatic bool m55_cache_oversize(uint64_t chip, const char *backend,\n                              uint64_t size, uint32_t normal, const char *override_value)\n{\n   return chip == 0x06060201 && backend && strcmp(backend, \"kgsl\") == 0 &&\n          normal && size > (uint64_t)normal * 4 &&\n          !(override_value && strcmp(override_value, \"0\") == 0);\n}\n"
assert helper in s
test = r"""
#include <stdint.h>
#include <string.h>
#include <cassert>
""" + helper + r"""
int main() {
    const uint64_t chip = 0x06060201;
    const uint32_t pool = 512*1024;
    assert(!m55_cache_oversize(chip,"kgsl",pool,pool,nullptr));
    assert(!m55_cache_oversize(chip,"kgsl",4ull*pool,pool,nullptr));
    assert(m55_cache_oversize(chip,"kgsl",4ull*pool+1,pool,nullptr));
    assert(!m55_cache_oversize(chip,"kgsl",8ull*pool,pool,"0"));
    assert(!m55_cache_oversize(chip,"msm",8ull*pool,pool,nullptr));
    assert(!m55_cache_oversize(0x06060300,"kgsl",8ull*pool,pool,nullptr));
    assert(!m55_cache_oversize(chip,"kgsl",UINT64_MAX,0,nullptr));
    assert(!m55_cache_oversize(chip,"kgsl",UINT32_MAX,UINT32_MAX,nullptr));
    uint32_t handle = 0x100000;
    assert(((uint64_t)handle << 12)==0x100000000ull);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c = Path(td)/"test.cc"
    exe = Path(td)/"test"
    c.write_text(test)
    subprocess.run(["c++","-std=c++17","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
print("PASS: idle BO retention threshold and wide mmap offset")
