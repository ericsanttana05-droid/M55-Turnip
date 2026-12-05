#!/usr/bin/env python3
"""Optional attribution of existing guest_copy, no reuse policy changes."""
from pathlib import Path
import subprocess
import tempfile
import sys
p = Path(sys.argv[1])/"runtime/nvn/vulkan/exec.c"
s = p.read_text()
for before, after in [["static VkSpan guest_copy(uint64_t addr, uint64_t size) {","typedef enum { M55_COPY_SHADER_CONST, M55_COPY_UBO, M55_COPY_VERTEX, M55_COPY_KIND_COUNT } M55CopyKind;\n#ifdef __ANDROID__\ntypedef struct {\n    _Atomic uint64_t hits, hit_bytes, misses, miss_bytes, occupied_misses;\n} M55CopyStats;\nstatic M55CopyStats m55_copy_stats[M55_COPY_KIND_COUNT];\nstatic _Atomic bool m55_copy_trace;\nstatic inline void m55_copy_note(M55CopyKind kind, uint64_t size, bool hit, bool occupied) {\n    M55CopyStats *s = &m55_copy_stats[kind];\n    if (hit) {\n        atomic_fetch_add_explicit(&s->hits, 1, memory_order_relaxed);\n        atomic_fetch_add_explicit(&s->hit_bytes, size, memory_order_relaxed);\n    } else {\n        atomic_fetch_add_explicit(&s->misses, 1, memory_order_relaxed);\n        atomic_fetch_add_explicit(&s->miss_bytes, size, memory_order_relaxed);\n        if (occupied) atomic_fetch_add_explicit(&s->occupied_misses, 1, memory_order_relaxed);\n    }\n}\nstatic void m55_copy_report(void) {\n    if (!atomic_load_explicit(&m55_copy_trace, memory_order_relaxed)) return;\n    static const char *const names[M55_COPY_KIND_COUNT] = {\"shader_const\", \"ubo\", \"vertex\"};\n    for (int i = 0; i < M55_COPY_KIND_COUNT; ++i) {\n        M55CopyStats *s = &m55_copy_stats[i];\n        uint64_t h = atomic_exchange_explicit(&s->hits, 0, memory_order_relaxed);\n        uint64_t hb = atomic_exchange_explicit(&s->hit_bytes, 0, memory_order_relaxed);\n        uint64_t m = atomic_exchange_explicit(&s->misses, 0, memory_order_relaxed);\n        uint64_t mb = atomic_exchange_explicit(&s->miss_bytes, 0, memory_order_relaxed);\n        uint64_t om = atomic_exchange_explicit(&s->occupied_misses, 0, memory_order_relaxed);\n        LOG(\"[M55 COPY] %s hits %llu reused_bytes %llu misses %llu copied_bytes %llu occupied_misses %llu\\n\",\n            names[i], (unsigned long long)h, (unsigned long long)hb, (unsigned long long)m,\n            (unsigned long long)mb, (unsigned long long)om);\n    }\n}\n#endif\nstatic VkSpan guest_copy(uint64_t addr, uint64_t size, M55CopyKind kind) {\n#ifndef __ANDROID__\n    (void)kind;\n#endif"],["    if (gcopy[slot].seq == seq && gcopy[slot].addr == addr && gcopy[slot].size == size) return gcopy[slot].span;","    bool hit = gcopy[slot].seq == seq && gcopy[slot].addr == addr && gcopy[slot].size == size;\n#ifdef __ANDROID__\n    if (atomic_load_explicit(&m55_copy_trace, memory_order_relaxed))\n        m55_copy_note(kind, size, hit, gcopy[slot].seq == seq);\n#endif\n    if (hit) return gcopy[slot].span;"],["guest_copy(ss->code_addr + ss->const_offset, size)","guest_copy(ss->code_addr + ss->const_offset, size, M55_COPY_SHADER_CONST)"],["guest_copy(r.addr, size)","guest_copy(r.addr, size, M55_COPY_UBO)"],["guest_copy(v.addr, need ? need : 16)","guest_copy(v.addr, need ? need : 16, M55_COPY_VERTEX)"],["    int compiles = atomic_exchange(&stat_compiles, 0);","#ifdef __ANDROID__\n    m55_copy_report();\n#endif\n    int compiles = atomic_exchange(&stat_compiles, 0);"],["    init_mali_tile_split();\n    gcopy_mode = !g_vk.host_import && !getenv(\"LARECOMP_VK_NO_GCOPY\");\n","    init_mali_tile_split();\n    gcopy_mode = !g_vk.host_import && !getenv(\"LARECOMP_VK_NO_GCOPY\");\n    {   // Read once at renderer initialization.\n        const char *trace = getenv(\"LARECOMP_M55_GUEST_TRACE\");\n        bool enable = trace && !strcmp(trace, \"1\");\n        atomic_store_explicit(&m55_copy_trace, enable, memory_order_relaxed);\n        LOG(\"[M55 V8.1] guest copy telemetry: %s\\n\", enable ? \"on\" : \"off\");\n    }\n"]]:
    if s.count(before) != 1:
        raise RuntimeError("Unexpected guest-copy anchor: " + before)
    s = s.replace(before, after)
assert s.count("guest_copy(") == 4
helper = "typedef enum { M55_COPY_SHADER_CONST, M55_COPY_UBO, M55_COPY_VERTEX, M55_COPY_KIND_COUNT } M55CopyKind;\n#ifdef __ANDROID__\ntypedef struct {\n    _Atomic uint64_t hits, hit_bytes, misses, miss_bytes, occupied_misses;\n} M55CopyStats;\nstatic M55CopyStats m55_copy_stats[M55_COPY_KIND_COUNT];\nstatic _Atomic bool m55_copy_trace;\nstatic inline void m55_copy_note(M55CopyKind kind, uint64_t size, bool hit, bool occupied) {\n    M55CopyStats *s = &m55_copy_stats[kind];\n    if (hit) {\n        atomic_fetch_add_explicit(&s->hits, 1, memory_order_relaxed);\n        atomic_fetch_add_explicit(&s->hit_bytes, size, memory_order_relaxed);\n    } else {\n        atomic_fetch_add_explicit(&s->misses, 1, memory_order_relaxed);\n        atomic_fetch_add_explicit(&s->miss_bytes, size, memory_order_relaxed);\n        if (occupied) atomic_fetch_add_explicit(&s->occupied_misses, 1, memory_order_relaxed);\n    }\n}\nstatic void m55_copy_report(void) {\n    if (!atomic_load_explicit(&m55_copy_trace, memory_order_relaxed)) return;\n    static const char *const names[M55_COPY_KIND_COUNT] = {\"shader_const\", \"ubo\", \"vertex\"};\n    for (int i = 0; i < M55_COPY_KIND_COUNT; ++i) {\n        M55CopyStats *s = &m55_copy_stats[i];\n        uint64_t h = atomic_exchange_explicit(&s->hits, 0, memory_order_relaxed);\n        uint64_t hb = atomic_exchange_explicit(&s->hit_bytes, 0, memory_order_relaxed);\n        uint64_t m = atomic_exchange_explicit(&s->misses, 0, memory_order_relaxed);\n        uint64_t mb = atomic_exchange_explicit(&s->miss_bytes, 0, memory_order_relaxed);\n        uint64_t om = atomic_exchange_explicit(&s->occupied_misses, 0, memory_order_relaxed);\n        LOG(\"[M55 COPY] %s hits %llu reused_bytes %llu misses %llu copied_bytes %llu occupied_misses %llu\\n\",\n            names[i], (unsigned long long)h, (unsigned long long)hb, (unsigned long long)m,\n            (unsigned long long)mb, (unsigned long long)om);\n    }\n}\n#endif\n"
assert helper in s
test = r"""
#include <stdint.h>
#include <stdbool.h>
#include <stdatomic.h>
#include <stdio.h>
#include <assert.h>
#define __ANDROID__ 1
#define LOG(...) do { if (0) printf(__VA_ARGS__); } while (0)
""" + helper + r"""
int main(void) {
    assert(!atomic_load(&m55_copy_trace));
    m55_copy_note(M55_COPY_SHADER_CONST, 64, true, true);
    m55_copy_note(M55_COPY_UBO, 256, false, false);
    m55_copy_note(M55_COPY_UBO, 512, false, true);
    m55_copy_note(M55_COPY_VERTEX, 1024, false, false);
    assert(atomic_load(&m55_copy_stats[M55_COPY_SHADER_CONST].hits) == 1);
    assert(atomic_load(&m55_copy_stats[M55_COPY_SHADER_CONST].hit_bytes) == 64);
    assert(atomic_load(&m55_copy_stats[M55_COPY_UBO].misses) == 2);
    assert(atomic_load(&m55_copy_stats[M55_COPY_UBO].miss_bytes) == 768);
    assert(atomic_load(&m55_copy_stats[M55_COPY_UBO].occupied_misses) == 1);
    assert(atomic_load(&m55_copy_stats[M55_COPY_VERTEX].miss_bytes) == 1024);
    m55_copy_report();
    assert(atomic_load(&m55_copy_stats[M55_COPY_UBO].miss_bytes) == 768);
    atomic_store(&m55_copy_trace, true);
    m55_copy_report();
    for (int i = 0; i < M55_COPY_KIND_COUNT; ++i) {
        assert(!atomic_load(&m55_copy_stats[i].hits));
        assert(!atomic_load(&m55_copy_stats[i].hit_bytes));
        assert(!atomic_load(&m55_copy_stats[i].misses));
        assert(!atomic_load(&m55_copy_stats[i].miss_bytes));
        assert(!atomic_load(&m55_copy_stats[i].occupied_misses));
    }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c = Path(td)/"trace.c"
    exe = Path(td)/"trace"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
print("PASS: exact guest_copy call sites; attribution and reset counters; no reuse changes")
