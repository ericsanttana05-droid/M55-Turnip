#!/usr/bin/env python3
"""Apply a bounded native timeline queue experiment and validate the pure policy."""
from pathlib import Path
import sys
import subprocess
import tempfile

p = Path(sys.argv[1]) / "runtime/nvn/vulkan/exec.c"
s = p.read_text()
for before, after in [["static uint64_t submit_seq;  // last submitted","static _Atomic uint64_t submit_seq;  // last submitted\nstatic bool m55_legacy_qcom(void);\n// V6.1: pure queue-depth policy, no shader or barrier changes.\nstatic uint64_t m55_v61_wait_target(uint64_t submitted, uint64_t completed, unsigned limit) {\n    if (!limit || submitted < limit) return 0;\n    uint64_t target = submitted - limit + 1;\n    return target > completed ? target : 0;\n}\n"],["    *submitted = __atomic_load_n(&submit_seq, __ATOMIC_RELAXED);","    *submitted = atomic_load_explicit(&submit_seq, memory_order_relaxed);"],["    if (r == VK_TIMEOUT) LOG(\"[vk] GPU did not finish submission %llu within 10 s (device lost?)\\n\", (unsigned long long)seq);\n    else if (r == VK_SUCCESS) done_note(seq), cq_resolve_done(seq);  // (the game reads its timing counters after waiting)\n#ifdef __ANDROID__\n    if (r == VK_SUCCESS) gcopy_retire(seq);\n#endif\n    else {\n        extern void vk_devlost_dump(void);\n        vk_devlost_dump();\n        vk_device_fault_report();\n        FATAL(\"vkWaitSemaphores: %d (device lost)\\n\", r);\n    }","    if (r == VK_SUCCESS) {\n        done_note(seq);\n        cq_resolve_done(seq);\n#ifdef __ANDROID__\n        gcopy_retire(seq);\n#endif\n    } else {\n        LOG(\"[M55 V6.1] GPU wait failed: target=%llu accepted=%llu cached-done=%llu result=%d elapsed=%.1f ms\\n\",\n            (unsigned long long)seq, (unsigned long long)atomic_load(&submit_seq),\n            (unsigned long long)atomic_load(&done_cached), r, elapsed / 1e6);\n        extern void vk_devlost_dump(void);\n        vk_devlost_dump();\n        if (r == VK_ERROR_DEVICE_LOST) vk_device_fault_report();\n        if (r == VK_TIMEOUT) FATAL(\"GPU wait: VK_TIMEOUT (2), submission %llu did not complete within 10 s\\n\", (unsigned long long)seq);\n        else if (r == VK_ERROR_DEVICE_LOST) FATAL(\"GPU wait: VK_ERROR_DEVICE_LOST (-4)\\n\");\n        else FATAL(\"GPU wait: VkResult %d\\n\", r);\n    }"],["static char dl_ring[64][128];\nstatic unsigned dl_n;\nstatic int dl_on = -1;\nstatic void dl_note(const char *fmt, ...) {\n    if (dl_on < 0) dl_on = getenv(\"LARECOMP_VK_DEVLOST_TRACE\") ? atoi(getenv(\"LARECOMP_VK_DEVLOST_TRACE\")) : 0;\n    if (!dl_on) return;\n    va_list ap;\n    va_start(ap, fmt);\n    vsnprintf(dl_ring[dl_n++ & 63], sizeof dl_ring[0], fmt, ap);\n    va_end(ap);\n}\nvoid vk_dl_note_upload(void *img, uint32_t w, uint32_t h, uint32_t lv) { dl_note(\"  upload %p %ux%u lv%u\", img, w, h, lv); }\nvoid vk_devlost_dump(void) {\n    if (!dl_on) return;\n    LOG(\"[vk] last GPU operations before the device loss (oldest first):\\n\");\n    for (unsigned i = dl_n > 64 ? dl_n - 64 : 0; i < dl_n; i++) LOG(\"[vk]   %s\\n\", dl_ring[i & 63]);\n}","enum { M55_V61_TRACE_COUNT = 256 };\nstatic struct { uint64_t seq; char text[128]; } dl_ring[M55_V61_TRACE_COUNT];\nstatic uint64_t dl_n;\nstatic int dl_on;\nstatic pthread_mutex_t dl_lock = PTHREAD_MUTEX_INITIALIZER;\nstatic pthread_once_t dl_once = PTHREAD_ONCE_INIT;\nstatic void dl_init(void) {\n    const char *e = getenv(\"LARECOMP_VK_DEVLOST_TRACE\");\n    dl_on = e ? atoi(e) != 0 : m55_legacy_qcom();\n}\nstatic void dl_note(const char *fmt, ...) {\n    pthread_once(&dl_once, dl_init);\n    if (!dl_on) return;\n    pthread_mutex_lock(&dl_lock);\n    unsigned slot = dl_n++ % M55_V61_TRACE_COUNT;\n    dl_ring[slot].seq = vk_pending_seq();\n    va_list ap;\n    va_start(ap, fmt);\n    vsnprintf(dl_ring[slot].text, sizeof dl_ring[slot].text, fmt, ap);\n    va_end(ap);\n    pthread_mutex_unlock(&dl_lock);\n}\nvoid vk_dl_note_upload(void *img, uint32_t w, uint32_t h, uint32_t lv) { dl_note(\"  upload %p %ux%u lv%u\", img, w, h, lv); }\nvoid vk_devlost_dump(void) {\n    pthread_once(&dl_once, dl_init);\n    if (!dl_on) return;\n    if (pthread_mutex_trylock(&dl_lock)) { LOG(\"[M55 V6.1] GPU history busy\\n\"); return; }\n    LOG(\"[M55 V6.1] recent GPU operations before wait/submit failure (oldest first):\\n\");\n    for (uint64_t i = dl_n > M55_V61_TRACE_COUNT ? dl_n - M55_V61_TRACE_COUNT : 0; i < dl_n; i++) {\n        unsigned slot = i % M55_V61_TRACE_COUNT;\n        LOG(\"[vk] seq=%llu %s\\n\", (unsigned long long)dl_ring[slot].seq, dl_ring[slot].text);\n    }\n    pthread_mutex_unlock(&dl_lock);\n}"],["    if (wait || signal) atomic_fetch_add_explicit(&m55_submit_present, 1, memory_order_relaxed);\n    VkCommandBufferSubmitInfo cbs[2];","    // Limit only the native Qualcomm direct-timeline path. Preserve other drivers and\n    // the existing fence/waiter mode, and never retire unfinished work.\n    if (m55_legacy_qcom() && !seq_thread_on() && seq_thread == 0) {\n        static int limit = -1;\n        if (limit < 0) {\n            const char *e = getenv(\"LARECOMP_M55_MAX_PENDING\");\n            limit = e && !strcmp(e, \"0\") ? 0 : 3;\n            if (e && !strcmp(e, \"2\")) limit = 2;\n            LOG(\"[M55 V6.1] native timeline queue depth limit=%d (0=original)\\n\", limit);\n        }\n        uint64_t target = m55_v61_wait_target(atomic_load(&submit_seq), atomic_load(&done_cached), (unsigned)limit);\n        if (target) {\n            const char *saved_why = wait_why;\n            wait_why = \"M55 queue depth\";\n            vk_wait_seq(target);\n            wait_why = saved_why;\n        }\n    }\n    if (wait || signal) atomic_fetch_add_explicit(&m55_submit_present, 1, memory_order_relaxed);\n    VkCommandBufferSubmitInfo cbs[2];"],["        dl_note(\"submit %llu\", (unsigned long long)submit_seq + 1);","        dl_note(\"submit %llu cb=%d upload=%u acquire=%u present=%u observed=%llu\", (unsigned long long)submit_seq + 1, n, (unsigned)s->upload_begun, (unsigned)(wait != VK_NULL_HANDLE), (unsigned)(signal != VK_NULL_HANDLE), (unsigned long long)atomic_load(&done_cached));"]]:
    if s.count(before) != 1:
        raise RuntimeError("Unexpected V6.0 anchor: " + before)
    s = s.replace(before, after)
helper = "// V6.1: pure queue-depth policy, no shader or barrier changes.\nstatic uint64_t m55_v61_wait_target(uint64_t submitted, uint64_t completed, unsigned limit) {\n    if (!limit || submitted < limit) return 0;\n    uint64_t target = submitted - limit + 1;\n    return target > completed ? target : 0;\n}\n"
assert helper in s
test = r"""
#include <stdint.h>
#include <assert.h>
int main(void) {
    for (uint64_t sent = 0; sent < 100; ++sent)
        for (uint64_t done = 0; done <= sent; ++done)
            for (unsigned limit = 0; limit <= 3; ++limit) {
                uint64_t t = m55_v61_wait_target(sent, done, limit);
                if (!limit) { assert(!t); continue; }
                if (sent - done < limit) assert(!t);
                else {
                    assert(t > done && t <= sent);
                    assert(sent - t + 1 == limit);
                }
            }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    c = Path(tmp) / "test.c"
    exe = Path(tmp) / "test"
    c.write_text("#include <stdint.h>\n" + helper + test)
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
p.write_text(s)
print("PASS: native timeline queue depth policy and exact source anchors")
