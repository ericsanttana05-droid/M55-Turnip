#!/usr/bin/env python3
"""V8.5: address-indexed immutable UBO snapshots and adaptive cooldown."""
from pathlib import Path
import subprocess
import tempfile
import sys
root = Path(sys.argv[1])
p = root / "runtime/nvn/vulkan/exec.c"
s = p.read_text()

def replace(old, new):
    global s
    if s.count(old) != 1:
        raise RuntimeError("Unexpected V8.5 anchor: " + old)
    s = s.replace(old, new, 1)

replace("M55_POOL_SLOTS = 256, M55_POOL_SCAN = 16",
        "M55_POOL_SLOTS = 256, M55_POOL_WAYS = 8, M55_POOL_SETS = 32, M55_POOL_WINDOW = 4096, M55_POOL_COOLDOWN = 32768")
a = s.index("static int m55_pool_pick(")
b = s.index("// Both buffers", a)
policy = r"""// Address is a hint, never proof of equality.
static unsigned m55_pool_set(uint64_t addr) {
    addr ^= addr >> 33;
    addr *= UINT64_C(0xff51afd7ed558ccd);
    addr ^= addr >> 33;
    return (unsigned)addr & (M55_POOL_SETS - 1);
}
static int m55_pool_pick(const M55PoolSlot *slots, uint64_t addr,
                         uint64_t done, uint64_t pending) {
    unsigned base = m55_pool_set(addr) * M55_POOL_WAYS;
    int same = -1, empty = -1, oldest = -1;
    for (unsigned i = 0; i < M55_POOL_WAYS; ++i) {
        unsigned k = base + i;
        if (!m55_pool_writable(slots[k].seq, done, pending)) continue;
        if (!slots[k].seq) {
            if (empty < 0) empty = (int)k;
        } else if (slots[k].addr == addr) {
            if (same < 0 || slots[k].seq > slots[same].seq) same = (int)k;
        } else if (oldest < 0 || slots[k].seq < slots[oldest].seq) {
            oldest = (int)k;
        }
    }
    return same >= 0 ? same : empty >= 0 ? empty : oldest;
}
typedef struct { unsigned attempts, partial, remaining; } M55PoolPolicy;
static bool m55_pool_admit(M55PoolPolicy *p) {
    if (!p->remaining) return true;
    --p->remaining;
    return false;
}
static bool m55_pool_observe(M55PoolPolicy *p, bool partial) {
    ++p->attempts;
    p->partial += partial;
    if (p->attempts < M55_POOL_WINDOW) return false;
    bool pause = p->partial * 20u < p->attempts;
    p->attempts = p->partial = 0;
    if (pause) p->remaining = M55_POOL_COOLDOWN;
    return pause;
}
static bool m55_pool_matches(M55PoolSlot slot, uint64_t addr) {
    return slot.seq != 0 && slot.addr == addr;
}
"""
s = s[:a] + policy + "\n" + s[b:]
replace("static unsigned m55_pool_cursor;", "static M55PoolPolicy m55_pool_policy;")
replace("static _Atomic uint64_t m55_pool_compared, m55_pool_written, m55_pool_saved;",
        """static _Atomic uint64_t m55_pool_compared, m55_pool_written, m55_pool_saved;
static _Atomic uint64_t m55_pool_match, m55_pool_seed, m55_pool_paused, m55_pool_pause_events;
static void m55_pool_result(bool partial) {
    if (m55_pool_observe(&m55_pool_policy, partial))
        atomic_fetch_add_explicit(&m55_pool_pause_events, 1, memory_order_relaxed);
}""")
replace("    if (!m55_pool_init()) {",
        """    if (!m55_pool_admit(&m55_pool_policy)) {
        atomic_fetch_add_explicit(&m55_pool_paused, 1, memory_order_relaxed);
        return false;
    }
    if (!m55_pool_init()) {""")
for reason in ("unavailable", "busy"):
    old = "        atomic_fetch_add_explicit(&m55_pool_" + reason + ", 1, memory_order_relaxed);\n        return false;"
    replace(old, old.replace("        return false;", "        m55_pool_result(false);\n        return false;"))
replace("int k = m55_pool_pick(m55_pool_slots, &m55_pool_cursor, addr, m55_pool_done, pending);",
        "int k = m55_pool_pick(m55_pool_slots, addr, m55_pool_done, pending);")
replace("    bool initialized = m55_pool_slots[k].seq != 0;",
        """    bool initialized = m55_pool_matches(m55_pool_slots[k], addr);
    if (initialized)
        atomic_fetch_add_explicit(&m55_pool_match, 1, memory_order_relaxed);
    else
        atomic_fetch_add_explicit(&m55_pool_seed, 1, memory_order_relaxed);""")
replace("    stat_upload_bytes += n;\n    return true;",
        "    stat_upload_bytes += n;\n    m55_pool_result(n == M55_POOL_PREFIX);\n    return true;")
replace("    m55_pool_cursor = 0;", "    m55_pool_policy = (M55PoolPolicy){0};")
replace('    LOG("[M55 UBO POOL] partial',
        r"""    uint64_t match = atomic_exchange_explicit(&m55_pool_match, 0, memory_order_relaxed);
    uint64_t seed = atomic_exchange_explicit(&m55_pool_seed, 0, memory_order_relaxed);
    uint64_t paused = atomic_exchange_explicit(&m55_pool_paused, 0, memory_order_relaxed);
    uint64_t events = atomic_exchange_explicit(&m55_pool_pause_events, 0, memory_order_relaxed);
    LOG("[M55 UBO ADDRESS] matched %llu seeded %llu paused_fallback %llu pause_events %llu\n",
        (unsigned long long)match, (unsigned long long)seed, (unsigned long long)paused,
        (unsigned long long)events);
    LOG("[M55 UBO POOL] partial""")
s = s.replace("[M55 V8.4]", "[M55 V8.5]")
replace("UBO pool ready: 256 slots, 16 MiB, cached coherent memory",
        "UBO pool ready: 32 sets x 8 ways, 16 MiB, cached coherent memory")
# Test the exact helper code compiled into the renderer.
helper = s[s.index("enum { M55_POOL_SIZE"):s.index("static bool m55_pool_enabled")]
test = r"""
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
""" + helper + r"""
int main(void) {
    assert(M55_POOL_SETS * M55_POOL_WAYS == M55_POOL_SLOTS);
    assert(m55_pool_writable(0, 0, 1));
    assert(!m55_pool_writable(9, 8, 10));
    assert(!m55_pool_writable(10, 10, 10));
    assert(m55_pool_writable(8, 8, 10));
    M55PoolSlot slots[M55_POOL_SLOTS] = {0};
    uint64_t addr = UINT64_C(0x123450000);
    unsigned b = m55_pool_set(addr)*M55_POOL_WAYS;
    assert(m55_pool_pick(slots, addr, 0, 1) == (int)b);
    slots[b] = (M55PoolSlot){9,addr};
    slots[b+1] = (M55PoolSlot){7,addr};
    slots[b+2] = (M55PoolSlot){8,addr};
    assert(m55_pool_pick(slots,addr,8,10) == (int)b+2);
    assert(m55_pool_matches(slots[b+2],addr));
    assert(!m55_pool_matches(slots[b+2],addr+1));
    assert(!m55_pool_matches(slots[b+3],0));
    for (unsigned i=0;i<M55_POOL_WAYS;i++) slots[b+i]=(M55PoolSlot){10,addr};
    assert(m55_pool_pick(slots,addr,10,10) == -1);
    slots[b+3]=(M55PoolSlot){5,addr+1};
    slots[b+4]=(M55PoolSlot){4,addr+2};
    assert(m55_pool_pick(slots,addr,8,11)==(int)b+4);
    static uint8_t src[M55_POOL_SIZE], dst[M55_POOL_SIZE];
    memset(src, 7, sizeof src);
    assert(m55_pool_write(dst,src,false)==M55_POOL_SIZE);
    src[255]=3;
    assert(m55_pool_write(dst,src,true)==M55_POOL_PREFIX);
    assert(!memcmp(src,dst,sizeof src));
    src[256]=5;
    assert(m55_pool_write(dst,src,true)==M55_POOL_SIZE);
    assert(!memcmp(src,dst,sizeof src));
    src[M55_POOL_SIZE-1]=9;
    assert(m55_pool_write(dst,src,true)==M55_POOL_SIZE);
    assert(!memcmp(src,dst,sizeof src));
    M55PoolPolicy p={0};
    for (unsigned i=0;i<M55_POOL_WINDOW;i++) {
        assert(m55_pool_admit(&p));
        assert(m55_pool_observe(&p,false)==(i+1==M55_POOL_WINDOW));
    }
    for (unsigned i=0;i<M55_POOL_COOLDOWN;i++) assert(!m55_pool_admit(&p));
    assert(m55_pool_admit(&p));
    for (unsigned i=0;i<M55_POOL_WINDOW;i++)
        assert(!m55_pool_observe(&p,i<205));
    assert(m55_pool_admit(&p));
    for (unsigned i=0;i<M55_POOL_WINDOW;i++)
        assert(m55_pool_observe(&p,i<204)==(i+1==M55_POOL_WINDOW));
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c = Path(td)/"pool.c"
    exe = Path(td)/"pool"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p = root / "android/botwrecompandroid/app/build.gradle.kts"
s = p.read_text()
replace('versionName = "0.6.4-beta-m55-v8.4"', 'versionName = "0.6.4-beta-m55-v8.5"')
replace("versionCode = 93", "versionCode = 94")
p.write_text(s)
print("PASS: address-indexed slots, retirement, exact snapshots, 5% adaptive cooldown")
