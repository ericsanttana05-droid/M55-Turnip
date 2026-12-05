#!/usr/bin/env python3
"""V9.0: bounded spill selection and byte-exact block updates for retired UBOs."""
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
        raise RuntimeError("Unexpected V9.0 anchor: " + old)
    s = s.replace(old, new, 1)

# A local set can be full even when other slots are retired. Search at
# most 32 additional slots, without waits or modifying retirement rules.
a = s.index("// Both buffers")
b = s.index("static bool m55_pool_enabled", a)
s = s[:a] + r"""
enum { M55_POOL_SPILL_SCAN = 32, M55_POOL_BLOCK = 4096 };
static int m55_pool_spill(const M55PoolSlot *slots, unsigned *cursor,
                          uint64_t addr, uint64_t done, uint64_t pending) {
    int same = -1, empty = -1, oldest = -1;
    unsigned base = m55_pool_set(addr) * M55_POOL_WAYS;
    unsigned start = *cursor;
    for (unsigned i = 0; i < M55_POOL_SPILL_SCAN; ++i) {
        unsigned k = (start + i) % M55_POOL_SLOTS;
        if (k >= base && k < base + M55_POOL_WAYS) continue;
        if (!m55_pool_writable(slots[k].seq, done, pending)) continue;
        if (!slots[k].seq) {
            if (empty < 0) empty = (int)k;
        } else if (slots[k].addr == addr) {
            if (same < 0 || slots[k].seq > slots[same].seq) same = (int)k;
        } else if (oldest < 0 || slots[k].seq < slots[oldest].seq) {
            oldest = (int)k;
        }
    }
    *cursor = (start + M55_POOL_SPILL_SCAN) % M55_POOL_SLOTS;
    return same >= 0 ? same : empty >= 0 ? empty : oldest;
}

// Only the exact contents of a completed same-address snapshot can
// authorize skipping writes. Never skip bytes based on address alone.
// Preserve the first 256-byte update; compare the rest in bounded blocks.
static unsigned m55_pool_write(uint8_t *dst, const uint8_t *src, bool initialized) {
    if (!initialized) {
        memcpy(dst, src, M55_POOL_SIZE);
        return M55_POOL_SIZE;
    }
    memcpy(dst, src, M55_POOL_PREFIX);
    unsigned written = M55_POOL_PREFIX;
    for (unsigned off = M55_POOL_PREFIX; off < M55_POOL_SIZE;) {
        unsigned len = M55_POOL_SIZE - off;
        if (len > M55_POOL_BLOCK) len = M55_POOL_BLOCK;
        if (memcmp(dst + off, src + off, len)) {
            memcpy(dst + off, src + off, len);
            written += len;
        }
        off += len;
    }
    return written;
}
static bool m55_pool_high_yield(unsigned n) {
    return n <= M55_POOL_SIZE / 2;
}
""" + "\n" + s[b:]
replace("static M55PoolPolicy m55_pool_policy;",
        """static M55PoolPolicy m55_pool_policy;
static unsigned m55_pool_spill_cursor;
static _Atomic uint64_t m55_pool_spill_hits, m55_pool_spill_misses;""")
replace("    int k = m55_pool_pick(m55_pool_slots, addr, m55_pool_done, pending);",
        """    int k = m55_pool_pick(m55_pool_slots, addr, m55_pool_done, pending);
    if (k < 0) {
        k = m55_pool_spill(m55_pool_slots, &m55_pool_spill_cursor, addr,
                           m55_pool_done, pending);
        if (k >= 0)
            atomic_fetch_add_explicit(&m55_pool_spill_hits, 1, memory_order_relaxed);
        else
            atomic_fetch_add_explicit(&m55_pool_spill_misses, 1, memory_order_relaxed);
    }""")
replace("    if (n == M55_POOL_PREFIX)\n        atomic_fetch_add_explicit(&m55_pool_partial, 1, memory_order_relaxed);",
        "    if (n < M55_POOL_SIZE)\n        atomic_fetch_add_explicit(&m55_pool_partial, 1, memory_order_relaxed);")
replace("    m55_pool_result(n == M55_POOL_PREFIX);",
        "    m55_pool_result(m55_pool_high_yield(n));")
replace("    m55_pool_policy = (M55PoolPolicy){0};",
        "    m55_pool_policy = (M55PoolPolicy){0};\n    m55_pool_spill_cursor = 0;")
replace('    LOG("[M55 UBO ADDRESS] matched',
        r"""    uint64_t spill_hits = atomic_exchange_explicit(&m55_pool_spill_hits, 0, memory_order_relaxed);
    uint64_t spill_misses = atomic_exchange_explicit(&m55_pool_spill_misses, 0, memory_order_relaxed);
    LOG("[M55 HORIZON MEMORY] spill_hits %llu spill_misses %llu\n",
        (unsigned long long)spill_hits, (unsigned long long)spill_misses);
    LOG("[M55 UBO ADDRESS] matched""")
s = s.replace("[M55 V8.5]", "[M55 V9.0]")
replace("UBO pool ready: 32 sets x 8 ways, 16 MiB, cached coherent memory",
        "UBO pool ready: 32 sets x 8 ways, 32-slot spill, 4 KiB block updates, 16 MiB cached coherent memory")
helper = s[s.index("enum { M55_POOL_SIZE"):s.index("static bool m55_pool_enabled")]
test = r"""
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
""" + helper + r"""
int main(void) {
    assert(M55_POOL_SETS*M55_POOL_WAYS == M55_POOL_SLOTS);
    assert(!m55_pool_writable(0,0,0));
    assert(!m55_pool_writable(10,10,10));
    assert(!m55_pool_writable(9,8,10));
    assert(m55_pool_writable(8,8,10));
    M55PoolSlot slots[M55_POOL_SLOTS] = {0};
    uint64_t addr = UINT64_C(0x123450000);
    unsigned base = m55_pool_set(addr)*M55_POOL_WAYS;
    for (unsigned i=0;i<M55_POOL_SLOTS;i++)
        slots[i]=(M55PoolSlot){10,addr};
    assert(m55_pool_pick(slots,addr,10,10)==-1);
    unsigned other=(base+M55_POOL_WAYS)%M55_POOL_SLOTS;
    unsigned cursor=other;
    assert(m55_pool_spill(slots,&cursor,addr,10,10)==-1);
    slots[other]=(M55PoolSlot){9,addr+1};
    slots[(other+1)%M55_POOL_SLOTS]=(M55PoolSlot){8,addr};
    cursor=other;
    assert(m55_pool_spill(slots,&cursor,addr,9,10)==(int)((other+1)%M55_POOL_SLOTS));
    cursor=other;
    assert(m55_pool_spill(slots,&cursor,addr,7,10)==-1);
    assert(m55_pool_matches(slots[(other+1)%M55_POOL_SLOTS],addr));
    static uint8_t src[M55_POOL_SIZE],dst[M55_POOL_SIZE];
    memset(src,7,sizeof src);
    assert(m55_pool_write(dst,src,false)==M55_POOL_SIZE);
    src[0]=3;
    assert(m55_pool_write(dst,src,true)==M55_POOL_PREFIX);
    src[M55_POOL_PREFIX]=5;
    assert(m55_pool_write(dst,src,true)==M55_POOL_PREFIX+M55_POOL_BLOCK);
    src[M55_POOL_SIZE-1]=9;
    assert(m55_pool_write(dst,src,true)==M55_POOL_PREFIX+M55_POOL_BLOCK-M55_POOL_PREFIX);
    assert(!memcmp(src,dst,sizeof src));
    memset(src,22,sizeof src);
    assert(m55_pool_write(dst,src,true)==M55_POOL_SIZE);
    assert(!memcmp(src,dst,sizeof src));
    assert(m55_pool_high_yield(M55_POOL_PREFIX));
    assert(!m55_pool_high_yield(M55_POOL_SIZE));
    M55PoolPolicy policy={0};
    for(unsigned i=0;i<M55_POOL_WINDOW;i++) {
        assert(m55_pool_admit(&policy));
        assert(m55_pool_observe(&policy,false)==(i+1==M55_POOL_WINDOW));
    }
    for(unsigned i=0;i<M55_POOL_COOLDOWN;i++) assert(!m55_pool_admit(&policy));
    assert(m55_pool_admit(&policy));
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c = Path(td)/"horizon.c"
    exe = Path(td)/"horizon"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p = root / "android/botwrecompandroid/app/build.gradle.kts"
s = p.read_text()
replace('versionName = "0.6.4-beta-m55-v8.5"', 'versionName = "0.6.4-beta-m55-v9.0"')
replace("versionCode = 94", "versionCode = 95")
p.write_text(s)
print("PASS: Horizon bounded spill, GPU retirement, exact block writes and cooldown")
