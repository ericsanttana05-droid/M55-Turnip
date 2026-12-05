#!/usr/bin/env python3
"""Transfer efficiency experiment on the V7.1 renderer; retain every dirty page."""
from pathlib import Path
import subprocess
import tempfile
import sys
p = Path(sys.argv[1]) / "runtime/nvn/vulkan/exec.c"
s = p.read_text()
for before, after in [["static uint64_t stat_upload_bytes;","static uint64_t stat_upload_bytes;\nstatic bool m55_v72_transfer_on(void) {\n#ifdef __ANDROID__\n    extern bool vk_driver_is_turnip(void);\n    static int enabled = -1;\n    if (enabled < 0) {\n        const char *e = getenv(\"LARECOMP_M55_TRANSFER_OPT\");\n        enabled = vk_driver_is_turnip() && (!e || atoi(e) != 0);\n    }\n    return enabled;\n#else\n    return false;\n#endif\n}\nstatic _Atomic uint64_t m55_v72_vertex_bytes, m55_v72_vertex_clean, m55_v72_vertex_full;\nstatic _Atomic uint64_t m55_v72_arena_bytes, m55_v72_arena_reused;\n"],["    uint64_t len = e->hi - e->lo;\n    VkCommandBuffer barrier_cb = VK_NULL_HANDLE;\n    for (uint64_t b = 0; b < len;) {","    uint64_t len = e->hi - e->lo;\n    const bool fast_scan = m55_v72_transfer_on();\n    VkCommandBuffer barrier_cb = VK_NULL_HANDLE;\n    for (uint64_t b = 0; b < len;) {\n        if (fast_scan && len - b >= 4096 && !memcmp(g + b, e->shadow + b, 4096)) { b += 4096; continue; }"],["    if (reuse && cache[slot].valid && cache[slot].seq == seq && cache[slot].gen == gcopy_gen &&\n        cache[slot].at == at && cache[slot].size == size && !memcmp(ga_ptr + cache[slot].off, src, size))\n        return cache[slot].off;","    if (reuse && cache[slot].valid && cache[slot].seq == seq && cache[slot].gen == gcopy_gen &&\n        cache[slot].at == at && cache[slot].size == size && !memcmp(ga_ptr + cache[slot].off, src, size)) {\n        atomic_fetch_add_explicit(&m55_v72_arena_reused, size, memory_order_relaxed);\n        return cache[slot].off;\n    }"],["    ga_wrote(off, size);\n    cache[slot].at = at;","    ga_wrote(off, size);\n    atomic_fetch_add_explicit(&m55_v72_arena_bytes, size, memory_order_relaxed);\n    cache[slot].at = at;"],["void vc_flush(void) {\n    if (!vc_npend) return;","// Identical dirty-page selection; a larger bounded region list avoids some full-range fallbacks.\nstatic int m55_v72_regions(const uint32_t *page_gen, uint32_t gen, uint64_t lo, uint64_t hi,\n                           uint64_t page, VkBufferCopy *cp, int cap, bool *full) {\n    int nc = 0;\n    *full = false;\n    for (uint64_t p = lo / page; p < hi / page; p++) {\n        if (gen && page_gen[p] <= gen) continue;\n        uint64_t o = p * page;\n        if (nc && cp[nc - 1].srcOffset + cp[nc - 1].size == o) {\n            cp[nc - 1].size += page; continue;\n        }\n        if (nc == cap) {\n            cp[0] = (VkBufferCopy){lo, 0, hi - lo};\n            *full = true;\n            return 1;\n        }\n        cp[nc++] = (VkBufferCopy){o, o - lo, page};\n    }\n    return nc;\n}\n\nvoid vc_flush(void) {\n    if (!vc_npend) return;"],["    prof_vc_scan_ns += SDL_GetTicksNS() - t0;\n    VkCommandBuffer cb = vk_upload_cmd();\n    for (int i = 0; i < vc_npend; i++) {\n        VcEnt *e = &vc_tab[vc_pend[i]];\n        VkBufferCopy cp[64];\n        int nc = 0;\n        for (uint64_t p = e->lo / VC_PAGE; p < e->hi / VC_PAGE; p++) {\n            if (e->gen && vc_page_gen[p] <= e->gen) continue;\n            uint64_t o = p * VC_PAGE;\n            if (nc && cp[nc - 1].srcOffset + cp[nc - 1].size == o) { cp[nc - 1].size += VC_PAGE; continue; }\n            if (nc == 64) { nc = 1; cp[0] = (VkBufferCopy){e->lo, 0, e->hi - e->lo}; break; }  // (scattered: the whole range)\n            cp[nc++] = (VkBufferCopy){o, o - e->lo, VC_PAGE};\n        }","    prof_vc_scan_ns += SDL_GetTicksNS() - t0;\n    const bool transfer_opt = m55_v72_transfer_on();\n    VkCommandBuffer cb = transfer_opt ? VK_NULL_HANDLE : vk_upload_cmd();\n    uint64_t copied = 0, clean = 0, full = 0;\n    for (int i = 0; i < vc_npend; i++) {\n        VcEnt *e = &vc_tab[vc_pend[i]];\n        VkBufferCopy cp[128];\n        bool whole;\n        int nc = m55_v72_regions(vc_page_gen, e->gen, e->lo, e->hi, VC_PAGE,\n                                 cp, transfer_opt ? 128 : 64, &whole);\n        if (!nc) clean++;\n        if (whole) full++;\n        if (nc && !cb) cb = vk_upload_cmd();\n        for (int k = 0; k < nc; k++) copied += cp[k].size;"],["        e->gen = g;\n    }\n    vc_npend = 0;\n}","        e->gen = g;\n    }\n    atomic_fetch_add_explicit(&m55_v72_vertex_bytes, copied, memory_order_relaxed);\n    atomic_fetch_add_explicit(&m55_v72_vertex_clean, clean, memory_order_relaxed);\n    atomic_fetch_add_explicit(&m55_v72_vertex_full, full, memory_order_relaxed);\n    vc_npend = 0;\n}"],["    int compiles = atomic_exchange(&stat_compiles, 0);","    uint64_t vbytes = atomic_exchange_explicit(&m55_v72_vertex_bytes, 0, memory_order_relaxed);\n    uint64_t vclean = atomic_exchange_explicit(&m55_v72_vertex_clean, 0, memory_order_relaxed);\n    uint64_t vfull = atomic_exchange_explicit(&m55_v72_vertex_full, 0, memory_order_relaxed);\n    uint64_t abytes = atomic_exchange_explicit(&m55_v72_arena_bytes, 0, memory_order_relaxed);\n    uint64_t areuse = atomic_exchange_explicit(&m55_v72_arena_reused, 0, memory_order_relaxed);\n    if (vbytes || vclean || vfull || abytes || areuse)\n        LOG(\"[M55 V7.2] vertex copies %.1f MiB clean ranges %llu full fallbacks %llu; arena ring copies %.1f MiB reused %.1f MiB\\n\",\n            vbytes / 1048576.0, (unsigned long long)vclean, (unsigned long long)vfull, abytes / 1048576.0, areuse / 1048576.0);\n    int compiles = atomic_exchange(&stat_compiles, 0);"]]:
    if s.count(before) != 1:
        raise RuntimeError("Unexpected V7.1 anchor: " + before)
    s = s.replace(before, after)
helper = "// Identical dirty-page selection; a larger bounded region list avoids some full-range fallbacks.\nstatic int m55_v72_regions(const uint32_t *page_gen, uint32_t gen, uint64_t lo, uint64_t hi,\n                           uint64_t page, VkBufferCopy *cp, int cap, bool *full) {\n    int nc = 0;\n    *full = false;\n    for (uint64_t p = lo / page; p < hi / page; p++) {\n        if (gen && page_gen[p] <= gen) continue;\n        uint64_t o = p * page;\n        if (nc && cp[nc - 1].srcOffset + cp[nc - 1].size == o) {\n            cp[nc - 1].size += page; continue;\n        }\n        if (nc == cap) {\n            cp[0] = (VkBufferCopy){lo, 0, hi - lo};\n            *full = true;\n            return 1;\n        }\n        cp[nc++] = (VkBufferCopy){o, o - lo, page};\n    }\n    return nc;\n}\n"
assert helper in s
test = r"""
#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
#include <string.h>
typedef struct { uint64_t srcOffset, dstOffset, size; } VkBufferCopy;
""" + helper + r"""
int main(void) {
    uint32_t pages[512] = {0};
    VkBufferCopy cp[128];
    bool full;
    assert(m55_v72_regions(pages,1,0,512*4096ull,4096,cp,128,&full)==0 && !full);
    assert(m55_v72_regions(pages,0,4096,512*4096ull,4096,cp,128,&full)==1 && !full);
    assert(cp[0].srcOffset==4096 && cp[0].dstOffset==0 && cp[0].size==511*4096ull);
    for (int i=0;i<200;i+=2) pages[i]=2;
    assert(m55_v72_regions(pages,1,0,512*4096ull,4096,cp,64,&full)==1 && full);
    assert(cp[0].size==512*4096ull);
    assert(m55_v72_regions(pages,1,0,512*4096ull,4096,cp,128,&full)==100 && !full);
    for (int i=0;i<100;i++) assert(cp[i].srcOffset==(uint64_t)i*8192 && cp[i].size==4096);
    for (int i=0;i<512;i+=2) pages[i]=2;
    assert(m55_v72_regions(pages,1,0,512*4096ull,4096,cp,128,&full)==1 && full);
    assert(cp[0].size==512*4096ull);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"test.c"
    exe=Path(td)/"test"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
print("PASS: dirty range merge, clean range, capacity fallback and full coverage")
