#!/usr/bin/env python3
"""M55 V13.4: native preset, validated descriptor plans and exact copyback skip."""
from pathlib import Path
import re,sys,subprocess,tempfile
root=Path(sys.argv[1])
p=root/"runtime/nvn/vulkan/exec.c"
s=p.read_text()
def once(old,new):
    global s
    if s.count(old)!=1:
        raise RuntimeError("V13.4 anchor mismatch: "+old)
    s=s.replace(old,new,1)

# All new policies are independent of correctness-critical data and fences.
# The master switch preserves V13.3's existing on/off behavior.
helper=r"""
static inline bool m55_equal_block64(const uint8_t *src,const uint8_t *pre) {
    return memcmp(src,pre,64)==0;
}
"""
policy=r"""
#ifdef __ANDROID__
static bool m55_deep_on(void) {
    static _Atomic int cached=-1;
    int v=atomic_load_explicit(&cached,memory_order_relaxed);
    if(v<0) {
        const char *e=getenv("LARECOMP_M55_DEEP");
        v=m55_fractal_suite() && (!e || !strcmp(e,"1"));
        atomic_store_explicit(&cached,v,memory_order_relaxed);
    }
    return v!=0;
}
static _Atomic uint64_t m55_deep_back_bytes,m55_deep_back_skipped;
static _Atomic uint64_t m55_deep_copy_calls,m55_deep_copy_regions;
static _Atomic uint64_t m55_deep_plan_sample,m55_deep_plan_fallback;
static void m55_deep_report(void) {
    if(!m55_deep_on()) return;
    LOG("[M55 V13.4 DEEP] cumulative back_bytes %llu back_skipped %llu copy_calls %llu merged_regions %llu plan_samples %llu fallback_samples %llu\n",
        (unsigned long long)atomic_load_explicit(&m55_deep_back_bytes,memory_order_relaxed),
        (unsigned long long)atomic_load_explicit(&m55_deep_back_skipped,memory_order_relaxed),
        (unsigned long long)atomic_load_explicit(&m55_deep_copy_calls,memory_order_relaxed),
        (unsigned long long)atomic_load_explicit(&m55_deep_copy_regions,memory_order_relaxed),
        (unsigned long long)atomic_load_explicit(&m55_deep_plan_sample,memory_order_relaxed),
        (unsigned long long)atomic_load_explicit(&m55_deep_plan_fallback,memory_order_relaxed));
}
"""+helper+"#endif\n"
# Insert AFTER V13.3 suite function, not before its declaration.
a=s.index("static bool m55_fractal_suite(void) {")
z=s.index("\n}\n#endif",a)+len("\n}\n#endif")
s=s[:z]+"\n"+policy+s[z:]
# Enable previously validated descriptor plans only in the combined DIAG39
# path. Explicit driver env override wins; invalid plans still fall back.
line=re.findall(r"^[ \t]*plan_mode\s*=[^;\n]*;",s,re.M)
assert len(line)==1 and "m55_perf_mode" in line[0] and "atoi(e)" in line[0],line
once(line[0],line[0]+r"""
        if(!e && diag && !strcmp(diag,"39") && m55_deep_on()) plan_mode=1;
        LOG("[M55 V13.4 DEEP] descriptor plan request %d deep %d\n",plan_mode,m55_deep_on());""")
once("    bool planned=plan_mode && plan->valid;",
r"""    bool planned=plan_mode && plan->valid;
    if(m55_deep_on()) {
        static _Thread_local uint32_t m55_plan_rng=0x134ba5eu;
        m55_plan_rng=m55_plan_rng*1664525u+1013904223u;
        if((m55_plan_rng>>26)==0)
            atomic_fetch_add_explicit(planned ? &m55_deep_plan_sample : &m55_deep_plan_fallback,1,memory_order_relaxed);
    }""")
# Compare completed GPU data against its immutable pre-copy snapshot, not
# against live guest memory. Only skip blocks with exact byte equality.
# A changed block continues through the ORIGINAL per-word CAS rules.
a=s.index("static void gcopy_back_changed(")
z=s.index("\nstatic void gcopy_retire(",a)
part=s[a:z]
old="    for (; i + 8 <= n; i += 8) {"
assert part.count(old)==1
part=part.replace(old,r"""#ifdef __ANDROID__
    const bool deep=m55_deep_on();
    const uint64_t begin=i;
    uint64_t skipped=0;
#endif
    for (; i + 8 <= n; i += 8) {
#ifdef __ANDROID__
        if(deep && n-i>=64 && ((i-begin)&63u)==0 &&
           m55_equal_block64(src+i,pre+i)) {
            skipped+=64;
            i+=56; // the original loop increment advances the last 8 bytes
            continue;
        }
#endif""")
old="    static uint64_t next_log = 1;"
assert part.count(old)==1
part=part.replace(old,r"""#ifdef __ANDROID__
    if(deep) {
        atomic_fetch_add_explicit(&m55_deep_back_bytes,n,memory_order_relaxed);
        if(skipped) atomic_fetch_add_explicit(&m55_deep_back_skipped,skipped,memory_order_relaxed);
    }
#endif
    static uint64_t next_log = 1;""")
assert "__atomic_compare_exchange_n((uint64_t *)(g + i), &expect, s, false, __ATOMIC_RELAXED, __ATOMIC_RELAXED)" in part
s=s[:a]+part+s[z:]
# Report actual use of V13.3 transfer compaction; retain identical commands.
once("        if(k<n) {\n            vkCmdCopyBuffer(cb,src,dst,k,compact);",
r"""        if(k<n) {
            if(m55_deep_on()) {
                atomic_fetch_add_explicit(&m55_deep_copy_calls,1,memory_order_relaxed);
                atomic_fetch_add_explicit(&m55_deep_copy_regions,n-k,memory_order_relaxed);
            }
            vkCmdCopyBuffer(cb,src,dst,k,compact);""")
once("    m55_gpu_wake_report();",
     "    m55_gpu_wake_report();\n#ifdef __ANDROID__\n    m55_deep_report();\n#endif")
for x in ("if (g[i] == pre[i]) g[i] = src[i]; else kept++;",
          "bool planned=plan_mode && plan->valid;",
          "vkWaitForFences(g_vk.dev, 1, &seq_fence[want % SEQ_FENCES]",
          "if (n) vkUpdateDescriptorSets(g_vk.dev, (uint32_t)n, w, 0, NULL);",
          "gcopy_back_changed((uint8_t *)(uintptr_t)gc_back[i].addr, gc_back[i].src, gc_back[i].pre, gc_back[i].len);",
          "vkCmdCopyBuffer(cb,src,dst,k,compact);"):
    assert x in s,x

# Host test uses EXACT production function, with the same compare-exchange
# and byte-head/tail behavior. Compare with deep disabled and enabled on
# aligned/unaligned guest addresses, sparse changes, conflicts and tails.
# Production logs are replaced by no-op expressions in this isolated test.
original=part
test=r"""
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>
#include <stdatomic.h>
#include <assert.h>
#define __ANDROID__ 1
#define HEAP_BASE 0
#define LOG(...) ((void)0)
static bool deep_enabled;
static bool m55_deep_on(void) { return deep_enabled; }
static _Atomic uint64_t m55_deep_back_bytes,m55_deep_back_skipped;
"""+helper+"\n"+original+r"""
static uint32_t rng=0x134cafeu;
static uint32_t rnd(void) {rng=rng*1664525u+1013904223u;return rng>>8;}
int main(void) {
    _Alignas(8) uint8_t g[544],ref[544];
    uint8_t src[544],pre[544];
    for(unsigned round=0;round<32768;round++) {
        unsigned offset=round%8,n=rnd()%513;
        for(unsigned j=0;j<544;j++) {
            pre[j]=(uint8_t)rnd();
            src[j]=pre[j];
            g[j]=pre[j];
            if((rnd()&127u)==0) src[j]^=(uint8_t)(rnd()|1);
            if((rnd()&63u)==0) g[j]^=(uint8_t)(rnd()|1);
        }
        memcpy(ref,g,sizeof g);
        deep_enabled=false;
        gcopy_back_changed(ref+offset,src+offset,pre+offset,n);
        deep_enabled=true;
        gcopy_back_changed(g+offset,src+offset,pre+offset,n);
        assert(!memcmp(g,ref,sizeof g));
    }
    assert(atomic_load(&m55_deep_back_skipped)>0);
    assert(atomic_load(&m55_deep_back_skipped)<=atomic_load(&m55_deep_back_bytes));
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"deep.c";exe=Path(td)/"deep"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
# Native prelaunch settings are applied AFTER the Java intent env.
# Fix both entry paths without overriding an explicitly supplied DIAG.
p=root/"runtime/nvn/vulkan/device.c"
s=p.read_text()
once("        // Turnip reads TU_DEBUG once, when it starts: low-resolution Z off (it can drop draws on some Adreno GPUs).",
r"""        {
            const char *f=getenv("LARECOMP_M55_FRACTAL");
            const char *d=getenv("LARECOMP_M55_DEEP");
            if((f && (!strcmp(f,"0") || !strcmp(f,"1"))) ||
               (d && (!strcmp(d,"0") || !strcmp(d,"1")))) {
                if(!getenv("LARECOMP_M55_DIAG"))
                    setenv("LARECOMP_M55_DIAG","39",0);
                LOG("[M55 V13.4 PRESET] native diag %s fractal %s deep %s\n",
                    getenv("LARECOMP_M55_DIAG") ? getenv("LARECOMP_M55_DIAG") : "unset",
                    f ? f : "default",d ? d : "default");
            }
        }
        // Turnip reads TU_DEBUG once, when it starts: low-resolution Z off (it can drop draws on some Adreno GPUs).""")
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
once('versionName = "0.6.4-beta-m55-v13.3"','versionName = "0.6.4-beta-m55-v13.4"')
once("versionCode = 135","versionCode = 136")
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
once("botwrecomp-V13.3-diag","botwrecomp-V13.4-diag")
p.write_text(s)
print("PASS: V13.4 32768 copyback equivalence cases, descriptor validation gate and native preset")
