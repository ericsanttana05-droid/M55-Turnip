#!/usr/bin/env python3
"""V9.2: bounded CPU-time-adaptive exact UBO update modes."""
from pathlib import Path
import subprocess
import tempfile
import sys
root=Path(sys.argv[1])
p=root/"runtime/nvn/vulkan/exec.c"
s=p.read_text()
def replace(old,new):
    global s
    if s.count(old)!=1:
        raise RuntimeError("Unexpected V9.2 anchor: "+old)
    s=s.replace(old,new,1)

a=s.index("// Full byte equality remains mandatory.")
b=s.index("static unsigned m55_fine_apply",a)
s=s[:a]+r"""
// Every skipped byte is still covered by an exact comparison. The first
// 256 bytes are always copied. Mode 0 uses the V9.0 offset-relative blocks;
// modes 1 and 2 refine unequal aligned pages with 1 KiB / 256-byte groups.
enum { M55_FINE=256, M55_FINE_GROUP=16, M55_FINE_PAGES=16,
       M55_ADAPT_MODES=3, M55_ADAPT_ROUND=16 };
typedef struct { uint16_t mask[M55_FINE_PAGES]; uint32_t budget; } M55FinePlan;
static void m55_mark(M55FinePlan *p,unsigned off,unsigned len) {
    for (unsigned i=off/M55_FINE;i<(off+len)/M55_FINE;i++)
        p->mask[i/M55_FINE_GROUP] |= (uint16_t)(1u<<(i%M55_FINE_GROUP));
}
static M55FinePlan m55_fine_plan(const uint8_t *dst,const uint8_t *src,
                                 bool initialized,unsigned mode) {
    M55FinePlan plan={0};
    if (!initialized) {
        for(unsigned i=0;i<M55_FINE_PAGES;i++) plan.mask[i]=UINT16_MAX;
        return plan;
    }
    plan.mask[0]=1;
    if (mode==0) {
        for(unsigned off=M55_FINE;off<M55_POOL_SIZE;) {
            unsigned len=M55_POOL_SIZE-off;
            if(len>M55_POOL_BLOCK) len=M55_POOL_BLOCK;
            plan.budget+=len;
            if(memcmp(dst+off,src+off,len)) m55_mark(&plan,off,len);
            off+=len;
        }
        return plan;
    }
    unsigned step=mode==1 ? 4u : 1u;
    for(unsigned page=0;page<M55_FINE_PAGES;page++) {
        unsigned base=page*M55_POOL_BLOCK, first=page==0 ? 1u : 0u;
        unsigned off=base+first*M55_FINE, len=M55_POOL_BLOCK-first*M55_FINE;
        plan.budget+=len;
        if(!memcmp(dst+off,src+off,len)) continue;
        for(unsigned j=first;j<M55_FINE_GROUP;) {
            unsigned end=((j/step)+1)*step;
            off=base+j*M55_FINE;
            len=(end-j)*M55_FINE;
            plan.budget+=len;
            if(memcmp(dst+off,src+off,len)) m55_mark(&plan,off,len);
            j=end;
        }
    }
    return plan;
}
// Only sampled, already initialized snapshots inform the policy. Alternate
// probes; unsampled calls use the incumbent. Require 5% improvement to
// switch, and clamp outliers to avoid single scheduler stalls dominating.
typedef struct {
    unsigned active,probe,count[M55_ADAPT_MODES];
    uint64_t total[M55_ADAPT_MODES];
} M55Adaptive;
static unsigned m55_adapt_choose(M55Adaptive *p,bool probe) {
    if(!probe) return p->active;
    unsigned mode=p->probe;
    p->probe=(p->probe+1)%M55_ADAPT_MODES;
    return mode;
}
static void m55_adapt_observe(M55Adaptive *p,unsigned mode,uint64_t ns) {
    if(ns>100000u) ns=100000u;
    p->total[mode]+=ns;
    ++p->count[mode];
    for(unsigned i=0;i<M55_ADAPT_MODES;i++)
        if(p->count[i]<M55_ADAPT_ROUND) return;
    unsigned best=p->active;
    for(unsigned i=0;i<M55_ADAPT_MODES;i++)
        if(p->total[i]*p->count[best]<p->total[best]*p->count[i]) best=i;
    if(best!=p->active &&
       p->total[best]*p->count[p->active]*100u <
       p->total[p->active]*p->count[best]*95u) p->active=best;
    memset(p->count,0,sizeof p->count);
    memset(p->total,0,sizeof p->total);
}
"""+"\n"+s[b:]
replace("static uint64_t m55_fine_sample_seq;",
        """static uint64_t m55_fine_sample_seq;
static M55Adaptive m55_adaptive;
static int m55_adaptive_fixed = -1;
static _Atomic unsigned m55_adaptive_active;
static _Atomic uint64_t m55_adaptive_calls[3], m55_adaptive_bytes[3];
static _Atomic uint64_t m55_adaptive_samples[3], m55_adaptive_ns[3];""")
replace("    M55FinePlan plan = m55_fine_plan(dst, src, initialized);",
        """    bool probe = sample && initialized && m55_adaptive_fixed < 0;
    unsigned mode = m55_adaptive_fixed >= 0 ? (unsigned)m55_adaptive_fixed :
                    m55_adapt_choose(&m55_adaptive, probe);
    M55FinePlan plan = m55_fine_plan(dst, src, initialized, mode);""")
replace("    if (sample) {\n        atomic_fetch_add_explicit(&m55_fine_compare_ns, t1-t0, memory_order_relaxed);\n        atomic_fetch_add_explicit(&m55_fine_copy_ns, SDL_GetTicksNS()-t1, memory_order_relaxed);",
        """    atomic_fetch_add_explicit(&m55_adaptive_calls[mode], 1, memory_order_relaxed);
    atomic_fetch_add_explicit(&m55_adaptive_bytes[mode], n, memory_order_relaxed);
    if (sample) {
        uint64_t t2 = SDL_GetTicksNS();
        if (initialized) {
            atomic_fetch_add_explicit(&m55_adaptive_samples[mode], 1, memory_order_relaxed);
            atomic_fetch_add_explicit(&m55_adaptive_ns[mode], t2-t0, memory_order_relaxed);
        }
        if (probe) {
            m55_adapt_observe(&m55_adaptive, mode, t2-t0);
            atomic_store_explicit(&m55_adaptive_active, m55_adaptive.active, memory_order_relaxed);
        }
        atomic_fetch_add_explicit(&m55_fine_compare_ns, t1-t0, memory_order_relaxed);
        atomic_fetch_add_explicit(&m55_fine_copy_ns, t2-t1, memory_order_relaxed);""")
a=s.index("    if (initialized) {\n        uint64_t compare_budget = M55_POOL_SIZE")
b=s.index("    if (n < M55_POOL_SIZE)",a)
s=s[:a]+"""    atomic_fetch_add_explicit(&m55_pool_compared, plan.budget, memory_order_relaxed);
"""+s[b:]
replace("    m55_fine_sample_seq = 0;",
        """    m55_fine_sample_seq = 0;
    m55_adaptive = (M55Adaptive){0};
    atomic_store_explicit(&m55_adaptive_active, m55_adaptive_fixed >= 0 ?
                         (unsigned)m55_adaptive_fixed : 0u, memory_order_relaxed);""")
replace('    LOG("[M55 HORIZON MEMORY] spill_hits',
        r"""    static const char *const modes[3] = {"4KiB","1KiB","256B"};
    for(unsigned i=0;i<3;i++) {
        uint64_t ac=atomic_exchange_explicit(&m55_adaptive_calls[i],0,memory_order_relaxed);
        uint64_t ab=atomic_exchange_explicit(&m55_adaptive_bytes[i],0,memory_order_relaxed);
        uint64_t an=atomic_exchange_explicit(&m55_adaptive_samples[i],0,memory_order_relaxed);
        uint64_t at=atomic_exchange_explicit(&m55_adaptive_ns[i],0,memory_order_relaxed);
        LOG("[M55 HORIZON ADAPT] mode %s active %u calls %llu write_bytes %llu samples %llu total_ns %llu\n",
            modes[i],atomic_load_explicit(&m55_adaptive_active,memory_order_relaxed),
            (unsigned long long)ac,(unsigned long long)ab,(unsigned long long)an,(unsigned long long)at);
    }
    LOG("[M55 HORIZON MEMORY] spill_hits""")
old='diag && (!strcmp(diag, "1") || !strcmp(diag, "2"))'
new='diag && (!strcmp(diag, "1") || !strcmp(diag, "2") || !strcmp(diag, "3") || !strcmp(diag, "4") || !strcmp(diag, "5"))'
if s.count(old)!=2: raise RuntimeError("Unexpected exec diag anchors")
s=s.replace(old,new)
replace('        m55_pool_enabled = diag && !strcmp(diag, "2");',
        """        m55_pool_enabled = diag && (!strcmp(diag, "2") || !strcmp(diag, "3") ||
                                    !strcmp(diag, "4") || !strcmp(diag, "5"));
        m55_adaptive_fixed = diag && !strcmp(diag, "3") ? 0 :
                             diag && !strcmp(diag, "4") ? 1 :
                             diag && !strcmp(diag, "5") ? 2 : -1;
        atomic_store_explicit(&m55_adaptive_active, m55_adaptive_fixed >= 0 ?
                              (unsigned)m55_adaptive_fixed : 0u,memory_order_relaxed);""")
s=s.replace("[M55 V9.1]","[M55 V9.2]")
replace("4 KiB coarse / 256-byte fine updates","adaptive 4 KiB / 1 KiB / 256-byte updates")
helper=s[s.index("enum { M55_POOL_SIZE"):s.index("static bool m55_pool_enabled")]
test=r"""
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
"""+helper+r"""
int main(void) {
    static uint8_t src[M55_POOL_SIZE],dst[M55_POOL_SIZE];
    for(unsigned mode=0;mode<3;mode++) {
        memset(src,7,sizeof src);
        assert(m55_fine_apply(dst,src,m55_fine_plan(dst,src,false,mode))==M55_POOL_SIZE);
        src[256]=2;
        M55FinePlan plan=m55_fine_plan(dst,src,true,mode);
        assert(m55_fine_apply(dst,src,plan)==(mode==0?4352u:mode==1?1024u:512u));
        assert(!memcmp(src,dst,sizeof src));
        src[65535]=3;
        assert(m55_fine_apply(dst,src,m55_fine_plan(dst,src,true,mode))>256u);
        assert(!memcmp(src,dst,sizeof src));
        uint32_t rng=12345;
        for(unsigned n=0;n<256;n++) {
            for(unsigned j=0;j<n%33;j++) {
                rng=rng*1664525u+1013904223u;
                src[rng%M55_POOL_SIZE]^=(uint8_t)(1u+(rng>>24));
            }
            plan=m55_fine_plan(dst,src,true,mode);
            assert(plan.budget>=M55_POOL_SIZE-M55_FINE);
            assert(m55_fine_apply(dst,src,plan)<=M55_POOL_SIZE);
            assert(!memcmp(src,dst,sizeof src));
        }
        memset(src,99,sizeof src);
        assert(m55_fine_apply(dst,src,m55_fine_plan(dst,src,true,mode))==M55_POOL_SIZE);
        assert(!memcmp(src,dst,sizeof src));
    }
    M55Adaptive pol={0};
    for(unsigned n=0;n<3*M55_ADAPT_ROUND;n++){
        unsigned m=m55_adapt_choose(&pol,true);
        assert(m==n%3);
        m55_adapt_observe(&pol,m,m==1?5000:10000);
    }
    assert(m55_adapt_choose(&pol,false)==1);
    for(unsigned n=0;n<3*M55_ADAPT_ROUND;n++){
        unsigned m=m55_adapt_choose(&pol,true);
        m55_adapt_observe(&pol,m,m==2?9800:10000);
    }
    assert(m55_adapt_choose(&pol,false)==1);
    M55PoolSlot slots[M55_POOL_SLOTS]={0};
    unsigned cursor=0;
    assert(m55_pool_pick(slots,7,0,1)>=0);
    assert(m55_pool_spill(slots,&cursor,7,0,1)>=0);
    assert(!m55_pool_matches(slots[0],0));
    assert(!m55_pool_writable(1,1,1));
    assert(m55_pool_high_yield(256));
    M55PoolPolicy policy={0};
    assert(m55_pool_admit(&policy));
    assert(!m55_pool_observe(&policy,true));
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"adaptive.c"
    exe=Path(td)/"adaptive"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p=root/"runtime/nvn/vulkan/device.c"
s=p.read_text()
replace(old,new)
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v9.1"','versionName = "0.6.4-beta-m55-v9.2"')
replace("versionCode = 96","versionCode = 97")
p.write_text(s)
print("PASS: Horizon adaptive modes, exact equality, timing hysteresis and retirement")
