#!/usr/bin/env python3
"""V11.4: exact contiguous tail fast path, preserve adaptive fallback."""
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
        raise RuntimeError("Unexpected V11.4 anchor (%d matches): %s"%(s.count(old),old))
    s=s.replace(old,new,1)
def extend_mode(text):
    text,n=re.subn(r'(!?)strcmp\((diag|h_diag),(\s*)"23"\)',lambda m:
        '('+m.group(0)+(' || !' if m[1] else ' && ')+'strcmp('+m[2]+','+m[3]+'"24"))',text)
    if not n: raise RuntimeError("V11.4 missing mode 23 checks")
    return text
# Only general policies inherit 24. Full copy and success-credit admission
# are explicitly restricted to their original experimental modes.
s=extend_mode(s)
replace('m55_full_copy=diag && (!strcmp(diag,"22") || (!strcmp(diag,"23") || !strcmp(diag,"24"))) && vk_driver_is_turnip();',
        'm55_full_copy=diag && (!strcmp(diag,"22") || !strcmp(diag,"23")) && vk_driver_is_turnip();')
replace('m55_success_cooldown=m55_full_copy && diag && (!strcmp(diag,"23") || !strcmp(diag,"24"));',
        'm55_success_cooldown=m55_full_copy && diag && !strcmp(diag,"23");')
helper=r"""
// Only an exact equality check of every skipped byte authorizes this plan.
// A newly seeded slot, or a differing tail, uses the original planner.
static M55FinePlan m55_fusion_plan(const uint8_t *dst,const uint8_t *src,
        bool initialized,unsigned mode,bool attempt,bool *hit) {
    *hit=false;
    if(!attempt || !initialized) return m55_fine_plan(dst,src,initialized,mode);
    const unsigned tail=M55_POOL_SIZE-M55_FINE;
    if(!memcmp(dst+M55_FINE,src+M55_FINE,tail)) {
        M55FinePlan plan={0};
        plan.mask[0]=1;
        plan.budget=tail;
        *hit=true;
        return plan;
    }
    M55FinePlan plan=m55_fine_plan(dst,src,initialized,mode);
    plan.budget+=tail;
    return plan;
}
"""
replace("static bool m55_full_copy,m55_memory_compare,m55_success_cooldown;",
        helper+r"""static bool m55_full_copy,m55_memory_compare,m55_success_cooldown,m55_fusion;
static _Atomic uint64_t m55_fusion_attempts,m55_fusion_hits,m55_fusion_misses;
static _Atomic uint64_t m55_fusion_hit_samples,m55_fusion_hit_ns,m55_fusion_miss_samples,m55_fusion_miss_ns;""")
replace('        LOG("[M55 V11.3 MEMORY] full_copy %d matched_timing %d success_cooldown %d\\n",',
r"""        m55_fusion=diag && !strcmp(diag,"24") && vk_driver_is_turnip();
        LOG("[M55 V11.4 FUSION] enabled %d\n",(int)m55_fusion);
        LOG("[M55 V11.3 MEMORY] full_copy %d matched_timing %d success_cooldown %d\n",""")
# Do not disturb the existing adaptive probe windows, which must still
# measure the original three block modes. Matched sampling remains active.
replace("    M55FinePlan plan = m55_full_copy ? (M55FinePlan){0} : m55_fine_plan(dst, src, initialized, mode);",
        """    bool fusion_attempt=m55_fusion && initialized && !sample;
    bool fusion_hit=false;
    M55FinePlan plan = m55_full_copy ? (M55FinePlan){0} :
        fusion_attempt ? m55_fusion_plan(dst,src,initialized,mode,true,&fusion_hit) :
        m55_fine_plan(dst, src, initialized, mode);""")
# Same matched timing ends before accounting. Distinguish fast hit/miss
# times using the existing matched timer; no additional timer calls.
replace("    if(m55_memory_compare) {\n        atomic_fetch_add_explicit(&m55_mi_calls,1,memory_order_relaxed);",
        """    if(fusion_attempt) {
        atomic_fetch_add_explicit(&m55_fusion_attempts,1,memory_order_relaxed);
        atomic_fetch_add_explicit(fusion_hit ? &m55_fusion_hits : &m55_fusion_misses,1,memory_order_relaxed);
        if(m55_mi_sample && m55_mi_end>=m55_mi_start) {
            atomic_fetch_add_explicit(fusion_hit ? &m55_fusion_hit_samples : &m55_fusion_miss_samples,1,memory_order_relaxed);
            atomic_fetch_add_explicit(fusion_hit ? &m55_fusion_hit_ns : &m55_fusion_miss_ns,m55_mi_end-m55_mi_start,memory_order_relaxed);
        }
    }
    if(m55_memory_compare) {
        atomic_fetch_add_explicit(&m55_mi_calls,1,memory_order_relaxed);""")
replace('        LOG("[M55 HORIZON MEMORY POLICY] success_cooldown',
r"""        if(m55_fusion) {
            uint64_t attempts=atomic_exchange_explicit(&m55_fusion_attempts,0,memory_order_relaxed);
            uint64_t hits=atomic_exchange_explicit(&m55_fusion_hits,0,memory_order_relaxed);
            uint64_t misses=atomic_exchange_explicit(&m55_fusion_misses,0,memory_order_relaxed);
            uint64_t hs=atomic_exchange_explicit(&m55_fusion_hit_samples,0,memory_order_relaxed);
            uint64_t hn=atomic_exchange_explicit(&m55_fusion_hit_ns,0,memory_order_relaxed);
            uint64_t ms=atomic_exchange_explicit(&m55_fusion_miss_samples,0,memory_order_relaxed);
            uint64_t mn=atomic_exchange_explicit(&m55_fusion_miss_ns,0,memory_order_relaxed);
            LOG("[M55 HORIZON FUSION] attempts %llu hits %llu misses %llu hit_samples %llu hit_ns %llu miss_samples %llu miss_ns %llu\n",
                (unsigned long long)attempts,(unsigned long long)hits,(unsigned long long)misses,
                (unsigned long long)hs,(unsigned long long)hn,(unsigned long long)ms,(unsigned long long)mn);
        }
        LOG("[M55 HORIZON MEMORY POLICY] success_cooldown""")
replace("[M55 V11.3] session diag","[M55 V11.4] session diag")
for x in ("if (!m55_pool_admit(&m55_pool_policy)) {",
          "m55_pool_writable(slots[k].seq, done, pending)",
          "return pending && (!last || (last < pending && last <= done));",
          "m55_pool_slots[k] = (M55PoolSlot){pending, addr};",
          "*out = (VkSpan){m55_pool_buf, off, dst};",
          "stat_upload_bytes += n;",
          "m55_pool_result(m55_pool_strategy_credit(m55_success_cooldown,n));",
          "unsigned n = m55_full_copy ? m55_full_update(dst,src) : m55_fine_apply(dst, src, plan);",
          "bool probe = !m55_full_copy && sample && initialized && m55_adaptive_fixed < 0;",
          'm55_full_copy=diag && (!strcmp(diag,"22") || !strcmp(diag,"23")) && vk_driver_is_turnip();',
          'm55_success_cooldown=m55_full_copy && diag && !strcmp(diag,"23");',
          'offset_mode=mode && vk_driver_is_turnip() ? (!strcmp(mode,"19") ? 2 : !strcmp(mode,"18") ? 1 : 0) : 0;',
          "VK_MEMORY_PROPERTY_HOST_COHERENT_BIT",
          "if (in_pass && !st.rt_dirty) return;",
          'if (!no_barrier && AB("nobarrier") != 1) vk_full_barrier(cb);',
          "if (keys[i].seq == seq && keys[i].h1 == h1 && keys[i].h2 == h2)",
          "gpu_busy_total += ns;","q->out[k][1] = delivered;"):
    if x not in s: raise RuntimeError("V11.4 invariant missing: "+x)
# Compile actual original planner/apply and new helper, without policy
# code that is not used by the differential tests.
a=s.index("enum { M55_FINE=256")
b=s.index("// Only sampled, already initialized snapshots",a)
planner=s[a:b]
a=s.index("static unsigned m55_fine_apply(")
b=s.index("\n}\n",a)+3
apply=s[a:b]
constants=[]
for name in ("M55_POOL_SIZE","M55_POOL_BLOCK"):
    m=re.search(r'\b'+name+r'\s*=\s*(\d+)\b',s)
    if not m: raise RuntimeError("V11.4 missing constant "+name)
    constants.append(name+"="+m.group(1))
test="#include <stdint.h>\n#include <stdbool.h>\n#include <string.h>\n#include <assert.h>\nenum { "+",".join(constants)+" };\n"+planner+apply+helper+r"""
int main(void) {
    static uint8_t src[M55_POOL_SIZE],base[M55_POOL_SIZE],ref[M55_POOL_SIZE],got[M55_POOL_SIZE+2];
    uint32_t rng=314159;
    bool hit;
    got[0]=0xa5;got[M55_POOL_SIZE+1]=0x5a;
    for(unsigned mode=0;mode<3;mode++) {
        memset(src,7,sizeof src);memset(got+1,0,sizeof src);
        M55FinePlan p=m55_fusion_plan(got+1,src,false,mode,true,&hit);
        assert(!hit && p.budget==0);
        assert(m55_fine_apply(got+1,src,p)==M55_POOL_SIZE);
        assert(!memcmp(got+1,src,sizeof src));
        for(unsigned round=0;round<1024;round++) {
            memcpy(base,src,sizeof src);
            for(unsigned j=0;j<1u+round%32u;j++) {
                rng=rng*1664525u+1013904223u;
                unsigned off=round%4==0 ? rng%M55_FINE : rng%M55_POOL_SIZE;
                src[off]^=(uint8_t)(1u+(rng>>25));
            }
            if(round%16==1) src[M55_FINE]^=1;
            if(round%16==2) src[M55_POOL_SIZE-1]^=1;
            memcpy(ref,base,sizeof base);memcpy(got+1,base,sizeof base);
            M55FinePlan orig=m55_fine_plan(ref,src,true,mode);
            p=m55_fusion_plan(got+1,src,true,mode,true,&hit);
            bool equal=!memcmp(base+M55_FINE,src+M55_FINE,M55_POOL_SIZE-M55_FINE);
            assert(hit==equal);
            unsigned old_n=m55_fine_apply(ref,src,orig);
            unsigned new_n=m55_fine_apply(got+1,src,p);
            assert(new_n==old_n);
            assert(!memcmp(got+1,src,sizeof src)&&!memcmp(ref,src,sizeof src));
            assert(p.budget==(hit ? M55_POOL_SIZE-M55_FINE : orig.budget+M55_POOL_SIZE-M55_FINE));
            assert(got[0]==0xa5&&got[M55_POOL_SIZE+1]==0x5a);
            M55FinePlan bypass=m55_fusion_plan(base,src,true,mode,false,&hit);
            assert(!hit && bypass.budget==orig.budget);
            assert(!memcmp(bypass.mask,orig.mask,sizeof orig.mask));
        }
    }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"fusion.c";exe=Path(td)/"fusion"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-O2","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
for file in ("runtime/nvn/vulkan/device.c","runtime/platform/android.c"):
    p=root/file
    p.write_text(extend_mode(p.read_text()))
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('mode.matches("([1-9]|1[0-9]|2[0-3])")','mode.matches("([1-9]|1[0-9]|2[0-4])")')
replace('botwrecomp-V11.3-diag','botwrecomp-V11.4-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v11.3"','versionName = "0.6.4-beta-m55-v11.4"')
replace("versionCode = 118","versionCode = 119")
p.write_text(s)
print("PASS: V11.4 3072 exact differential fusion cases, original write volume, adaptive probe isolation and mode separation")
