#!/usr/bin/env python3
"""V10.9: consolidate dynamic offset validation and isolate sparse audit."""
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
        raise RuntimeError("Unexpected V10.9 anchor (%d matches): %s"%(s.count(old),old))
    s=s.replace(old,new,1)
def extend_mode(text):
    text,n=re.subn(r'(!?)strcmp\((diag|h_diag),(\s*)"18"\)',lambda m:
        '('+m.group(0)+(' || !' if m[1] else ' && ')+'strcmp('+m[2]+','+m[3]+'"19"))',text)
    if not n: raise RuntimeError("V10.9 missing mode 18 checks")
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
replace("    uint64_t offset_fast,offset_fallback,offset_saved,offset_checked,offset_bad,offset_ns;",
        "    uint64_t offset_fast,offset_fallback,offset_saved,offset_checked,offset_bad,offset_ns;\n    uint64_t offset_attempt,offset_single,offset_audits,offset_audit_bad,offset_audit_ns;")
replace("       H_DO_FAST,H_DO_FALLBACK,H_DO_SAVED,H_DO_CHECKED,H_DO_BAD,H_DO_NS,H_DO_PLAN_OK,H_DO_PLAN_BAD,H_COUNT };",
        """       H_DO_FAST,H_DO_FALLBACK,H_DO_SAVED,H_DO_CHECKED,H_DO_BAD,H_DO_NS,H_DO_PLAN_OK,H_DO_PLAN_BAD,
       H_OI_ATTEMPT,H_OI_SINGLE,H_OI_AUDITS,H_OI_AUDIT_BAD,H_OI_AUDIT_NS,H_COUNT };""")
replace("#undef H\n}",
r"""    if(m55_gpu_on())
        LOG("[M55 HORIZON OFFSET INTELLIGENCE] attempts %llu single %llu audits %llu audit_mismatch %llu audit_ns %llu\n",
            H(H_OI_ATTEMPT),H(H_OI_SINGLE),H(H_OI_AUDITS),H(H_OI_AUDIT_BAD),H(H_OI_AUDIT_NS));
#undef H
}""")
replace("    uint8_t index[MAX_BIND];\n    uint32_t binding[MAX_BIND];",
        "    uint8_t index[MAX_BIND],rank[MAX_BIND];\n    uint32_t binding[MAX_BIND];")
replace("    o->valid=nd==o->nd;",
        """    o->valid=nd==o->nd;
    memset(o->rank,255,sizeof o->rank);
    if(o->valid) for(unsigned k=0;k<o->nd;k++) o->rank[o->index[k]]=(uint8_t)k;""")
helper=r"""
// One validation traversal of emitted writes. Non-dynamic positions must
// have sentinel rank. Dynamic positions must match the immutable inverse
// permutation and live pointer. No writes until the entire check succeeds.
static bool m55_offset_single_valid(const M55OffsetPlan *o,int n,
                                   const VkWriteDescriptorSet *w,const VkDescriptorBufferInfo *bi) {
    if(!o->valid || n<0 || n>MAX_BIND || (unsigned)n!=o->total || o->nd>o->total) return false;
    unsigned seen=0;
    for(unsigned i=0;i<(unsigned)n;i++) {
        unsigned rank=o->rank[i];
        bool dynamic=w[i].descriptorType==VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC;
        if(rank==255) { if(dynamic) return false; continue; }
        if(!dynamic || rank>=o->nd || o->index[rank]!=i ||
           w[i].dstBinding!=o->binding[rank] || w[i].pBufferInfo!=&bi[i]) return false;
        ++seen;
    }
    return seen==o->nd;
}
// Independent stable insertion-sort audit of the actual emitted writes.
// No resource access beyond the already-resolved descriptor metadata.
static bool m55_offset_single_audit(const M55OffsetPlan *o,int n,const VkWriteDescriptorSet *w) {
    unsigned order[MAX_BIND],nd=0;
    for(int i=0;i<n;i++) {
        if(w[i].descriptorType!=VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC) continue;
        unsigned k=nd++;
        while(k && w[order[k-1]].dstBinding>w[i].dstBinding) { order[k]=order[k-1];--k; }
        order[k]=(unsigned)i;
    }
    if(nd!=o->nd) return false;
    for(unsigned k=0;k<nd;k++) if(order[k]!=o->index[k]) return false;
    return true;
}
static void m55_offset_single_commit(const M55OffsetPlan *o,VkDescriptorBufferInfo *bi,
                                     uint32_t *dyn,uint32_t *ndyn) {
    for(unsigned k=0;k<o->nd;k++) {
        unsigned i=o->index[k];
        if(dyn) dyn[k]=(uint32_t)bi[i].offset;
        bi[i].offset=0;
    }
    if(ndyn) *ndyn=o->nd;
}
"""
replace("static void descriptor_plan(const VkBindingInfo *binds, int count, uint32_t set, DescriptorPlan *plan) {",
        helper+"static void descriptor_plan(const VkBindingInfo *binds, int count, uint32_t set, DescriptorPlan *plan) {")
replace('        offset_mode=mode && !strcmp(mode,"18") && vk_driver_is_turnip();',
        '        offset_mode=mode && vk_driver_is_turnip() ? (!strcmp(mode,"19") ? 2 : !strcmp(mode,"18") ? 1 : 0) : 0;')
replace('[M55 V10.8 OFFSET] requested','[M55 V10.9 OFFSET] requested')
replace("    uint64_t m55_offset_t=m55_hot_begin();",
        "    uint64_t m55_offset_t=m55_hot_begin(),m55_offset_audit_ns=0;")
replace("""        // Validate sampled calls against the legacy ordering before writes.
        direct=m55_offset_apply(&plan->offsets,n,w,bi,dyn,ndyn,m55_hot_active);
        if(m55_hot_active) {
            if(direct) {
                ++m55_hot.offset_fast;
                ++m55_hot.offset_checked;""",
        """        bool audited=false;
        if(offset_mode==2) {
            direct=m55_offset_single_valid(&plan->offsets,n,w,bi);
            // One per 64 attempted calls in each already-sampled list.
            // Count attempts regardless of validation outcome.
            if(m55_hot_active) {
                uint64_t attempt=m55_hot.offset_attempt++;
                if(direct && !(attempt&63u)) {
                    uint64_t t=SDL_GetTicksNS();
                    direct=m55_offset_single_audit(&plan->offsets,n,w);
                    m55_offset_audit_ns=SDL_GetTicksNS()-t;
                    m55_hot.offset_audit_ns+=m55_offset_audit_ns;
                    ++m55_hot.offset_audits;
                    if(!direct) ++m55_hot.offset_audit_bad;
                    audited=true;
                }
            }
            if(direct) {
                m55_offset_single_commit(&plan->offsets,bi,dyn,ndyn);
                if(m55_hot_active) ++m55_hot.offset_single;
            }
        } else {
            // DIAG18 retains full sampled legacy audit.
            direct=m55_offset_apply(&plan->offsets,n,w,bi,dyn,ndyn,m55_hot_active);
            audited=m55_hot_active;
        }
        if(m55_hot_active) {
            if(direct) {
                ++m55_hot.offset_fast;
                if(audited) ++m55_hot.offset_checked;""")
replace("    if(m55_hot_active) m55_hot.offset_ns+=SDL_GetTicksNS()-m55_offset_t;",
        """    if(m55_hot_active) {
        uint64_t elapsed=SDL_GetTicksNS()-m55_offset_t;
        m55_hot.offset_ns+=elapsed>=m55_offset_audit_ns ? elapsed-m55_offset_audit_ns : 0;
    }""")
replace("        m55_render_add(H_DO_NS,m55_hot.offset_ns);",
        """        m55_render_add(H_DO_NS,m55_hot.offset_ns);
        m55_render_add(H_OI_ATTEMPT,m55_hot.offset_attempt);
        m55_render_add(H_OI_SINGLE,m55_hot.offset_single);
        m55_render_add(H_OI_AUDITS,m55_hot.offset_audits);
        m55_render_add(H_OI_AUDIT_BAD,m55_hot.offset_audit_bad);
        m55_render_add(H_OI_AUDIT_NS,m55_hot.offset_audit_ns);""")
replace("[M55 V10.8] session diag","[M55 V10.9] session diag")
for a in ("gpu_busy_total += ns;","q->out[k][1] = delivered;",
          "if (n) vkUpdateDescriptorSets(g_vk.dev, (uint32_t)n, w, 0, NULL);",
          "if (keys[i].seq == seq && keys[i].h1 == h1 && keys[i].h2 == h2)",
          "if (ndyn) *ndyn = nd;","bi[i].offset = 0;",
          "vkCmdDrawIndexed(cb, icount, inst, 0, base_vertex, base_inst);",
          "plat_frame_work_gpu((uint64_t)(hint_busy * 1e6), no_gpu ? 0 : gpu, budget, (uint64_t)(game_busy * 1e6));"):
    if a not in s: raise RuntimeError("V10.9 invariant missing: "+a)
if cache_block(s)!=original_cache: raise RuntimeError("V10.9 changed descriptor cache")
# Extract the exact runtime structs and helpers, excluding the earlier
# descriptor membership validator, for host differential tests.
a=s.index("typedef struct {\n    uint8_t index[MAX_BIND],rank[MAX_BIND];")
b=s.index("} DescriptorPlan;",a)+len("} DescriptorPlan;")
c=s.index("static void m55_offset_plan(",b)
d=s.index("static void descriptor_plan(",c)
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
"""+s[a:b]+"\n"+s[c:d]+r"""
static uint32_t rng=123456789;
static uint32_t rnd(void) { rng=rng*1664525u+1013904223u; return rng>>8; }
int main(void) {
    for(unsigned round=0;round<2000;round++) {
        unsigned n=round%97;
        VkBindingInfo b[MAX_BIND]={0};
        DescriptorPlan p={.valid=true};
        VkDescriptorBufferInfo old[MAX_BIND]={0},now[MAX_BIND]={0};
        VkWriteDescriptorSet wo[MAX_BIND]={0},wn[MAX_BIND]={0};
        uint32_t dyn0[MAX_BIND]={0},dyn1[MAX_BIND]={0},nd0=99,nd1=99;
        for(unsigned i=0;i<n;i++) {
            b[i]=(VkBindingInfo){0,rnd()%24,1+rnd()%2};
            if(i<n/2) p.regular[p.nregular++]=(uint8_t)i;
            else p.deferred[p.ndeferred++]=(uint8_t)i;
            old[i].offset=now[i].offset=((uint64_t)rnd()<<24)|rnd();
            wo[i]=(VkWriteDescriptorSet){b[i].type,b[i].binding,&old[i]};
            wn[i]=(VkWriteDescriptorSet){b[i].type,b[i].binding,&now[i]};
        }
        m55_offset_plan(b,(int)n,&p);
        assert(p.offsets.valid);
        assert(m55_offset_single_valid(&p.offsets,(int)n,wn,now));
        assert(m55_offset_single_audit(&p.offsets,(int)n,wn));
        assert(m55_offset_apply(&p.offsets,(int)n,wo,old,dyn0,&nd0,true));
        m55_offset_single_commit(&p.offsets,now,dyn1,&nd1);
        assert(nd0==nd1 && !memcmp(dyn0,dyn1,sizeof dyn0));
        assert(!memcmp(old,now,sizeof old));
        if(n) {
            wn[0].descriptorType=3-wn[0].descriptorType;
            assert(!m55_offset_single_valid(&p.offsets,(int)n,wn,now));
            wn[0].descriptorType=b[0].type;
            if(b[0].type==2) {
                wn[0].pBufferInfo=&old[0];
                assert(!m55_offset_single_valid(&p.offsets,(int)n,wn,now));
                wn[0].pBufferInfo=&now[0];
                ++wn[0].dstBinding;
                assert(!m55_offset_single_valid(&p.offsets,(int)n,wn,now));
                wn[0].dstBinding=b[0].binding;
            }
            assert(m55_offset_single_valid(&p.offsets,(int)n,wn,now));
            m55_offset_single_commit(&p.offsets,now,0,0);
        }
    }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"offset.c";exe=Path(td)/"offset"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
for file in ("runtime/nvn/vulkan/device.c","runtime/platform/android.c"):
    p=root/file
    p.write_text(extend_mode(p.read_text()))
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('mode.matches("([1-9]|1[0-8])")','mode.matches("([1-9]|1[0-9])")')
replace('botwrecomp-V10.8-diag','botwrecomp-V10.9-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v10.8"','versionName = "0.6.4-beta-m55-v10.9"')
replace("versionCode = 113","versionCode = 114")
p.write_text(s)
print("PASS: V10.9 2000 differential offset tests, single validation pass, sparse audit, cache and mode19 integration")
