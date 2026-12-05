#!/usr/bin/env python3
"""V8.4: opt-in, completion-gated immutable UBO snapshots with exact tail comparison."""
from pathlib import Path
import subprocess
import tempfile
import sys

root = Path(sys.argv[1])
p = root / "runtime/nvn/vulkan/exec.c"
s = p.read_text()

def replace_once(src, old, new):
    if src.count(old) != 1:
        raise RuntimeError("Unexpected V8.4 anchor: " + old)
    return src.replace(old, new, 1)

helper = r"""
enum { M55_POOL_SIZE = 65536, M55_POOL_PREFIX = 256, M55_POOL_SLOTS = 256, M55_POOL_SCAN = 16 };
typedef struct { uint64_t seq, addr; } M55PoolSlot;

// Never overwrite even a recorded-but-not-submitted snapshot. A stale
// completion counter can only cause a fallback, never premature reuse.
static bool m55_pool_writable(uint64_t last, uint64_t done, uint64_t pending) {
    return pending && (!last || (last < pending && last <= done));
}

static int m55_pool_pick(const M55PoolSlot *slots, unsigned *cursor,
                         uint64_t addr, uint64_t done, uint64_t pending) {
    int first = -1;
    for (unsigned i = 0; i < M55_POOL_SCAN; ++i) {
        unsigned k = (*cursor + i) % M55_POOL_SLOTS;
        if (!m55_pool_writable(slots[k].seq, done, pending)) continue;
        if (first < 0) first = (int)k;
        if (slots[k].seq && slots[k].addr == addr) {
            first = (int)k;
            break;
        }
    }
    *cursor = first < 0 ? (*cursor + M55_POOL_SCAN) % M55_POOL_SLOTS :
                         ((unsigned)first + 1u) % M55_POOL_SLOTS;
    return first;
}

// Both buffers are full-length. Only a byte-exact comparison can authorize
// skipping the tail; neither observed write ranges nor addresses are proof.
static unsigned m55_pool_write(uint8_t *dst, const uint8_t *src, bool initialized) {
    unsigned n = M55_POOL_SIZE;
    if (initialized && !memcmp(dst + M55_POOL_PREFIX, src + M55_POOL_PREFIX,
                               M55_POOL_SIZE - M55_POOL_PREFIX))
        n = M55_POOL_PREFIX;
    memcpy(dst, src, n);
    return n;
}
"""

runtime = r"""
#ifdef __ANDROID__
""" + helper + r"""
static bool m55_pool_enabled, m55_pool_tried;
static VkBuffer m55_pool_buf;
static VmaAllocation m55_pool_mem;
static uint8_t *m55_pool_ptr;
static M55PoolSlot m55_pool_slots[M55_POOL_SLOTS];
static unsigned m55_pool_cursor;
static uint64_t m55_pool_asked_seq, m55_pool_done;
static _Atomic uint64_t m55_pool_partial, m55_pool_full, m55_pool_busy, m55_pool_unavailable;
static _Atomic uint64_t m55_pool_compared, m55_pool_written, m55_pool_saved;

static bool m55_pool_init(void) {
    if (m55_pool_buf) return true;
    if (m55_pool_tried) return false;
    m55_pool_tried = true;
    VkDeviceSize alignment = g_vk.props.limits.minUniformBufferOffsetAlignment;
    if (vk_low_ram() || g_vk.props.limits.maxUniformBufferRange < M55_POOL_SIZE ||
        (alignment && M55_POOL_SIZE % alignment)) {
        LOG("[M55 V8.4] UBO pool unavailable: RAM saving or uniform-buffer limits\n");
        return false;
    }
    // Cache entries can also be hit by another guest_copy caller (e.g. vertex).
    // Preserve both usages. All such callers read the snapshot, never write it.
    VkBufferCreateInfo bi = {.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
        .size = (VkDeviceSize)M55_POOL_SIZE * M55_POOL_SLOTS,
        .usage = VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT | VK_BUFFER_USAGE_VERTEX_BUFFER_BIT};
    VmaAllocationCreateInfo ai = {.usage = VMA_MEMORY_USAGE_AUTO_PREFER_HOST,
        .flags = VMA_ALLOCATION_CREATE_HOST_ACCESS_RANDOM_BIT | VMA_ALLOCATION_CREATE_MAPPED_BIT,
        .requiredFlags = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT |
                         VK_MEMORY_PROPERTY_HOST_CACHED_BIT};
    VkBuffer buf = VK_NULL_HANDLE;
    VmaAllocation mem = NULL;
    VmaAllocationInfo info = {0};
    VkResult r = vmaCreateBuffer(g_vk.vma, &bi, &ai, &buf, &mem, &info);
    if (r != VK_SUCCESS) {
        LOG("[M55 V8.4] UBO pool unavailable: cached coherent allocation result %d\n", r);
        return false;
    }
    if (!info.pMappedData) {
        vmaDestroyBuffer(g_vk.vma, buf, mem);
        LOG("[M55 V8.4] UBO pool unavailable: no mapped pointer\n");
        return false;
    }
    m55_pool_buf = buf;
    m55_pool_mem = mem;
    m55_pool_ptr = info.pMappedData;
    LOG("[M55 V8.4] UBO pool ready: 256 slots, 16 MiB, cached coherent memory\n");
    return true;
}

static bool m55_pool_try(uint64_t addr, VkSpan *out) {
    if (!m55_pool_init()) {
        atomic_fetch_add_explicit(&m55_pool_unavailable, 1, memory_order_relaxed);
        return false;
    }
    uint64_t pending = vk_pending_seq();
    if (m55_pool_asked_seq != pending) {
        m55_pool_done = vk_completed_seq();
        m55_pool_asked_seq = pending;
    }
    int k = m55_pool_pick(m55_pool_slots, &m55_pool_cursor, addr, m55_pool_done, pending);
    if (k < 0) {
        atomic_fetch_add_explicit(&m55_pool_busy, 1, memory_order_relaxed);
        return false;
    }
    // The renderer's existing guest_copy serialization and pending sequence
    // apply here too. No waits, no changes to invalidation or descriptor keys.
    uint64_t off = (uint64_t)k * M55_POOL_SIZE;
    uint8_t *dst = m55_pool_ptr + off;
    bool initialized = m55_pool_slots[k].seq != 0;
    unsigned n = m55_pool_write(dst, (const uint8_t *)(uintptr_t)addr, initialized);
    m55_pool_slots[k] = (M55PoolSlot){pending, addr};
    *out = (VkSpan){m55_pool_buf, off, dst};
    if (initialized)
        atomic_fetch_add_explicit(&m55_pool_compared, M55_POOL_SIZE - M55_POOL_PREFIX, memory_order_relaxed);
    if (n == M55_POOL_PREFIX)
        atomic_fetch_add_explicit(&m55_pool_partial, 1, memory_order_relaxed);
    else
        atomic_fetch_add_explicit(&m55_pool_full, 1, memory_order_relaxed);
    atomic_fetch_add_explicit(&m55_pool_written, n, memory_order_relaxed);
    atomic_fetch_add_explicit(&m55_pool_saved, M55_POOL_SIZE - n, memory_order_relaxed);
    stat_upload_bytes += n;
    return true;
}

// vk_exec_reset is entered with the GPU idle. Reset guest addresses and
// destroy the extra allocation only on that existing idle reset path.
static void m55_pool_reset(void) {
    if (m55_pool_buf) vmaDestroyBuffer(g_vk.vma, m55_pool_buf, m55_pool_mem);
    m55_pool_buf = VK_NULL_HANDLE;
    m55_pool_mem = NULL;
    m55_pool_ptr = NULL;
    m55_pool_tried = false;
    m55_pool_cursor = 0;
    m55_pool_asked_seq = m55_pool_done = 0;
    memset(m55_pool_slots, 0, sizeof m55_pool_slots);
}

static void m55_pool_report(void) {
    if (!m55_pool_enabled) return;
    uint64_t partial = atomic_exchange_explicit(&m55_pool_partial, 0, memory_order_relaxed);
    uint64_t full = atomic_exchange_explicit(&m55_pool_full, 0, memory_order_relaxed);
    uint64_t busy = atomic_exchange_explicit(&m55_pool_busy, 0, memory_order_relaxed);
    uint64_t unavailable = atomic_exchange_explicit(&m55_pool_unavailable, 0, memory_order_relaxed);
    uint64_t compared = atomic_exchange_explicit(&m55_pool_compared, 0, memory_order_relaxed);
    uint64_t written = atomic_exchange_explicit(&m55_pool_written, 0, memory_order_relaxed);
    uint64_t saved = atomic_exchange_explicit(&m55_pool_saved, 0, memory_order_relaxed);
    LOG("[M55 UBO POOL] partial %llu full %llu busy_fallback %llu unavailable_fallback %llu compare_budget_bytes %llu pool_write_bytes %llu saved_write_bytes %llu\n",
        (unsigned long long)partial, (unsigned long long)full, (unsigned long long)busy,
        (unsigned long long)unavailable, (unsigned long long)compared,
        (unsigned long long)written, (unsigned long long)saved);
}
#endif
"""

s = replace_once(s, "static VkSpan guest_copy(uint64_t addr, uint64_t size, M55CopyKind kind) {",
                 runtime + "\nstatic VkSpan guest_copy(uint64_t addr, uint64_t size, M55CopyKind kind) {")
s = replace_once(s,
    "    VkSpan s = vk_transient_copy((const void *)(uintptr_t)addr, size, 256);\n    stat_cb_copied += size;",
    """    VkSpan s;
#ifdef __ANDROID__
    if (!(m55_pool_enabled && kind == M55_COPY_UBO_DYNAMIC && size == M55_POOL_SIZE &&
          m55_pool_try(addr, &s)))
#endif
        s = vk_transient_copy((const void *)(uintptr_t)addr, size, 256);
    // Preserve V8.3's logical miss volume; POOL reports actual mapped writes.
    stat_cb_copied += size;""")
s = replace_once(s, "    guest_copy_flush();\n    if (gmem_buf) {",
                 "    guest_copy_flush();\n#ifdef __ANDROID__\n    m55_pool_reset();\n#endif\n    if (gmem_buf) {")
s = replace_once(s, "    if (atomic_load_explicit(&m55_copy_trace, memory_order_relaxed)) m55_update_report();",
                 "    if (atomic_load_explicit(&m55_copy_trace, memory_order_relaxed)) m55_update_report();\n    m55_pool_report();")
s = replace_once(s, "        atomic_store_explicit(&m55_copy_trace, enable, memory_order_relaxed);",
                 """        atomic_store_explicit(&m55_copy_trace, enable, memory_order_relaxed);
        m55_pool_enabled = diag && !strcmp(diag, "2");
        LOG("[M55 V8.4] experimental UBO pool: %s\\n", m55_pool_enabled ? "on" : "off");""")
old = 'diag && !strcmp(diag, "1")'
new = 'diag && (!strcmp(diag, "1") || !strcmp(diag, "2"))'
assert s.count(old) == 2
s = s.replace(old, new)
p.write_text(s)
p = root / "runtime/nvn/vulkan/device.c"
s = p.read_text()
s = replace_once(s, old, new)
p.write_text(s)
p = root / "android/botwrecompandroid/app/build.gradle.kts"
s = p.read_text()
s = replace_once(s, 'versionName = "0.6.4-beta-m55-v8.3"', 'versionName = "0.6.4-beta-m55-v8.4"')
s = replace_once(s, 'versionCode = 92', 'versionCode = 93')
p.write_text(s)

test = r"""
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
""" + helper + r"""
int main(void) {
    assert(!m55_pool_writable(0, 0, 0));
    assert(m55_pool_writable(0, 0, 1));
    assert(!m55_pool_writable(5, 4, 6));
    assert(m55_pool_writable(5, 5, 6));
    assert(!m55_pool_writable(6, 6, 6));
    assert(!m55_pool_writable(7, 8, 6));
    M55PoolSlot slots[M55_POOL_SLOTS] = {0};
    unsigned cursor = 0;
    slots[0] = (M55PoolSlot){9, 123};
    slots[1] = (M55PoolSlot){8, 123};
    assert(m55_pool_pick(slots, &cursor, 123, 8, 10) == 1);
    for (unsigned i=0; i<M55_POOL_SLOTS; ++i) slots[i] = (M55PoolSlot){10, 123};
    cursor = 250;
    assert(m55_pool_pick(slots, &cursor, 123, 10, 10) == -1);
    assert(cursor == 10);
    slots[11] = (M55PoolSlot){8, 555};
    assert(m55_pool_pick(slots, &cursor, 123, 8, 11) == 11);
    cursor = 255;
    slots[0] = (M55PoolSlot){8, 123};
    assert(m55_pool_pick(slots, &cursor, 123, 8, 11) == 0);
    static uint8_t src[M55_POOL_SIZE], dst[M55_POOL_SIZE];
    memset(src, 0xab, sizeof src);
    assert(m55_pool_write(dst, src, false) == M55_POOL_SIZE);
    assert(!memcmp(src,dst,sizeof src));
    src[0] = 1;
    src[255] = 2;
    assert(m55_pool_write(dst, src, true) == M55_POOL_PREFIX);
    assert(!memcmp(src,dst,sizeof src));
    src[256] = 3;
    assert(m55_pool_write(dst, src, true) == M55_POOL_SIZE);
    assert(!memcmp(src,dst,sizeof src));
    src[M55_POOL_SIZE-1] = 4;
    assert(m55_pool_write(dst, src, true) == M55_POOL_SIZE);
    assert(!memcmp(src,dst,sizeof src));
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c = Path(td) / "pool.c"
    exe = Path(td) / "pool"
    c.write_text(test)
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
print("PASS: completion gates, bounded slot selection and byte-exact partial/full snapshots")
