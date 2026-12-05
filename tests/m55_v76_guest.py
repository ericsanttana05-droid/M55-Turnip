#!/usr/bin/env python3
"""Enable upstream cbwin on M55 Turnip copy mode; keep existing snapshot/invalidation semantics."""
from pathlib import Path
import subprocess
import sys
import tempfile
p = Path(sys.argv[1]) / "runtime/nvn/vulkan/exec.c"
s = p.read_text()
for before, after in [["#include <sys/mman.h>","#include <sys/mman.h>\n#include <sys/system_properties.h>"],["#define CHUNK_SIZE (vk_low_ram() ? 16ull << 20 : 64ull << 20)","#ifdef __ANDROID__\n// V7.6: reuse the upstream row-patching path only on M55 Turnip copy mode.\nstatic bool m55_v76_cbwin_default(bool placed, bool copy, bool mali, bool turnip, bool m55) {\n    return !placed && copy && (mali || (turnip && m55));\n}\nstatic uint64_t m55_v76_chunk_bytes(bool low, bool m55_turnip, bool middle) {\n    return (low ? 16ull : m55_turnip && middle ? 32ull : 64ull) << 20;\n}\n\nstatic pthread_once_t m55_v76_model_once = PTHREAD_ONCE_INIT;\nstatic bool m55_v76_model;\nstatic void m55_v76_read_model(void) {\n    char model[PROP_VALUE_MAX] = \"\";\n    __system_property_get(\"ro.product.model\", model);\n    m55_v76_model = !strcmp(model, \"SM-M556B\");\n}\nstatic bool m55_v76_is_m55(void) {\n    pthread_once(&m55_v76_model_once, m55_v76_read_model);\n    return m55_v76_model;\n}\nstatic uint64_t m55_v76_ring_size(void) {\n    static uint64_t size;\n    if (!size) {\n        extern bool vk_driver_is_turnip(void);\n        const char *e = getenv(\"LARECOMP_M55_RING32\");\n        size = m55_v76_chunk_bytes(vk_low_ram(), m55_v76_is_m55() && vk_driver_is_turnip(), e && atoi(e) != 0);\n        LOG(\"[M55 V7.6] transient chunk %llu MiB\\n\", (unsigned long long)(size >> 20));\n    }\n    return size;\n}\nstatic _Atomic uint64_t m55_v76_window_hits, m55_v76_window_copied;\nstatic _Atomic uint64_t m55_v76_static_requested, m55_v76_dynamic_requested;\n#define CHUNK_SIZE (m55_v76_ring_size())\n#else\n#define CHUNK_SIZE (vk_low_ram() ? 16ull << 20 : 64ull << 20)\n#endif"],["    bool on = cur >= 0 ? (cur && (gp || gc)) : (!gp && gc && vk_driver_is_mali());","    extern bool vk_driver_is_turnip(void);\n    bool on = cur >= 0 ? (cur && (gp || gc)) :\n        m55_v76_cbwin_default(gp, gc, vk_driver_is_mali(), vk_driver_is_turnip(), m55_v76_is_m55());"],["    if (can_cache && cbwin_base_lookup(&g_cbwin_cache, seq, addr, size, win_lo, win_hi, &s)) return s;\n    s = vk_transient_copy((const void *)(uintptr_t)addr, size, 256);","    if (can_cache && cbwin_base_lookup(&g_cbwin_cache, seq, addr, size, win_lo, win_hi, &s)) {\n        atomic_fetch_add_explicit(&m55_v76_window_hits, size, memory_order_relaxed);\n        return s;\n    }\n    s = vk_transient_copy((const void *)(uintptr_t)addr, size, 256);\n    atomic_fetch_add_explicit(&m55_v76_window_copied, size, memory_order_relaxed);"],["    stat_cb_n[dk]++, stat_cb_bytes[dk] += size;","    stat_cb_n[dk]++, stat_cb_bytes[dk] += size;\n#ifdef __ANDROID__\n    atomic_fetch_add_explicit(dk ? &m55_v76_dynamic_requested : &m55_v76_static_requested, size, memory_order_relaxed);\n#endif"],["    cbwin_wanted();\n    gmem_miss_log_on();","    bool m55_window = cbwin_wanted();\n    if (m55_v76_is_m55()) LOG(\"[M55 V7.6] constant-buffer window %s (LARECOMP_CB_WINDOW=0 to disable)\\n\", m55_window ? \"on\" : \"off\");\n    gmem_miss_log_on();"],["    int compiles = atomic_exchange(&stat_compiles, 0);","#ifdef __ANDROID__\n    uint64_t wh = atomic_exchange_explicit(&m55_v76_window_hits, 0, memory_order_relaxed);\n    uint64_t wc = atomic_exchange_explicit(&m55_v76_window_copied, 0, memory_order_relaxed);\n    uint64_t streq = atomic_exchange_explicit(&m55_v76_static_requested, 0, memory_order_relaxed);\n    uint64_t dyreq = atomic_exchange_explicit(&m55_v76_dynamic_requested, 0, memory_order_relaxed);\n    if (wh || wc || streq || dyreq)\n        LOG(\"[M55 V7.6] window reused %.2f MiB base copies %.2f MiB; fallback constant requests fixed %.1f MiB dynamic %.1f MiB\\n\",\n            wh / 1048576.0, wc / 1048576.0, streq / 1048576.0, dyreq / 1048576.0);\n#endif\n    int compiles = atomic_exchange(&stat_compiles, 0);"]]:
    if s.count(before) != 1:
        raise RuntimeError("Unexpected V7.5 source: " + before)
    s = s.replace(before, after)
helper = "// V7.6: reuse the upstream row-patching path only on M55 Turnip copy mode.\nstatic bool m55_v76_cbwin_default(bool placed, bool copy, bool mali, bool turnip, bool m55) {\n    return !placed && copy && (mali || (turnip && m55));\n}\nstatic uint64_t m55_v76_chunk_bytes(bool low, bool m55_turnip, bool middle) {\n    return (low ? 16ull : m55_turnip && middle ? 32ull : 64ull) << 20;\n}\n"
assert helper in s
assert 'cbwin_read_end_ok(gen, can_cache)' in s
assert 'cbwin_invalidate_outside(&g_cbwin_cache' in s
assert 'if (cbwin_wanted()) tf |= MW_TF_CB_WINDOW;' in s
test = r"""
#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
""" + helper + r"""
int main(void) {
    assert(m55_v76_cbwin_default(false,true,false,true,true));
    assert(!m55_v76_cbwin_default(false,true,false,true,false));
    assert(!m55_v76_cbwin_default(false,true,false,false,true));
    assert(!m55_v76_cbwin_default(true,true,false,true,true));
    assert(!m55_v76_cbwin_default(false,false,false,true,true));
    assert(m55_v76_cbwin_default(false,true,true,false,false));
    assert(m55_v76_chunk_bytes(false,true,false)==64ull*1048576);
    assert(m55_v76_chunk_bytes(false,true,true)==32ull*1048576);
    assert(m55_v76_chunk_bytes(true,true,true)==16ull*1048576);
    assert(m55_v76_chunk_bytes(false,false,true)==64ull*1048576);
}
"""
with tempfile.TemporaryDirectory() as td:
    c = Path(td)/"test.c"; exe = Path(td)/"test"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
print("PASS: M55 copy-mode window policy and optional ring size")
