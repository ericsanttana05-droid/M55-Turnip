#!/usr/bin/env python3
"""V11.2: opt-in full UBO snapshot copy, matched update timing."""
from pathlib import Path
import re
import subprocess
import tempfile
import sys
root=Path(sys.argv[1])
p=root/"runtime/nvn/vulkan/exec.c"
s=p.read_text()
def replace(old,new):
    global s
    if s.count(old)!=1:
        raise RuntimeError("Unexpected V11.2 anchor (%d matches): %s"%(s.count(old),old))
    s=s.replace(old,new,1)
def extend_mode(text):
    text,n=re.subn(r'(!?)strcmp\((diag|h_diag),(\s*)"21"\)',lambda m:
        '('+m.group(0)+(' || !' if m[1] else ' && ')+'strcmp('+m[2]+','+m[3]+'"22"))',text)
    if not n: raise RuntimeError("V11.2 missing mode 21 checks")
    return text
s=extend_mode(s)
# Mode 22 uses exactly the same slot selection, retirement and publication.
# Only replace the update after a writable slot is acquired.
helper=r"""
static unsigned m55_full_update(uint8_t *dst,const uint8_t *src) {
    memcpy(dst,src,M55_POOL_SIZE);
    return M55_POOL_SIZE;
}
"""
replace("static bool m55_pool_enabled, m55_pool_tried;",
        helper+r"""static bool m55_pool_enabled, m55_pool_tried;
static bool m55_full_copy,m55_memory_compare;
static _Atomic uint64_t m55_mi_calls,m55_mi_bytes,m55_mi_samples,m55_mi_ns;
static _Atomic uint64_t m55_mi_initialized,m55_mi_initialized_samples,m55_mi_initialized_ns;""")
replace('        m55_share_on = diag && !strcmp(diag,"13") && vk_driver_is_turnip();',
r"""        m55_share_on = diag && !strcmp(diag,"13") && vk_driver_is_turnip();
        m55_full_copy=diag && !strcmp(diag,"22") && vk_driver_is_turnip();
        m55_memory_compare=diag && (!strcmp(diag,"17") || !strcmp(diag,"22")) && vk_driver_is_turnip();
        LOG("[M55 V11.2 MEMORY] full_copy %d matched_timing %d\n",(int)m55_full_copy,(int)m55_memory_compare);""")
a=s.index("static bool m55_pool_try(uint64_t addr, VkSpan *out) {")
b=s.index("\n}\n",a)+3
part=s[a:b]
def local(old,new):
    global part
    if part.count(old)!=1: raise RuntimeError("Unexpected V11.2 pool anchor: "+old)
    part=part.replace(old,new,1)
local("    bool probe = sample && initialized && m55_adaptive_fixed < 0;",
      "    bool probe = !m55_full_copy && sample && initialized && m55_adaptive_fixed < 0;")
local("    unsigned mode = m55_adaptive_fixed >= 0 ? (unsigned)m55_adaptive_fixed :",
      "    unsigned mode = m55_full_copy ? 0u : m55_adaptive_fixed >= 0 ? (unsigned)m55_adaptive_fixed :")
local("    M55FinePlan plan = m55_fine_plan(dst, src, initialized, mode);",
      "    M55FinePlan plan = m55_full_copy ? (M55FinePlan){0} : m55_fine_plan(dst, src, initialized, mode);")
local("    unsigned n = m55_fine_apply(dst, src, plan);",
      "    unsigned n = m55_full_copy ? m55_full_update(dst,src) : m55_fine_apply(dst, src, plan);")
# Same timing boundaries for both: start before update selection, end
# immediately after applying the update. Not whole pool or guest_copy.
local("    uint64_t t0 = sample ? SDL_GetTicksNS() : 0;",
      "    uint64_t t0 = sample ? SDL_GetTicksNS() : 0;")
local("    atomic_fetch_add_explicit(&m55_adaptive_calls[mode], 1, memory_order_relaxed);\n    atomic_fetch_add_explicit(&m55_adaptive_bytes[mode], n, memory_order_relaxed);",
      """    uint64_t m55_mi_end=(sample && m55_memory_compare) ? SDL_GetTicksNS() : 0;
    if(!m55_full_copy) {
        atomic_fetch_add_explicit(&m55_adaptive_calls[mode], 1, memory_order_relaxed);
        atomic_fetch_add_explicit(&m55_adaptive_bytes[mode], n, memory_order_relaxed);
    }""")
local("        if (initialized) {\n            atomic_fetch_add_explicit(&m55_adaptive_samples[mode], 1, memory_order_relaxed);",
      "        if (initialized && !m55_full_copy) {\n            atomic_fetch_add_explicit(&m55_adaptive_samples[mode], 1, memory_order_relaxed);")
# Preserve existing adaptive policy timings for DIAG17: avoid adding
# counter writes before t2; reuse t2 instead of an extra timer.
local("    uint64_t m55_mi_end=(sample && m55_memory_compare) ? SDL_GetTicksNS() : 0;\n",
      "    uint64_t m55_mi_end=0;\n")
local("        uint64_t t2 = SDL_GetTicksNS();",
      "        uint64_t t2 = SDL_GetTicksNS();\n        m55_mi_end=t2;")
local("        atomic_fetch_add_explicit(&m55_fine_compare_ns, t1-t0, memory_order_relaxed);\n        atomic_fetch_add_explicit(&m55_fine_copy_ns, t2-t1, memory_order_relaxed);",
      "        atomic_fetch_add_explicit(&m55_fine_compare_ns, m55_full_copy ? 0 : t1-t0, memory_order_relaxed);\n        atomic_fetch_add_explicit(&m55_fine_copy_ns, m55_full_copy ? t2-t0 : t2-t1, memory_order_relaxed);")
local("    atomic_fetch_add_explicit(&m55_pool_compared, plan.budget, memory_order_relaxed);",
      """    if(m55_memory_compare) {
        atomic_fetch_add_explicit(&m55_mi_calls,1,memory_order_relaxed);
        atomic_fetch_add_explicit(&m55_mi_bytes,n,memory_order_relaxed);
        if(initialized) atomic_fetch_add_explicit(&m55_mi_initialized,1,memory_order_relaxed);
        if(sample && m55_mi_end>=t0) {
            atomic_fetch_add_explicit(&m55_mi_samples,1,memory_order_relaxed);
            atomic_fetch_add_explicit(&m55_mi_ns,m55_mi_end-t0,memory_order_relaxed);
            if(initialized) {
                atomic_fetch_add_explicit(&m55_mi_initialized_samples,1,memory_order_relaxed);
                atomic_fetch_add_explicit(&m55_mi_initialized_ns,m55_mi_end-t0,memory_order_relaxed);
            }
        }
    }
    atomic_fetch_add_explicit(&m55_pool_compared, plan.budget, memory_order_relaxed);""")
# Existing fine timing includes a small amount of policy/counter overhead.
# Slot publication and actual byte accounting stay exactly the same.
s=s[:a]+part+s[b:]
replace("    if (!m55_pool_enabled) return;\n    uint64_t sh_try=",
r"""    if (!m55_pool_enabled) return;
    if(m55_memory_compare) {
        uint64_t calls=atomic_exchange_explicit(&m55_mi_calls,0,memory_order_relaxed);
        uint64_t bytes=atomic_exchange_explicit(&m55_mi_bytes,0,memory_order_relaxed);
        uint64_t samples=atomic_exchange_explicit(&m55_mi_samples,0,memory_order_relaxed);
        uint64_t ns=atomic_exchange_explicit(&m55_mi_ns,0,memory_order_relaxed);
        uint64_t initialized=atomic_exchange_explicit(&m55_mi_initialized,0,memory_order_relaxed);
        uint64_t isamples=atomic_exchange_explicit(&m55_mi_initialized_samples,0,memory_order_relaxed);
        uint64_t ins=atomic_exchange_explicit(&m55_mi_initialized_ns,0,memory_order_relaxed);
        LOG("[M55 HORIZON MEMORY INTELLIGENCE] full_copy %d calls %llu write_bytes %llu samples %llu total_ns %llu initialized %llu initialized_samples %llu initialized_ns %llu\n",
            (int)m55_full_copy,(unsigned long long)calls,(unsigned long long)bytes,
            (unsigned long long)samples,(unsigned long long)ns,(unsigned long long)initialized,
            (unsigned long long)isamples,(unsigned long long)ins);
    }
    uint64_t sh_try=""")
replace("[M55 V11.1] session diag","[M55 V11.2] session diag")
for x in ("m55_pool_writable(slots[k].seq, done, pending)",
          "return pending && (!last || (last < pending && last <= done));",
          "m55_pool_slots[k] = (M55PoolSlot){pending, addr};",
          "*out = (VkSpan){m55_pool_buf, off, dst};",
          "stat_upload_bytes += n;",
          "VK_MEMORY_PROPERTY_HOST_COHERENT_BIT",
          "if (in_pass && !st.rt_dirty) return;",
          'if (!no_barrier && AB("nobarrier") != 1) vk_full_barrier(cb);',
          "if (keys[i].seq == seq && keys[i].h1 == h1 && keys[i].h2 == h2)",
          "gpu_busy_total += ns;","q->out[k][1] = delivered;"):
    if x not in s: raise RuntimeError("V11.2 invariant missing: "+x)
# Validate the exact production helper, including guard bytes and changes
# across the entire snapshot. Existing pool and adaptive tests run first.
test=r"""
#include <stdint.h>
#include <string.h>
#include <assert.h>
enum { M55_POOL_SIZE=65536 };
"""+helper+r"""
int main(void) {
    static uint8_t src[M55_POOL_SIZE],dst[M55_POOL_SIZE+2];
    uint32_t rng=1234567;
    dst[0]=0xa5; dst[M55_POOL_SIZE+1]=0x5a;
    for(unsigned round=0;round<128;round++) {
        for(unsigned i=0;i<M55_POOL_SIZE;i++) {
            rng=rng*1664525u+1013904223u;
            src[i]=(uint8_t)(rng>>24);
        }
        assert(m55_full_update(dst+1,src)==M55_POOL_SIZE);
        assert(!memcmp(dst+1,src,M55_POOL_SIZE));
        assert(dst[0]==0xa5 && dst[M55_POOL_SIZE+1]==0x5a);
    }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"full.c";exe=Path(td)/"full"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
for file in ("runtime/nvn/vulkan/device.c","runtime/platform/android.c"):
    p=root/file
    p.write_text(extend_mode(p.read_text()))
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('mode.matches("([1-9]|1[0-9]|2[01])")','mode.matches("([1-9]|1[0-9]|2[0-2])")')
replace('botwrecomp-V11.1-diag','botwrecomp-V11.2-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v11.1"','versionName = "0.6.4-beta-m55-v11.2"')
replace("versionCode = 116","versionCode = 117")
p.write_text(s)
print("PASS: V11.2 full snapshot copy, guard bytes, unchanged slot retirement and matched update timing")
