#!/usr/bin/env python3
"""V10.8: precomputed dynamic offset order, matched DIAG17/18."""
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
        raise RuntimeError("Unexpected V10.8 anchor (%d matches): %s"%(s.count(old),old))
    s=s.replace(old,new,1)
def extend_mode(text):
    text,n=re.subn(r'(!?)strcmp\((diag|h_diag),(\s*)"17"\)',lambda m:
        '('+m.group(0)+(' || !' if m[1] else ' && ')+'strcmp('+m[2]+','+m[3]+'"18"))',text)
    if not n: raise RuntimeError("V10.8 missing mode 17 checks")
    return text
s=extend_mode(s)
cache_start='        static struct { M55SetKey keys[2]; VkDescriptorSet ds[2]; } cache[4096];'
cache_end='        cache[slot].ds[0] = ds;'
def cache_block(text):
    if text.count(cache_start)!=1 or text.count(cache_end)!=1:
        raise RuntimeError("Unexpected descriptor cache")
    a=text.index(cache_start); b=text.index(cache_end,a)+len(cache_end)
    return text[a:b]
original_cache=cache_block(s)
replace("    uint64_t plan_calls,legacy_calls,visits,baseline_visits,dyn_offsets,dyn_shifts;",
        "    uint64_t plan_calls,legacy_calls,visits,baseline_visits,dyn_offsets,dyn_shifts;\n    uint64_t offset_fast,offset_fallback,offset_saved,offset_checked,offset_bad,offset_ns;")
replace("       H_DP_PLAN,H_DP_LEGACY,H_DP_VISITS,H_DP_BASELINE,H_DP_DYN,H_DP_SHIFT,H_DP_VALID,H_DP_INVALID,H_COUNT };",
        """       H_DP_PLAN,H_DP_LEGACY,H_DP_VISITS,H_DP_BASELINE,H_DP_DYN,H_DP_SHIFT,H_DP_VALID,H_DP_INVALID,
       H_DO_FAST,H_DO_FALLBACK,H_DO_SAVED,H_DO_CHECKED,H_DO_BAD,H_DO_NS,H_DO_PLAN_OK,H_DO_PLAN_BAD,H_COUNT };""")
replace("#undef H\n}",
r"""    if(m55_gpu_on())
        LOG("[M55 HORIZON DYNAMIC OFFSET] fast %llu fallback %llu saved_shifts %llu checked %llu mismatch %llu ns %llu plan_valid %llu plan_invalid %llu\n",
            H(H_DO_FAST),H(H_DO_FALLBACK),H(H_DO_SAVED),H(H_DO_CHECKED),H(H_DO_BAD),
            H(H_DO_NS),H(H_DO_PLAN_OK),H(H_DO_PLAN_BAD));
#undef H
}""")
types=r"""
typedef struct {
    uint8_t index[MAX_BIND];
    uint32_t binding[MAX_BIND];
    unsigned total,nd,shifts;
    bool valid;
} M55OffsetPlan;
typedef struct { uint8_t regular[MAX_BIND], deferred[MAX_BIND]; int nregular, ndeferred; bool valid; M55OffsetPlan offsets; } DescriptorPlan;
"""
replace("typedef struct { uint8_t regular[MAX_BIND], deferred[MAX_BIND]; int nregular, ndeferred; bool valid; } DescriptorPlan;",types)
helper=r"""
// The emitted writes follow regular then deferred order. Stable sort once
// by binding, retaining write indices, not buffer contents or handles.
static void m55_offset_plan(const VkBindingInfo *binds,int count,DescriptorPlan *p) {
    M55OffsetPlan *o=&p->offsets;
    memset(o,0,sizeof *o);
    if(!p->valid || count<0 || count>MAX_BIND || p->nregular<0 || p->ndeferred<0 ||
       p->nregular>count || p->ndeferred>count || p->nregular+p->ndeferred>count) return;
    o->total=(unsigned)(p->nregular+p->ndeferred);
    for(unsigned i=0;i<o->total;i++) {
        unsigned idx=i<(unsigned)p->nregular ? p->regular[i] : p->deferred[i-p->nregular];
        if(idx>=(unsigned)count) return;
        if(binds[idx].type!=VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC) continue;
        uint32_t binding=binds[idx].binding;
        unsigned k=o->nd++;
        while(k && o->binding[k-1]>binding) {
            o->binding[k]=o->binding[k-1];
            o->index[k]=o->index[k-1];
            --k;++o->shifts;
        }
        o->binding[k]=binding;
        o->index[k]=(uint8_t)i;
    }
    // Independent exact rank check: equal binding numbers preserve
    // original encounter order, matching the legacy stable insertion sort.
    unsigned nd=0;
    for(unsigned i=0;i<o->total;i++) {
        unsigned idx=i<(unsigned)p->nregular ? p->regular[i] : p->deferred[i-p->nregular];
        if(binds[idx].type!=VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC) continue;
        unsigned rank=0;
        for(unsigned j=0;j<o->total;j++) {
            unsigned jdx=j<(unsigned)p->nregular ? p->regular[j] : p->deferred[j-p->nregular];
            if(binds[jdx].type==VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC &&
               (binds[jdx].binding<binds[idx].binding ||
                (binds[jdx].binding==binds[idx].binding && j<i))) ++rank;
        }
        if(rank>=o->nd || o->index[rank]!=i || o->binding[rank]!=binds[idx].binding) return;
        ++nd;
    }
    o->valid=nd==o->nd;
}
// Check the actual emitted writes before modifying any offset. The total
// and all emitted dynamic positions are checked on every call. Sampled
// calls independently reconstruct the legacy order as well.
static bool m55_offset_apply(const M55OffsetPlan *o,int n,
                            const VkWriteDescriptorSet *w,VkDescriptorBufferInfo *bi,
                            uint32_t *dyn,uint32_t *ndyn,bool audit) {
    if(!o->valid || n<0 || n>MAX_BIND || (unsigned)n!=o->total || o->nd>o->total) return false;
    for(unsigned k=0;k<o->nd;k++) {
        unsigned i=o->index[k];
        if(i>=(unsigned)n || w[i].descriptorType!=VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC ||
           w[i].dstBinding!=o->binding[k] || w[i].pBufferInfo!=&bi[i]) return false;
    }
    unsigned actual=0;
    for(int i=0;i<n;i++) actual+=w[i].descriptorType==VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC;
    if(actual!=o->nd) return false;
    if(audit) {
        unsigned order[MAX_BIND],nd=0;
        for(int i=0;i<n;i++) {
            if(w[i].descriptorType!=VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC) continue;
            unsigned k=nd++;
            while(k && w[order[k-1]].dstBinding>w[i].dstBinding) { order[k]=order[k-1];--k; }
            order[k]=(unsigned)i;
        }
        if(nd!=o->nd) return false;
        for(unsigned k=0;k<nd;k++) if(order[k]!=o->index[k]) return false;
    }
    for(unsigned k=0;k<o->nd;k++) {
        unsigned i=o->index[k];
        if(dyn) dyn[k]=(uint32_t)bi[i].offset;
        bi[i].offset=0;
    }
    if(ndyn) *ndyn=o->nd;
    return true;
}
"""
replace("static void descriptor_plan(const VkBindingInfo *binds, int count, uint32_t set, DescriptorPlan *plan) {",
        helper+"static void descriptor_plan(const VkBindingInfo *binds, int count, uint32_t set, DescriptorPlan *plan) {")
replace("    plan->valid=false;\n    if(count<0 || count>MAX_BIND) return;",
        "    plan->valid=false;\n    memset(&plan->offsets,0,sizeof plan->offsets);\n    if(count<0 || count>MAX_BIND) return;")
replace("    if(m55_gpu_on()) m55_render_add(plan->valid ? H_DP_VALID : H_DP_INVALID,1);",
        """    if(m55_gpu_on()) m55_render_add(plan->valid ? H_DP_VALID : H_DP_INVALID,1);
    m55_offset_plan(binds,count,plan);
    if(m55_gpu_on()) m55_render_add(plan->offsets.valid ? H_DO_PLAN_OK : H_DO_PLAN_BAD,1);""")
# Preserve the exact legacy sorter as fallback and control.
replace("    bool planned=plan_mode && plan->valid;",
r"""    bool planned=plan_mode && plan->valid;
    static int offset_mode=-1;
    if(offset_mode<0) {
        const char *mode=getenv("LARECOMP_M55_DIAG");
        offset_mode=mode && !strcmp(mode,"18") && vk_driver_is_turnip();
        LOG("[M55 V10.8 OFFSET] requested %d\n",offset_mode);
    }""")
replace("    {   // dynamic uniform buffers: their offsets out of the set (in binding order), the descriptors at offset 0",
r"""    uint64_t m55_offset_t=m55_hot_begin();
#ifdef __ANDROID__
    bool direct=false;
    if(offset_mode && planned) {
        // Validate sampled calls against the legacy ordering before writes.
        direct=m55_offset_apply(&plan->offsets,n,w,bi,dyn,ndyn,m55_hot_active);
        if(m55_hot_active) {
            if(direct) {
                ++m55_hot.offset_fast;
                ++m55_hot.offset_checked;
                m55_hot.dyn_offsets+=plan->offsets.nd;
                m55_hot.offset_saved+=plan->offsets.shifts;
            } else {
                ++m55_hot.offset_bad;
                ++m55_hot.offset_fallback;
            }
        }
    } else if(offset_mode && m55_hot_active) ++m55_hot.offset_fallback;
    if(!direct)
#endif
    {   // dynamic uniform buffers: their offsets out of the set (in binding order), the descriptors at offset 0""")
replace("        if (ndyn) *ndyn = nd;\n    }\n#ifdef __ANDROID__",
        """        if (ndyn) *ndyn = nd;
    }
    if(m55_hot_active) m55_hot.offset_ns+=SDL_GetTicksNS()-m55_offset_t;
#ifdef __ANDROID__""")
replace("        m55_render_add(H_DP_SHIFT,m55_hot.dyn_shifts);",
        """        m55_render_add(H_DP_SHIFT,m55_hot.dyn_shifts);
        m55_render_add(H_DO_FAST,m55_hot.offset_fast);
        m55_render_add(H_DO_FALLBACK,m55_hot.offset_fallback);
        m55_render_add(H_DO_SAVED,m55_hot.offset_saved);
        m55_render_add(H_DO_CHECKED,m55_hot.offset_checked);
        m55_render_add(H_DO_BAD,m55_hot.offset_bad);
        m55_render_add(H_DO_NS,m55_hot.offset_ns);""")
replace("[M55 V10.7] session diag","[M55 V10.8] session diag")
for a in ("gpu_busy_total += ns;","q->out[k][1] = delivered;",
          "if (n) vkUpdateDescriptorSets(g_vk.dev, (uint32_t)n, w, 0, NULL);",
          "if (keys[i].seq == seq && keys[i].h1 == h1 && keys[i].h2 == h2)",
          "if (ndyn) *ndyn = nd;","bi[i].offset = 0;",
          "vkCmdDrawIndexed(cb, icount, inst, 0, base_vertex, base_inst);",
          "plat_frame_work_gpu((uint64_t)(hint_busy * 1e6), no_gpu ? 0 : gpu, budget, (uint64_t)(game_busy * 1e6));"):
    if a not in s: raise RuntimeError("V10.8 invariant missing: "+a)
if cache_block(s)!=original_cache: raise RuntimeError("V10.8 changed descriptor cache")
p.write_text(s)
test=r"""
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
#define MAX_BIND 96
enum { VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER=1,VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC };
typedef struct { uint32_t set,binding,type; } VkBindingInfo;
typedef struct { uint64_t offset; } VkDescriptorBufferInfo;
typedef struct { uint32_t descriptorType,dstBinding; const VkDescriptorBufferInfo *pBufferInfo; } VkWriteDescriptorSet;
"""+types+helper+r"""
int main(void) {
    VkBindingInfo b[]={{0,9,2},{0,2,2},{0,5,1},{0,18,2},{0,2,2}};
    DescriptorPlan p={.regular={0,1,2,4},.deferred={3},.nregular=4,.ndeferred=1,.valid=true};
    m55_offset_plan(b,5,&p);
    assert(p.offsets.valid && p.offsets.nd==4 && p.offsets.shifts==2);
    assert(p.offsets.index[0]==1 && p.offsets.index[1]==3 && p.offsets.index[2]==0 && p.offsets.index[3]==4);
    VkDescriptorBufferInfo bi[5]={{90},{20},{50},{21},{180}};
    VkWriteDescriptorSet w[5]={{2,9,&bi[0]},{2,2,&bi[1]},{1,5,&bi[2]},{2,2,&bi[3]},{2,18,&bi[4]}};
    uint32_t dyn[5]={0},nd=99;
    assert(m55_offset_apply(&p.offsets,5,w,bi,dyn,&nd,true));
    assert(nd==4 && dyn[0]==20 && dyn[1]==21 && dyn[2]==90 && dyn[3]==180);
    assert(bi[0].offset==0 && bi[1].offset==0 && bi[2].offset==50 && bi[3].offset==0 && bi[4].offset==0);
    bi[0].offset=10;bi[1].offset=11;w[4].dstBinding=19;
    assert(!m55_offset_apply(&p.offsets,5,w,bi,dyn,&nd,false));
    assert(bi[0].offset==10 && bi[1].offset==11);
    w[4].dstBinding=18;w[2].descriptorType=2;
    assert(!m55_offset_apply(&p.offsets,5,w,bi,dyn,&nd,true));
    assert(!m55_offset_apply(&p.offsets,5,w,bi,dyn,&nd,false));
    assert(bi[0].offset==10 && bi[1].offset==11);
    w[2].descriptorType=1;
    assert(m55_offset_apply(&p.offsets,5,w,bi,0,0,false));
    assert(bi[0].offset==0 && bi[1].offset==0 && bi[2].offset==50);
    DescriptorPlan empty={.valid=true};
    m55_offset_plan(b,5,&empty);
    assert(empty.offsets.valid && m55_offset_apply(&empty.offsets,0,w,bi,dyn,&nd,true) && nd==0);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"offset.c";exe=Path(td)/"offset"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
for file in ("runtime/nvn/vulkan/device.c","runtime/platform/android.c"):
    p=root/file
    p.write_text(extend_mode(p.read_text()))
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('mode.matches("([1-9]|1[0-7])")','mode.matches("([1-9]|1[0-8])")')
replace('botwrecomp-V10.7-diag','botwrecomp-V10.8-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v10.7"','versionName = "0.6.4-beta-m55-v10.8"')
replace("versionCode = 112","versionCode = 113")
p.write_text(s)
print("PASS: V10.8 stable offset ordering, transactional fallback, descriptor cache and mode18 integration")
