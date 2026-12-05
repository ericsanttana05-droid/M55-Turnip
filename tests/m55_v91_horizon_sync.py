#!/usr/bin/env python3
"""V9.1: exact two-level UBO comparison and sampled CPU phase telemetry."""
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
        raise RuntimeError("Unexpected V9.1 anchor: " + old)
    s = s.replace(old, new, 1)

a = s.index("// Only the exact contents of a completed same-address snapshot")
b = s.index("static bool m55_pool_high_yield", a)
s = s[:a] + r"""
// Full byte equality remains mandatory. A coarse hit skips fine comparisons;
// only differing pages are refined to 256-byte blocks. The first block
// is always written, just as in V9.0. The source is consumed under the
// existing guest_copy serialization assumptions.
enum { M55_FINE = 256, M55_FINE_GROUP = 16, M55_FINE_PAGES = 16 };
typedef struct { uint16_t mask[M55_FINE_PAGES]; } M55FinePlan;
static M55FinePlan m55_fine_plan(const uint8_t *dst, const uint8_t *src,
                                bool initialized) {
    M55FinePlan plan = {{0}};
    if (!initialized) {
        for (unsigned i=0;i<M55_FINE_PAGES;i++) plan.mask[i]=UINT16_MAX;
        return plan;
    }
    for (unsigned page=0;page<M55_FINE_PAGES;page++) {
        unsigned base=page*M55_POOL_BLOCK;
        unsigned first=page==0 ? 1u : 0u;
        unsigned off=base+first*M55_FINE;
        uint16_t mask=page==0 ? 1u : 0u;
        if (memcmp(dst+off,src+off,M55_POOL_BLOCK-first*M55_FINE)) {
            for (unsigned j=first;j<M55_FINE_GROUP;j++) {
                off=base+j*M55_FINE;
                if (memcmp(dst+off,src+off,M55_FINE))
                    mask |= (uint16_t)(1u<<j);
            }
        }
        plan.mask[page]=mask;
    }
    return plan;
}
static unsigned m55_fine_apply(uint8_t *dst,const uint8_t *src,M55FinePlan plan) {
    unsigned written=0;
    for (unsigned page=0;page<M55_FINE_PAGES;page++) {
        unsigned mask=plan.mask[page], base=page*M55_POOL_BLOCK;
        if (!mask) continue;
        if (mask==UINT16_MAX) {
            memcpy(dst+base,src+base,M55_POOL_BLOCK);
            written+=M55_POOL_BLOCK;
            continue;
        }
        for (unsigned j=0;j<M55_FINE_GROUP;) {
            if (!(mask&(1u<<j))) { ++j; continue; }
            unsigned first=j++;
            while (j<M55_FINE_GROUP && (mask&(1u<<j))) ++j;
            unsigned off=base+first*M55_FINE, len=(j-first)*M55_FINE;
            memcpy(dst+off,src+off,len);
            written+=len;
        }
    }
    return written;
}
""" + "\n" + s[b:]
replace("static unsigned m55_pool_spill_cursor;",
        """static unsigned m55_pool_spill_cursor;
static uint64_t m55_fine_sample_seq;
static _Atomic uint64_t m55_fine_samples, m55_fine_compare_ns, m55_fine_copy_ns;
static _Atomic uint64_t m55_fine_select_samples, m55_fine_select_ns;
static _Atomic uint64_t m55_fine_completion_calls, m55_fine_completion_ns;""")
replace("        m55_pool_done = vk_completed_seq();",
        """        uint64_t qt = SDL_GetTicksNS();
        m55_pool_done = vk_completed_seq();
        atomic_fetch_add_explicit(&m55_fine_completion_ns, SDL_GetTicksNS()-qt, memory_order_relaxed);
        atomic_fetch_add_explicit(&m55_fine_completion_calls, 1, memory_order_relaxed);""")
replace("    int k = m55_pool_pick(m55_pool_slots, addr, m55_pool_done, pending);",
        """    bool sample = (m55_fine_sample_seq++ & 127u) == 0;
    uint64_t select_start = sample ? SDL_GetTicksNS() : 0;
    int k = m55_pool_pick(m55_pool_slots, addr, m55_pool_done, pending);""")
replace("    if (k < 0) {\n        atomic_fetch_add_explicit(&m55_pool_busy, 1, memory_order_relaxed);",
        """    if (sample) {
        atomic_fetch_add_explicit(&m55_fine_select_ns, SDL_GetTicksNS()-select_start, memory_order_relaxed);
        atomic_fetch_add_explicit(&m55_fine_select_samples, 1, memory_order_relaxed);
    }
    if (k < 0) {
        atomic_fetch_add_explicit(&m55_pool_busy, 1, memory_order_relaxed);""")
replace("    unsigned n = m55_pool_write(dst, (const uint8_t *)(uintptr_t)addr, initialized);",
        """    const uint8_t *src = (const uint8_t *)(uintptr_t)addr;
    uint64_t t0 = sample ? SDL_GetTicksNS() : 0;
    M55FinePlan plan = m55_fine_plan(dst, src, initialized);
    uint64_t t1 = sample ? SDL_GetTicksNS() : 0;
    unsigned n = m55_fine_apply(dst, src, plan);
    if (sample) {
        atomic_fetch_add_explicit(&m55_fine_compare_ns, t1-t0, memory_order_relaxed);
        atomic_fetch_add_explicit(&m55_fine_copy_ns, SDL_GetTicksNS()-t1, memory_order_relaxed);
        atomic_fetch_add_explicit(&m55_fine_samples, 1, memory_order_relaxed);
    }""")
replace("    if (initialized)\n        atomic_fetch_add_explicit(&m55_pool_compared, M55_POOL_SIZE - M55_POOL_PREFIX, memory_order_relaxed);",
        """    if (initialized) {
        uint64_t compare_budget = M55_POOL_SIZE - M55_POOL_PREFIX;
        for (unsigned page=0;page<M55_FINE_PAGES;page++)
            if (plan.mask[page] & (page==0 ? 0xfffeu : 0xffffu))
                compare_budget += M55_POOL_BLOCK - (page==0 ? M55_POOL_PREFIX : 0u);
        atomic_fetch_add_explicit(&m55_pool_compared, compare_budget, memory_order_relaxed);
    }""")
replace("    m55_pool_spill_cursor = 0;",
        "    m55_pool_spill_cursor = 0;\n    m55_fine_sample_seq = 0;")
replace('    LOG("[M55 HORIZON MEMORY] spill_hits',
        r"""    uint64_t samples = atomic_exchange_explicit(&m55_fine_samples, 0, memory_order_relaxed);
    uint64_t compare_ns = atomic_exchange_explicit(&m55_fine_compare_ns, 0, memory_order_relaxed);
    uint64_t copy_ns = atomic_exchange_explicit(&m55_fine_copy_ns, 0, memory_order_relaxed);
    uint64_t select_samples = atomic_exchange_explicit(&m55_fine_select_samples, 0, memory_order_relaxed);
    uint64_t select_ns = atomic_exchange_explicit(&m55_fine_select_ns, 0, memory_order_relaxed);
    uint64_t completion_calls = atomic_exchange_explicit(&m55_fine_completion_calls, 0, memory_order_relaxed);
    uint64_t completion_ns = atomic_exchange_explicit(&m55_fine_completion_ns, 0, memory_order_relaxed);
    LOG("[M55 HORIZON SYNC] samples %llu compare_plan_ns %llu copy_apply_ns %llu select_samples %llu select_ns %llu completion_calls %llu completion_query_ns %llu\n",
        (unsigned long long)samples, (unsigned long long)compare_ns,
        (unsigned long long)copy_ns, (unsigned long long)select_samples,
        (unsigned long long)select_ns, (unsigned long long)completion_calls,
        (unsigned long long)completion_ns);
    LOG("[M55 HORIZON MEMORY] spill_hits""")
s = s.replace("[M55 V9.0]", "[M55 V9.1]")
replace("32-slot spill, 4 KiB block updates, 16 MiB",
        "32-slot spill, 4 KiB coarse / 256-byte fine updates, 16 MiB")
# Test the exact new helpers with deterministic sparse and dense mutations.
helper = s[s.index("enum { M55_POOL_SIZE"):s.index("static bool m55_pool_enabled")]
test = r"""
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
""" + helper + r"""
int main(void) {
    assert(M55_FINE*M55_FINE_GROUP==M55_POOL_BLOCK);
    assert(M55_FINE_PAGES*M55_POOL_BLOCK==M55_POOL_SIZE);
    assert((unsigned)M55_FINE==(unsigned)M55_POOL_PREFIX);
    static uint8_t src[M55_POOL_SIZE],dst[M55_POOL_SIZE];
    memset(src,7,sizeof src);
    assert(m55_fine_apply(dst,src,m55_fine_plan(dst,src,false))==M55_POOL_SIZE);
    assert(!memcmp(src,dst,sizeof src));
    assert(m55_fine_apply(dst,src,m55_fine_plan(dst,src,true))==256);
    src[0]=1; src[256]=2; src[65535]=3;
    assert(m55_fine_apply(dst,src,m55_fine_plan(dst,src,true))==768);
    assert(!memcmp(src,dst,sizeof src));
    memset(src+4096,42,4096);
    assert(m55_fine_apply(dst,src,m55_fine_plan(dst,src,true))==4352);
    assert(!memcmp(src,dst,sizeof src));
    memset(src,99,sizeof src);
    assert(m55_fine_apply(dst,src,m55_fine_plan(dst,src,true))==M55_POOL_SIZE);
    assert(!memcmp(src,dst,sizeof src));
    uint32_t rng=12345;
    for (unsigned n=0;n<512;n++) {
        for (unsigned j=0;j<(n%33);j++) {
            rng=rng*1664525u+1013904223u;
            src[rng%M55_POOL_SIZE]^=(uint8_t)(1u+(rng>>24));
        }
        unsigned expected=256;
        for (unsigned off=256;off<M55_POOL_SIZE;off+=256)
            if (memcmp(src+off,dst+off,256)) expected+=256;
        assert(m55_fine_apply(dst,src,m55_fine_plan(dst,src,true))==expected);
        assert(!memcmp(src,dst,sizeof src));
    }
    M55PoolSlot slots[M55_POOL_SLOTS]={0};
    unsigned cursor=0;
    assert(m55_pool_pick(slots,7,0,1)>=0);
    assert(m55_pool_spill(slots,&cursor,7,0,1)>=0);
    assert(!m55_pool_matches(slots[0],0));
    assert(!m55_pool_writable(1,1,1));
    assert(!m55_pool_writable(2,1,3));
    assert(m55_pool_high_yield(256));
    M55PoolPolicy policy={0};
    assert(m55_pool_admit(&policy));
    assert(!m55_pool_observe(&policy,true));
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"fine.c"
    exe=Path(td)/"fine"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v9.0"', 'versionName = "0.6.4-beta-m55-v9.1"')
replace("versionCode = 95","versionCode = 96")
p.write_text(s)
print("PASS: Horizon exact coarse/fine update, deterministic byte equality and retirement")
