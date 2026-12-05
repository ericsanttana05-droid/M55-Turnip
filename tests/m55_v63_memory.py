#!/usr/bin/env python3
"""V6.3: targeted native compute submission isolation and range audit."""
from pathlib import Path
import subprocess
import tempfile
import sys

p = Path(sys.argv[1]) / "runtime/nvn/vulkan/exec.c"
s = p.read_text()
for before, after in [["static bool m55_legacy_qcom(void);\n","static bool m55_legacy_qcom(void);\n// V6.3: reject wrapped guest ranges without performing overflowing addition.\nstatic bool m55_v63_range_ok(uint64_t addr, uint64_t size, uint64_t base, uint64_t capacity) {\n    return addr >= base && size && addr - base < capacity && size <= capacity - (addr - base);\n}\n// A diagnostic selector for the specific recurring shader in game build 182.\n// A zero address disables isolation. Other shaders retain V6.1 scheduling.\nstatic bool m55_v63_target(bool native, bool copied, bool map, bool store, uint64_t code,\n                            uint64_t target, uint32_t gx, uint32_t gy, uint32_t gz,\n                            uint32_t lx, uint32_t ly, uint32_t lz) {\n    return native && copied && map && store && target && code == target &&\n           gx == 1 && gy == 1 && gz == 1 && lx == 32 && ly == 1 && lz == 1;\n}\n"],["            if (!a || !sz || a < HEAP_BASE || a - HEAP_BASE + sz > HEAP_MAX) continue;","            if (!m55_v63_range_ok(a, sz, HEAP_BASE, HEAP_MAX)) continue;"],["    vk_bc_shadows_resolve(NULL, NULL, NULL, 0);  // (BC textures drawn into: decoded before anything outside a pass reads them)\n#endif\n    VkCommandBuffer cb = vk_cmd();\n    bool chained = dchain && cb == dchain_cb && dchain_ok();","    vk_bc_shadows_resolve(NULL, NULL, NULL, 0);  // (BC textures drawn into: decoded before anything outside a pass reads them)\n#endif\n    bool m55_isolate = false;\n#ifdef __ANDROID__\n    if (m55_legacy_qcom()) {\n        static uint64_t target = 0x36f52e000ull;\n        static bool selected;\n        if (!selected) {\n            const char *e = getenv(\"LARECOMP_M55_ISOLATE_CS\");\n            if (e) target = strtoull(e, NULL, 16);\n            selected = true;\n            LOG(\"[M55 V6.3] isolated compute target=%llx (0=off)\\n\", (unsigned long long)target);\n        }\n        m55_isolate = m55_v63_target(true, atomic_load_explicit(&gcopy_mode, memory_order_relaxed),\n            cp->si->uses_gmem_map, cp->si->uses_gmem_store, cp->code_addr, target,\n            gx, gy, gz, cp->local[0], cp->local[1], cp->local[2]);\n        if (m55_isolate) {\n            dl_note(\"V6.3 isolate before cs=%llx\", (unsigned long long)cp->code_addr);\n            wait_why = \"M55 targeted compute before\";\n            renderer_flush();\n        }\n    }\n#endif\n    VkCommandBuffer cb = vk_cmd();\n    bool chained = dchain && cb == dchain_cb && dchain_ok();"],["    if (cp->si->uses_gmem_map && !cs_snapped && !gcopied) gfast_prepare(cb);\n    VkDescriptorSet ds = stage_set(&cp->p, cp->p.set_layout[0], 0, 5, cp->si, NULL, NULL, gx, gy, gz, NULL, NULL, NULL);","    if (cp->si->uses_gmem_map && !cs_snapped && !gcopied) gfast_prepare(cb);\n#ifdef __ANDROID__\n    if (m55_isolate) {\n        unsigned count = gmap_tab[GMAP_MAX * 4];\n        dl_note(\"V6.3 map cs=%llx entries=%u copy-range=%llu arena=%u\", (unsigned long long)cp->code_addr,\n                count, (unsigned long long)gc_size, (unsigned)(gc_span.buf == ga_buf && gc_size != 0));\n        for (int i = 0; i < 16; ++i) {\n            uint64_t a = st.sbuf[5][i].addr, sz = st.sbuf[5][i].size;\n            if (a || sz) dl_note(\"V6.3 sb%d guest=%llx len=%llx valid=%u\", i,\n                (unsigned long long)a, (unsigned long long)sz,\n                (unsigned)m55_v63_range_ok(a, sz, HEAP_BASE, HEAP_MAX));\n        }\n        for (unsigned i = 0; i < count && i < GMAP_MAX; ++i) {\n            uint64_t off = (uint64_t)gmap_tab[i * 4 + 2] * 4, len = gmap_tab[i * 4 + 1];\n            dl_note(\"V6.3 map%u guest=%x len=%llx off=%llx in-copy=%u\", i, gmap_tab[i * 4],\n                (unsigned long long)len, (unsigned long long)off,\n                (unsigned)(off <= gc_size && len <= gc_size - off));\n        }\n    }\n#endif\n    VkDescriptorSet ds = stage_set(&cp->p, cp->p.set_layout[0], 0, 5, cp->si, NULL, NULL, gx, gy, gz, NULL, NULL, NULL);"],["    dchain_cb = cb;\n}\n\n// ================================================================== draws","    dchain_cb = cb;\n    if (m55_isolate) {\n        // End the isolated dispatch, wait for real retirement, then let the normal\n        // gcopy_retire path expose its writes before subsequent GPU work.\n        dl_note(\"V6.3 isolate after cs=%llx\", (unsigned long long)cp->code_addr);\n        wait_why = \"M55 targeted compute after\";\n        renderer_flush();\n    }\n}\n\n// ================================================================== draws"],["            w[n].pBufferInfo = &bi[n];\n#ifdef __ANDROID__\n            if (!gmem_buf && b->binding != GFAST_BUFFER_INDEX && b->binding != GMISS_BUFFER_INDEX)","            w[n].pBufferInfo = &bi[n];\n#ifdef __ANDROID__\n            if (stage == 5 && st.program && m55_legacy_qcom() &&\n                st.program->stages[5].code_addr == 0x36f52e000ull)\n                dl_note(\"V6.3 descriptor binding=%u offset=%llu range=%llu\", (unsigned)b->binding,\n                        (unsigned long long)bi[n].offset, (unsigned long long)bi[n].range);\n            if (!gmem_buf && b->binding != GFAST_BUFFER_INDEX && b->binding != GMISS_BUFFER_INDEX)"],["enum { M55_V61_TRACE_COUNT = 256 };","enum { M55_V61_TRACE_COUNT = 512 };"]]:
    if s.count(before) != 1:
        raise RuntimeError("Unexpected V6.1 anchor: " + before)
    s = s.replace(before, after)
helpers = "// V6.3: reject wrapped guest ranges without performing overflowing addition.\nstatic bool m55_v63_range_ok(uint64_t addr, uint64_t size, uint64_t base, uint64_t capacity) {\n    return addr >= base && size && addr - base < capacity && size <= capacity - (addr - base);\n}\n// A diagnostic selector for the specific recurring shader in game build 182.\n// A zero address disables isolation. Other shaders retain V6.1 scheduling.\nstatic bool m55_v63_target(bool native, bool copied, bool map, bool store, uint64_t code,\n                            uint64_t target, uint32_t gx, uint32_t gy, uint32_t gz,\n                            uint32_t lx, uint32_t ly, uint32_t lz) {\n    return native && copied && map && store && target && code == target &&\n           gx == 1 && gy == 1 && gz == 1 && lx == 32 && ly == 1 && lz == 1;\n}\n"
assert helpers in s
assert 'if (dchain_env < 0) dchain_env = !getenv("LARECOMP_VK_DISPATCH_CHAIN")' in s
assert "limit = e && !strcmp(e, \"0\") ? 0 : 3;" in s
test = r"""
#include <assert.h>
int main(void) {
    assert(m55_v63_range_ok(100, 1, 100, 100));
    assert(m55_v63_range_ok(199, 1, 100, 100));
    assert(!m55_v63_range_ok(99, 1, 100, 100));
    assert(!m55_v63_range_ok(200, 1, 100, 100));
    assert(!m55_v63_range_ok(199, 2, 100, 100));
    assert(!m55_v63_range_ok(100, 0, 100, 100));
    assert(!m55_v63_range_ok(101, UINT64_MAX, 100, 100));
    uint64_t t = 0x36f52e000ull;
    assert(m55_v63_target(true,true,true,true,t,t,1,1,1,32,1,1));
    assert(!m55_v63_target(false,true,true,true,t,t,1,1,1,32,1,1));
    assert(!m55_v63_target(true,false,true,true,t,t,1,1,1,32,1,1));
    assert(!m55_v63_target(true,true,true,false,t,t,1,1,1,32,1,1));
    assert(!m55_v63_target(true,true,true,true,t,0,1,1,1,32,1,1));
    assert(!m55_v63_target(true,true,true,true,t+1,t,1,1,1,32,1,1));
    assert(!m55_v63_target(true,true,true,true,t,t,2,1,1,32,1,1));
    assert(!m55_v63_target(true,true,true,true,t,t,1,1,1,64,1,1));
    return 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    c = Path(tmp) / "test.c"
    exe = Path(tmp) / "test"
    c.write_text("#include <stdbool.h>\n#include <stdint.h>\n" + helpers + test)
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
p.write_text(s)
print("PASS: V6.3 range and compute selection policy, exact V6.1 anchors")
