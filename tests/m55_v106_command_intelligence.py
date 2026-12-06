#!/usr/bin/env python3
"""V10.6: sampled, nested command hotspot timing, independent of VK_PROF."""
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
        raise RuntimeError("Unexpected V10.6 anchor (%d matches): %s"%(s.count(old),old))
    s=s.replace(old,new,1)
helper=r"""
// One list per block of 32, varying its position to avoid fixed-phase bias.
static bool m55_hot_select(uint64_t ordinal) {
    return (ordinal&31u)==(((ordinal>>5)*13u+7u)&31u);
}
enum { CH_DRAW,CH_DISPATCH,CH_SET,CH_DRIVER_SET,CH_PRE,CH_KEY,CH_DYN,
       CH_TEX,CH_VTX,CH_SUBMIT,CH_COUNT };
typedef struct {
    uint64_t ns[CH_COUNT],calls[CH_COUNT],hits,misses;
} M55HotList;
// Only the thread executing the selected list observes this state.
static _Thread_local bool m55_hot_active;
static _Thread_local M55HotList m55_hot;
static inline uint64_t m55_hot_begin(void) {
    return m55_hot_active ? SDL_GetTicksNS() : 0;
}
static inline void m55_hot_end(unsigned phase,uint64_t begin) {
    if(m55_hot_active) {
        m55_hot.ns[phase]+=SDL_GetTicksNS()-begin;
        ++m55_hot.calls[phase];
    }
}
"""
replace("static uint64_t prof_dsw, prof_cbuf, prof_set_hits, prof_set_miss;",helper+"static uint64_t prof_dsw, prof_cbuf, prof_set_hits, prof_set_miss;")
replace("       H_WB_1,H_WB_2_8,H_WB_9,H_WB_OVER1,H_WB_OVER2_8,H_WB_OVER9,H_COUNT };",
        """       H_WB_1,H_WB_2_8,H_WB_9,H_WB_OVER1,H_WB_OVER2_8,H_WB_OVER9,
       H_CH_TOTAL,H_CH_SAMPLE,H_CH_WALL,H_CH_CPU,H_CH_CPU_VALID,H_CH_HIT,H_CH_MISS,
       H_CH_NS0,H_CH_NS1,H_CH_NS2,H_CH_NS3,H_CH_NS4,H_CH_NS5,H_CH_NS6,H_CH_NS7,H_CH_NS8,H_CH_NS9,
       H_CH_CALL0,H_CH_CALL1,H_CH_CALL2,H_CH_CALL3,H_CH_CALL4,H_CH_CALL5,H_CH_CALL6,H_CH_CALL7,H_CH_CALL8,H_CH_CALL9,H_COUNT };""")
replace("#undef H\n}",
r"""    if(m55_gpu_on()) {
        LOG("[M55 HORIZON COMMAND HOT] lists %llu sampled %llu wall_ns %llu cpu_ns %llu cpu_valid %llu set_hits %llu set_misses %llu\n",
            H(H_CH_TOTAL),H(H_CH_SAMPLE),H(H_CH_WALL),H(H_CH_CPU),H(H_CH_CPU_VALID),H(H_CH_HIT),H(H_CH_MISS));
        LOG("[M55 HORIZON COMMAND NS] draw %llu dispatch %llu set %llu driver_set %llu pre %llu key %llu dyn %llu tex %llu vtx %llu submit %llu\n",
            H(H_CH_NS0),H(H_CH_NS1),H(H_CH_NS2),H(H_CH_NS3),H(H_CH_NS4),H(H_CH_NS5),H(H_CH_NS6),H(H_CH_NS7),H(H_CH_NS8),H(H_CH_NS9));
        LOG("[M55 HORIZON COMMAND CALLS] draw %llu dispatch %llu set %llu driver_set %llu pre %llu key %llu dyn %llu tex %llu vtx %llu submit %llu\n",
            H(H_CH_CALL0),H(H_CH_CALL1),H(H_CH_CALL2),H(H_CH_CALL3),H(H_CH_CALL4),H(H_CH_CALL5),H(H_CH_CALL6),H(H_CH_CALL7),H(H_CH_CALL8),H(H_CH_CALL9));
    }
#undef H
}""")
# Draw wrapper measures attempted draws, including early exits.
replace("    draw_(r, indexed);",
r"""    uint64_t m55_draw_t=m55_hot_begin();
    draw_(r, indexed);
    m55_hot_end(CH_DRAW,m55_draw_t);""")
# Existing draw stage boundaries, but keep all original profiler conditions.
replace("    if (prof) prof_tp_ = SDL_GetTicksNS();",
        "    if (prof || m55_hot_active) prof_tp_ = SDL_GetTicksNS();")
for name in ("prof_tk_","prof_td_","prof_tx_","prof_t2_"):
    replace("uint64_t "+name+" = prof ? SDL_GetTicksNS() : 0;",
            "uint64_t "+name+" = (prof || m55_hot_active) ? SDL_GetTicksNS() : 0;")
for phase,old,start in (
    ("CH_PRE","if (prof) prof_pre += prof_tk_ - prof_tp_;","prof_tp_"),
    ("CH_KEY","if (prof) prof_key += prof_td_ - prof_tk_;","prof_tk_"),
    ("CH_DYN","if (prof) prof_dyn += SDL_GetTicksNS() - prof_td_;","prof_td_"),
    ("CH_TEX","if (prof) prof_tex += SDL_GetTicksNS() - prof_tx_;","prof_tx_"),
    ("CH_VTX","if (prof) prof_vtx += SDL_GetTicksNS() - prof_t2_;","prof_t2_")):
    replace(old,old+"\n    m55_hot_end("+phase+","+start+");")
# Preserve stage_set's complete existing implementation and all return paths.
replace("static VkDescriptorSet stage_set(Prog *p,","static VkDescriptorSet m55_stage_set_impl(Prog *p,")
replace("// ================================================================== compute",
r"""static VkDescriptorSet stage_set(Prog *p, VkDescriptorSetLayout layout, uint32_t set, int stage, ShaderInfo *si, const float *rscale_row0,
                                 const float tint[8], uint32_t gx, uint32_t gy, uint32_t gz, const VkDescriptorImageInfo *pre_ii,
                                 uint32_t *dyn, uint32_t *ndyn) {
    uint64_t t=m55_hot_begin();
    VkDescriptorSet ds=m55_stage_set_impl(p,layout,set,stage,si,rscale_row0,tint,gx,gy,gz,pre_ii,dyn,ndyn);
    m55_hot_end(CH_SET,t);
    return ds;
}

// ================================================================== compute""")
replace("            prof_set_hits++;","            prof_set_hits++;\n            if(m55_hot_active) ++m55_hot.hits;")
replace("        prof_set_miss++;","        prof_set_miss++;\n        if(m55_hot_active) ++m55_hot.misses;")
replace("        ds = vk_alloc_set(layout);","        uint64_t m55_dsw_t=m55_hot_begin();\n        ds = vk_alloc_set(layout);")
replace("        if (prof > 0) prof_dsw += plat_now_ns() - tw_;",
        "        if (prof > 0) prof_dsw += plat_now_ns() - tw_;\n        m55_hot_end(CH_DRIVER_SET,m55_dsw_t);")
replace("        case CMD_DISPATCH: dispatch_compute((uint32_t)r->x[0], (uint32_t)r->x[1], (uint32_t)r->x[2]); break;",
r"""        case CMD_DISPATCH: {
            uint64_t t=m55_hot_begin();
            dispatch_compute((uint32_t)r->x[0], (uint32_t)r->x[1], (uint32_t)r->x[2]);
            m55_hot_end(CH_DISPATCH,t);
            break;
        }""")
# Full submit helper, including CPU-side preparation, cleanup and internal waits.
replace("void vk_submit_extra(VkSemaphore wait, VkSemaphore signal, VkCommandBuffer extra) {\n    (void)extra;",
        "void vk_submit_extra(VkSemaphore wait, VkSemaphore signal, VkCommandBuffer extra) {\n    uint64_t m55_submit_t=m55_hot_begin();\n    (void)extra;")
replace("    if (!s->main_begun && !s->upload_begun && !wait && !signal) return;",
        "    if (!s->main_begun && !s->upload_begun && !wait && !signal) { m55_hot_end(CH_SUBMIT,m55_submit_t); return; }")
replace("    prog_evict();\n}\n\nvoid renderer_submit(void)",
        "    prog_evict();\n    m55_hot_end(CH_SUBMIT,m55_submit_t);\n}\n\nvoid renderer_submit(void)")
replace("    exec_list(handle, 0);",
r"""#ifdef __ANDROID__
    static _Thread_local uint64_t m55_list_ordinal,m55_sample_ordinal;
    bool m55_profile=m55_gpu_on();
    uint64_t m55_wall0=0,m55_cpu0=0;
    bool m55_cpu_ok=false;
    if(m55_profile) {
        m55_render_add(H_CH_TOTAL,1);
        m55_hot_active=m55_hot_select(m55_list_ordinal++);
        if(m55_hot_active) {
            memset(&m55_hot,0,sizeof m55_hot);
            struct timespec ts;
            m55_cpu_ok=clock_gettime(CLOCK_THREAD_CPUTIME_ID,&ts)==0;
            if(m55_cpu_ok) m55_cpu0=(uint64_t)ts.tv_sec*1000000000ull+(uint64_t)ts.tv_nsec;
            m55_wall0=SDL_GetTicksNS();
        }
    }
#endif
    exec_list(handle, 0);""")
# Keep the sample active through the original end-of-list submit.
replace("    if (sync_submit) renderer_flush();\n    else renderer_submit();",
r"""    if (sync_submit) renderer_flush();
    else renderer_submit();
#ifdef __ANDROID__
    if(m55_hot_active) {
        uint64_t wall=SDL_GetTicksNS()-m55_wall0;
        struct timespec ts;
        bool ok=clock_gettime(CLOCK_THREAD_CPUTIME_ID,&ts)==0 && m55_cpu_ok;
        uint64_t cpu=ok ? (uint64_t)ts.tv_sec*1000000000ull+(uint64_t)ts.tv_nsec : 0;
        ok=ok && cpu>=m55_cpu0;
        cpu=ok ? cpu-m55_cpu0 : 0;
        m55_hot_active=false;
        m55_render_add(H_CH_SAMPLE,1);
        m55_render_add(H_CH_WALL,wall);
        if(ok) { m55_render_add(H_CH_CPU_VALID,1); m55_render_add(H_CH_CPU,cpu); }
        m55_render_add(H_CH_HIT,m55_hot.hits);
        m55_render_add(H_CH_MISS,m55_hot.misses);
        for(unsigned i=0;i<CH_COUNT;i++) {
            m55_render_add(H_CH_NS0+i,m55_hot.ns[i]);
            m55_render_add(H_CH_CALL0+i,m55_hot.calls[i]);
        }
        if(!(++m55_sample_ordinal&15u))
            LOG("[M55 COMMAND SAMPLE] host_ns %llu ordinal %llu wall_ns %llu cpu_ns %llu cpu_valid %u draw_ns %llu dispatch_ns %llu set_ns %llu driver_set_ns %llu tex_ns %llu submit_ns %llu draws %llu dispatches %llu sets %llu\n",
                (unsigned long long)plat_now_ns(),(unsigned long long)m55_list_ordinal,
                (unsigned long long)wall,(unsigned long long)cpu,(unsigned)ok,
                (unsigned long long)m55_hot.ns[CH_DRAW],(unsigned long long)m55_hot.ns[CH_DISPATCH],
                (unsigned long long)m55_hot.ns[CH_SET],(unsigned long long)m55_hot.ns[CH_DRIVER_SET],
                (unsigned long long)m55_hot.ns[CH_TEX],(unsigned long long)m55_hot.ns[CH_SUBMIT],
                (unsigned long long)m55_hot.calls[CH_DRAW],(unsigned long long)m55_hot.calls[CH_DISPATCH],
                (unsigned long long)m55_hot.calls[CH_SET]);
    }
#endif""")
replace("[M55 V10.5] session diag","[M55 V10.6] session diag")
for a in ("gpu_busy_total += ns;", "if (s1 > last_end) last_end = s1;",
          "vk_wait_seq(seq > s ? s : seq);","cq_resolve_done(s->seq);",
          "q->out[k][1] = delivered;","g_pace_gpu_ms = gpu / 1e6;",
          "plat_frame_work_gpu((uint64_t)(hint_busy * 1e6), no_gpu ? 0 : gpu, budget, (uint64_t)(game_busy * 1e6));",
          'prof = getenv("LARECOMP_VK_PROF") != NULL;',
          "if (n) vkUpdateDescriptorSets(g_vk.dev, (uint32_t)n, w, 0, NULL);",
          "vkCmdDrawIndexed(cb, icount, inst, 0, base_vertex, base_inst);"):
    if a not in s: raise RuntimeError("V10.6 invariant missing: "+a)
p.write_text(s)
test="#include <stdint.h>\n#include <stdbool.h>\n#include <assert.h>\n"+helper.split("enum { CH_DRAW")[0]+r"""
int main(void) {
    unsigned seen[32]={0};
    for(uint64_t block=0;block<32;block++) {
        unsigned count=0;
        for(unsigned j=0;j<32;j++) if(m55_hot_select(block*32+j)) { ++count; ++seen[j]; }
        assert(count==1);
    }
    for(unsigned j=0;j<32;j++) assert(seen[j]==1);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"hot.c"
    exe=Path(td)/"hot"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('botwrecomp-V10.5-diag','botwrecomp-V10.6-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v10.5"','versionName = "0.6.4-beta-m55-v10.6"')
replace("versionCode = 110","versionCode = 111")
p.write_text(s)
print("PASS: V10.6 rotating list sampling and original rendering invariants")
