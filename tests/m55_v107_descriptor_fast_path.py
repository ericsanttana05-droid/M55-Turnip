#!/usr/bin/env python3
"""V10.7: matched DIAG16/17 descriptor plan experiment with validation."""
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
        raise RuntimeError("Unexpected V10.7 anchor (%d matches): %s"%(s.count(old),old))
    s=s.replace(old,new,1)
# Extend the existing mode 16 conditions to 17 without changing their
# meaning for any existing mode. The descriptor experiment alone uses 17.
def extend_mode(text):
    text,n=re.subn(r'(!?)strcmp\((diag|h_diag),(\s*)"16"\)',lambda m:
        '('+m.group(0)+(' || !' if m[1] else ' && ')+'strcmp('+m[2]+','+m[3]+'"17"))',text)
    if not n: raise RuntimeError("V10.7 missing mode 16 checks")
    return text
s=extend_mode(s)
# Preserve the exact V7.3 lookup and cache publication block, including
# the V10.6 sampled hit/miss and driver timing. No cache edits in V10.7.
cache_start = '        static struct { M55SetKey keys[2]; VkDescriptorSet ds[2]; } cache[4096];'
cache_end = '        cache[slot].ds[0] = ds;'
def cache_block(text):
    if text.count(cache_start)!=1 or text.count(cache_end)!=1:
        raise RuntimeError('Unexpected V7.3 descriptor cache structure')
    a=text.index(cache_start); b=text.index(cache_end,a)+len(cache_end)
    return text[a:b]
original_cache=cache_block(s)
replace("    uint64_t ns[CH_COUNT],calls[CH_COUNT],hits,misses;",
        "    uint64_t ns[CH_COUNT],calls[CH_COUNT],hits,misses;\n    uint64_t plan_calls,legacy_calls,visits,baseline_visits,dyn_offsets,dyn_shifts;")
replace("       H_CH_CALL0,H_CH_CALL1,H_CH_CALL2,H_CH_CALL3,H_CH_CALL4,H_CH_CALL5,H_CH_CALL6,H_CH_CALL7,H_CH_CALL8,H_CH_CALL9,H_COUNT };",
        """       H_CH_CALL0,H_CH_CALL1,H_CH_CALL2,H_CH_CALL3,H_CH_CALL4,H_CH_CALL5,H_CH_CALL6,H_CH_CALL7,H_CH_CALL8,H_CH_CALL9,
       H_DP_PLAN,H_DP_LEGACY,H_DP_VISITS,H_DP_BASELINE,H_DP_DYN,H_DP_SHIFT,H_DP_VALID,H_DP_INVALID,H_COUNT };""")
replace("#undef H\n}",
r"""    if(m55_gpu_on())
        LOG("[M55 HORIZON DESCRIPTOR PLAN] planned %llu legacy %llu visits %llu baseline_visits %llu dynamic_offsets %llu dynamic_shifts %llu validated %llu invalid %llu\n",
            H(H_DP_PLAN),H(H_DP_LEGACY),H(H_DP_VISITS),H(H_DP_BASELINE),H(H_DP_DYN),H(H_DP_SHIFT),H(H_DP_VALID),H(H_DP_INVALID));
#undef H
}""")
# Check exact membership and order of the two existing passes once before
# publication. Never cache resource handles or dynamic offsets here.
replace("typedef struct { uint8_t regular[MAX_BIND], deferred[MAX_BIND]; int nregular, ndeferred; } DescriptorPlan;",
        "typedef struct { uint8_t regular[MAX_BIND], deferred[MAX_BIND]; int nregular, ndeferred; bool valid; } DescriptorPlan;")
validator=r"""
static bool m55_descriptor_plan_valid(const VkBindingInfo *binds,int count,uint32_t set,const DescriptorPlan *plan) {
    if(count<0 || count>MAX_BIND || plan->nregular<0 || plan->nregular>count ||
       plan->ndeferred<0 || plan->ndeferred>count) return false;
    int a=0,b=0;
    for(int i=0;i<count;i++) {
        const VkBindingInfo *v=&binds[i];
        if(v->set!=set) continue;
        bool ubo=v->type==VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER || v->type==VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC;
        bool regular=(v->type==VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER && v->binding>=32)
                     || (ubo && v->binding<17) || v->type==VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
        bool deferred=ubo && (v->binding==18 || v->binding==19 ||
                              v->binding==GMAP_BUFFER_INDEX || v->binding==CBPATCH_BUFFER_INDEX);
        if(regular) {
            if(a>=plan->nregular || plan->regular[a++]!=i) return false;
        }
        if(deferred) {
            if(b>=plan->ndeferred || plan->deferred[b++]!=i) return false;
        }
    }
    return a==plan->nregular && b==plan->ndeferred;
}
"""
replace("static void descriptor_plan(const VkBindingInfo *binds, int count, uint32_t set, DescriptorPlan *plan) {",
        validator+"static void descriptor_plan(const VkBindingInfo *binds, int count, uint32_t set, DescriptorPlan *plan) {")
replace("    plan->nregular = plan->ndeferred = 0;",
        "    plan->nregular = plan->ndeferred = 0;\n    plan->valid=false;\n    if(count<0 || count>MAX_BIND) return;")
replace("            plan->deferred[plan->ndeferred++] = (uint8_t)i;\n    }\n}",
        """            plan->deferred[plan->ndeferred++] = (uint8_t)i;
    }
    plan->valid=m55_descriptor_plan_valid(binds,count,set,plan);
    if(m55_gpu_on()) m55_render_add(plan->valid ? H_DP_VALID : H_DP_INVALID,1);
}""")
replace("""    static int planned = -1;
    if (planned < 0) {
        const char *e = getenv("LARECOMP_VK_DESCRIPTOR_PLAN");
        planned = e && atoi(e) != 0;  // experimental: keep the measured stable path as the default
    }
    const DescriptorPlan *plan = &p->descriptor_plans[set];""",
r"""    static int plan_mode = -1;
    if (plan_mode < 0) {
        const char *e = getenv("LARECOMP_VK_DESCRIPTOR_PLAN");
        const char *diag = getenv("LARECOMP_M55_DIAG");
        // Preserve upstream explicit override; otherwise only DIAG17 on Turnip.
        plan_mode = e ? atoi(e)!=0 : (diag && !strcmp(diag,"17") && vk_driver_is_turnip());
        LOG("[M55 V10.7 DESCRIPTOR] requested %d override %d\n",plan_mode,e!=NULL);
    }
    const DescriptorPlan *plan = &p->descriptor_plans[set];
    bool planned=plan_mode && plan->valid;
    if(m55_hot_active) {
        if(planned) ++m55_hot.plan_calls; else ++m55_hot.legacy_calls;
        m55_hot.baseline_visits+=(uint64_t)p->nbinds*2;
        m55_hot.visits+=planned ? (uint64_t)(plan->nregular+plan->ndeferred) : (uint64_t)p->nbinds*2;
    }""")
replace("            uint32_t k = nd++;\n            while (k > 0 && bind[k - 1] > w[i].dstBinding) { bind[k] = bind[k - 1]; if (dyn) dyn[k] = dyn[k - 1]; k--; }",
        """            uint32_t k = nd++;
            if(m55_hot_active) ++m55_hot.dyn_offsets;
            while (k > 0 && bind[k - 1] > w[i].dstBinding) { bind[k] = bind[k - 1]; if (dyn) dyn[k] = dyn[k - 1]; k--; if(m55_hot_active) ++m55_hot.dyn_shifts; }""")
replace("        m55_render_add(H_CH_MISS,m55_hot.misses);",
        """        m55_render_add(H_CH_MISS,m55_hot.misses);
        m55_render_add(H_DP_PLAN,m55_hot.plan_calls);
        m55_render_add(H_DP_LEGACY,m55_hot.legacy_calls);
        m55_render_add(H_DP_VISITS,m55_hot.visits);
        m55_render_add(H_DP_BASELINE,m55_hot.baseline_visits);
        m55_render_add(H_DP_DYN,m55_hot.dyn_offsets);
        m55_render_add(H_DP_SHIFT,m55_hot.dyn_shifts);""")
replace("[M55 V10.6] session diag","[M55 V10.7] session diag")
for a in ("gpu_busy_total += ns;", "q->out[k][1] = delivered;",
          "if (n) vkUpdateDescriptorSets(g_vk.dev, (uint32_t)n, w, 0, NULL);",
          "if (keys[i].seq == seq && keys[i].h1 == h1 && keys[i].h2 == h2)",
          "int way = m55_v73_way(cache[slot].keys, ways, seq, h1, h2, &hit);",
          "if (!off && hit) {",
          "cache[slot].keys[0] = (M55SetKey){seq, h1, h2};",
          "cache[slot].ds[0] = ds;",
          "if (ndyn) *ndyn = nd;",
          "bi[i].offset = 0;",
          "vkCmdDrawIndexed(cb, icount, inst, 0, base_vertex, base_inst);",
          "plat_frame_work_gpu((uint64_t)(hint_busy * 1e6), no_gpu ? 0 : gpu, budget, (uint64_t)(game_busy * 1e6));"):
    if a not in s: raise RuntimeError("V10.7 invariant missing: "+a)
if cache_block(s)!=original_cache:
    raise RuntimeError('V10.7 unexpectedly changed the V7.3 descriptor cache')
p.write_text(s)
# Test exact validator with representative metadata, including malformed plans.
test=r"""
#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
#define MAX_BIND 96
#define GMAP_BUFFER_INDEX 20
#define CBPATCH_BUFFER_INDEX 21
enum { VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER=1,VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC,
       VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER };
typedef struct { uint32_t set,binding,type; } VkBindingInfo;
typedef struct { uint8_t regular[MAX_BIND],deferred[MAX_BIND];int nregular,ndeferred;bool valid; } DescriptorPlan;
"""+validator+r"""
int main(void) {
    VkBindingInfo b[]={{0,2,1},{1,3,1},{0,18,2},{0,32,3},{0,19,1},{0,4,4},{0,17,1}};
    DescriptorPlan p={.regular={0,3,5},.deferred={2,4},.nregular=3,.ndeferred=2};
    assert(m55_descriptor_plan_valid(b,7,0,&p));
    p.regular[1]=1;assert(!m55_descriptor_plan_valid(b,7,0,&p));p.regular[1]=3;
    p.ndeferred=1;assert(!m55_descriptor_plan_valid(b,7,0,&p));p.ndeferred=2;
    p.regular[0]=5;assert(!m55_descriptor_plan_valid(b,7,0,&p));
    assert(!m55_descriptor_plan_valid(b,97,0,&p));
    DescriptorPlan empty={0};
    assert(m55_descriptor_plan_valid(b,7,2,&empty));
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"plan.c";exe=Path(td)/"plan"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
for file in ("runtime/nvn/vulkan/device.c","runtime/platform/android.c"):
    p=root/file
    p.write_text(extend_mode(p.read_text()))
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('mode.matches("([1-9]|1[0-6])")','mode.matches("([1-9]|1[0-7])")')
replace('botwrecomp-V10.6-diag','botwrecomp-V10.7-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v10.6"','versionName = "0.6.4-beta-m55-v10.7"')
replace("versionCode = 111","versionCode = 112")
p.write_text(s)
print("PASS: V10.7 validated descriptor plans and matched mode17 integration")
