#!/usr/bin/env python3
"""Submission-local descriptor and zero-uniform reuse. No new cross-submit lifetime."""
from pathlib import Path
import subprocess
import tempfile
import sys
p = Path(sys.argv[1]) / "runtime/nvn/vulkan/exec.c"
s = p.read_text()
for before, after in [["static uint64_t stat_pipe_binds, stat_set_binds;","static uint64_t stat_pipe_binds, stat_set_binds;\n#ifdef __ANDROID__\nstatic bool m55_v73_desc_on(void) {\n    extern bool vk_driver_is_turnip(void);\n    static int enabled = -1;\n    if (enabled < 0) {\n        const char *e = getenv(\"LARECOMP_M55_DESCRIPTOR_OPT\");\n        enabled = vk_driver_is_turnip() && (!e || atoi(e) != 0);\n    }\n    return enabled;\n}\n// Submission-local descriptor keys: retain the existing pair of independent hashes.\ntypedef struct { uint64_t seq, h1, h2; } M55SetKey;\nstatic int m55_v73_way(const M55SetKey keys[2], int ways, uint64_t seq, uint64_t h1, uint64_t h2, bool *hit) {\n    int stale = -1;\n    for (int i = 0; i < ways; i++) {\n        if (keys[i].seq == seq && keys[i].h1 == h1 && keys[i].h2 == h2) {\n            *hit = true; return i;\n        }\n        if (stale < 0 && keys[i].seq != seq) stale = i;\n    }\n    *hit = false;\n    return stale >= 0 ? stale : ways - 1;\n}\nstatic bool m55_v73_zero_ok(uint64_t cached_seq, uint64_t cached_size, uint64_t seq, uint64_t size) {\n    return cached_seq == seq && size && cached_size >= size;\n}\nstatic _Atomic uint64_t m55_v73_set_hits, m55_v73_set_misses, m55_v73_second_hits;\nstatic _Atomic uint64_t m55_v73_zero_saved, m55_v73_zero_uploaded, m55_v73_guest_bytes;\n#endif\n"],["    if (!r.addr) return ubo_span(vk_transient_copy(zeros, size, 256), size);","    if (!r.addr) {\n#ifdef __ANDROID__\n        // Uniform buffers are read-only. Share a zero-filled span only while its submission is live.\n        if (m55_v73_desc_on() && size <= sizeof zeros) {\n            static uint64_t zero_seq, zero_size;\n            static VkSpan zero_span;\n            uint64_t seq = vk_pending_seq();\n            if (m55_v73_zero_ok(zero_seq, zero_size, seq, size)) {\n                atomic_fetch_add_explicit(&m55_v73_zero_saved, size, memory_order_relaxed);\n                return ubo_span(zero_span, size);\n            }\n            VkSpan sp = vk_transient_copy(zeros, size, 256);\n            zero_seq = seq; zero_size = size; zero_span = sp;\n            atomic_fetch_add_explicit(&m55_v73_zero_uploaded, size, memory_order_relaxed);\n            return ubo_span(sp, size);\n        }\n#endif\n        return ubo_span(vk_transient_copy(zeros, size, 256), size);\n    }"],["    stat_cb_copied += size;\n    gcopy[slot].addr = addr;","    stat_cb_copied += size;\n#ifdef __ANDROID__\n    atomic_fetch_add_explicit(&m55_v73_guest_bytes, size, memory_order_relaxed);\n#endif\n    gcopy[slot].addr = addr;"],["        static struct { uint64_t seq, h1, h2; VkDescriptorSet ds; } cache[4096];\n        uint64_t seq = vk_pending_seq();\n        uint32_t slot = (uint32_t)(h1 ^ (h1 >> 32)) & 4095;\n        if (!off && cache[slot].seq == seq && cache[slot].h1 == h1 && cache[slot].h2 == h2) {\n            prof_set_hits++;\n            return cache[slot].ds;\n        }\n        prof_set_miss++;","        static struct { M55SetKey keys[2]; VkDescriptorSet ds[2]; } cache[4096];\n        uint64_t seq = vk_pending_seq();\n        uint32_t slot = (uint32_t)(h1 ^ (h1 >> 32)) & 4095;\n        int ways = m55_v73_desc_on() ? 2 : 1;\n        bool hit;\n        int way = m55_v73_way(cache[slot].keys, ways, seq, h1, h2, &hit);\n        if (!off && hit) {\n            prof_set_hits++;\n            atomic_fetch_add_explicit(&m55_v73_set_hits, 1, memory_order_relaxed);\n            if (way == 1) atomic_fetch_add_explicit(&m55_v73_second_hits, 1, memory_order_relaxed);\n            VkDescriptorSet result = cache[slot].ds[way];\n            // Keep most-recent in way 0, so a miss can evict way 1.\n            if (way == 1) {\n                cache[slot].keys[1] = cache[slot].keys[0];\n                cache[slot].ds[1] = cache[slot].ds[0];\n                cache[slot].keys[0] = (M55SetKey){seq, h1, h2};\n                cache[slot].ds[0] = result;\n            }\n            return result;\n        }\n        prof_set_miss++;\n        atomic_fetch_add_explicit(&m55_v73_set_misses, 1, memory_order_relaxed);"],["        cache[slot].seq = seq, cache[slot].h1 = h1, cache[slot].h2 = h2, cache[slot].ds = ds;","        if (ways == 2 && way != 0) {\n            cache[slot].keys[1] = cache[slot].keys[0];\n            cache[slot].ds[1] = cache[slot].ds[0];\n        }\n        cache[slot].keys[0] = (M55SetKey){seq, h1, h2};\n        cache[slot].ds[0] = ds;"],["    int compiles = atomic_exchange(&stat_compiles, 0);","#ifdef __ANDROID__\n    uint64_t dh = atomic_exchange_explicit(&m55_v73_set_hits, 0, memory_order_relaxed);\n    uint64_t dm = atomic_exchange_explicit(&m55_v73_set_misses, 0, memory_order_relaxed);\n    uint64_t d2 = atomic_exchange_explicit(&m55_v73_second_hits, 0, memory_order_relaxed);\n    uint64_t zs = atomic_exchange_explicit(&m55_v73_zero_saved, 0, memory_order_relaxed);\n    uint64_t zu = atomic_exchange_explicit(&m55_v73_zero_uploaded, 0, memory_order_relaxed);\n    uint64_t gb = atomic_exchange_explicit(&m55_v73_guest_bytes, 0, memory_order_relaxed);\n    if (dh || dm || zs || zu || gb)\n        LOG(\"[M55 V7.3] descriptor hits %llu misses %llu second-way %llu; zero UBO saved %.2f MiB uploaded %.2f MiB; guest copies %.1f MiB\\n\",\n            (unsigned long long)dh, (unsigned long long)dm, (unsigned long long)d2, zs / 1048576.0, zu / 1048576.0, gb / 1048576.0);\n#endif\n    int compiles = atomic_exchange(&stat_compiles, 0);"]]:
    if s.count(before) != 1:
        raise RuntimeError("Unexpected V7.2 anchor: " + before)
    s = s.replace(before, after)
helper = "// Submission-local descriptor keys: retain the existing pair of independent hashes.\ntypedef struct { uint64_t seq, h1, h2; } M55SetKey;\nstatic int m55_v73_way(const M55SetKey keys[2], int ways, uint64_t seq, uint64_t h1, uint64_t h2, bool *hit) {\n    int stale = -1;\n    for (int i = 0; i < ways; i++) {\n        if (keys[i].seq == seq && keys[i].h1 == h1 && keys[i].h2 == h2) {\n            *hit = true; return i;\n        }\n        if (stale < 0 && keys[i].seq != seq) stale = i;\n    }\n    *hit = false;\n    return stale >= 0 ? stale : ways - 1;\n}\nstatic bool m55_v73_zero_ok(uint64_t cached_seq, uint64_t cached_size, uint64_t seq, uint64_t size) {\n    return cached_seq == seq && size && cached_size >= size;\n}\n"
assert helper in s
test = r"""
#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
""" + helper + r"""
int main(void) {
    M55SetKey keys[2] = {{0}};
    bool hit;
    assert(m55_v73_way(keys,2,1,5,7,&hit)==0 && !hit);
    keys[0]=(M55SetKey){1,5,7};
    assert(m55_v73_way(keys,2,1,5,7,&hit)==0 && hit);
    assert(m55_v73_way(keys,2,1,5,8,&hit)==1 && !hit);
    keys[1]=(M55SetKey){1,5,7}; keys[0]=(M55SetKey){1,5,8};
    assert(m55_v73_way(keys,2,1,5,7,&hit)==1 && hit);
    assert(m55_v73_way(keys,1,1,5,7,&hit)==0 && !hit);
    assert(m55_v73_way(keys,2,2,5,7,&hit)==0 && !hit);
    assert(m55_v73_way(keys,2,1,9,9,&hit)==1 && !hit);
    assert(m55_v73_zero_ok(2,4096,2,4096));
    assert(m55_v73_zero_ok(2,4096,2,16));
    assert(!m55_v73_zero_ok(2,4096,3,16));
    assert(!m55_v73_zero_ok(2,4096,2,4097));
    assert(!m55_v73_zero_ok(2,4096,2,0));
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"policy.c"; exe=Path(td)/"policy"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
print("PASS: submission-scoped descriptor keys, second way and zero span size")
