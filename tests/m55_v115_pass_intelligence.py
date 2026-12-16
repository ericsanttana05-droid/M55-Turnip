#!/usr/bin/env python3
"""V11.5: sampled non-reuse pass phases and actual attachment intent."""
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
        raise RuntimeError("Unexpected V11.5 anchor (%d matches): %s"%(s.count(old),old))
    s=s.replace(old,new,1)
def extend_mode(text):
    text,n=re.subn(r'(!?)strcmp\((diag|h_diag),(\s*)"24"\)',lambda m:
        '('+m.group(0)+(' || !' if m[1] else ' && ')+'strcmp('+m[2]+','+m[3]+'"25"))',text)
    if not n: raise RuntimeError("V11.5 missing mode 24 checks")
    return text
s=extend_mode(s)
replace('m55_fusion=diag && (!strcmp(diag,"24") || !strcmp(diag,"25")) && vk_driver_is_turnip();',
        'm55_fusion=diag && !strcmp(diag,"24") && vk_driver_is_turnip();')
select=r"""
// Exactly one opening attempt in each block of 16; rotating position.
static bool m55_pi_select(uint64_t ordinal) {
    return (ordinal&15u)==(((ordinal>>4)*7u+3u)&15u);
}
"""
helper=select+r"""
enum { PI_RETIRE,PI_SCENE,PI_SUBMIT,PI_BC,PI_CMD,PI_BARRIER,PI_DEBUG,
       PI_SCALE,PI_COLOR,PI_DUP,PI_DEPTH,PI_CLEAR,PI_UPLOAD,PI_VALIDATE,
       PI_BEGIN,PI_POST,PI_COUNT };
enum { PIM_OPEN,PIM_REOPEN,PIM_FAILED,PIM_CHUNK,PIM_FLUSH,PIM_COLOR,
       PIM_DEPTH,PIM_STENCIL,PIM_LOAD,PIM_CLEAR,PIM_STORE,PIM_DUP,
       PIM_AREA,PIM_UPLOAD,PIM_UPLOADED,PIM_CVIEW,PIM_CVIEW_NS,
       PIM_DVIEW,PIM_DVIEW_NS,PIM_BVIEW,PIM_BVIEW_NS,PIM_COUNT };
typedef struct {
    uint64_t last,ns[PI_COUNT],meta[PIM_COUNT];
    bool had;
} M55PassProbe;
static _Atomic uint64_t m55_pi_ns[PI_COUNT],m55_pi_meta[PIM_COUNT];
static bool m55_pi_sample(void) {
#ifdef __ANDROID__
    static _Thread_local int enabled=-1;
    static _Thread_local uint64_t ordinal;
    if(enabled<0) {
        const char *e=getenv("LARECOMP_M55_DIAG");
        enabled=e && !strcmp(e,"25");
    }
    return enabled && m55_pi_select(ordinal++);
#else
    return false;
#endif
}
static inline void m55_pi_step(M55PassProbe *p,unsigned phase) {
    if(p) {
        uint64_t now=SDL_GetTicksNS();
        p->ns[phase]=now-p->last;
        p->last=now;
    }
}
static inline void m55_pi_count(M55PassProbe *p,unsigned k) {
    if(p) ++p->meta[k];
}
static inline uint64_t m55_pi_view_start(M55PassProbe *p) {
    return p ? SDL_GetTicksNS() : 0;
}
static inline void m55_pi_view_end(M55PassProbe *p,unsigned k,uint64_t t) {
    if(p) {
        ++p->meta[k];
        p->meta[k+1]+=SDL_GetTicksNS()-t;
    }
}
static void m55_pi_attachment(M55PassProbe *p,const VkRenderingAttachmentInfo *a,unsigned kind) {
    if(!a || !a->imageView) return;
    ++p->meta[kind];
    p->meta[PIM_LOAD]+=a->loadOp==VK_ATTACHMENT_LOAD_OP_LOAD;
    p->meta[PIM_CLEAR]+=a->loadOp==VK_ATTACHMENT_LOAD_OP_CLEAR;
    p->meta[PIM_STORE]+=a->storeOp==VK_ATTACHMENT_STORE_OP_STORE;
}
static void m55_pi_commit(M55PassProbe *p,bool ok,const VkRenderingInfo *ri,uint32_t dup) {
    if(!p) return;
    ++p->meta[!ok ? PIM_FAILED : p->had ? PIM_REOPEN : PIM_OPEN];
    if(ok) {
        for(uint32_t i=0;i<ri->colorAttachmentCount;i++)
            m55_pi_attachment(p,&ri->pColorAttachments[i],PIM_COLOR);
        m55_pi_attachment(p,ri->pDepthAttachment,PIM_DEPTH);
        m55_pi_attachment(p,ri->pStencilAttachment,PIM_STENCIL);
        for(unsigned i=0;i<8;i++) p->meta[PIM_DUP]+=(dup>>i)&1u;
        p->meta[PIM_AREA]=(uint64_t)ri->renderArea.extent.width*ri->renderArea.extent.height;
    }
    for(unsigned i=0;i<PI_COUNT;i++)
        atomic_fetch_add_explicit(&m55_pi_ns[i],p->ns[i],memory_order_relaxed);
    for(unsigned i=0;i<PIM_COUNT;i++)
        atomic_fetch_add_explicit(&m55_pi_meta[i],p->meta[i],memory_order_relaxed);
}
#ifdef __ANDROID__
static void m55_pi_report(void) {
    uint64_t m[PIM_COUNT],n[PI_COUNT];
    for(unsigned i=0;i<PIM_COUNT;i++) m[i]=atomic_exchange_explicit(&m55_pi_meta[i],0,memory_order_relaxed);
    for(unsigned i=0;i<PI_COUNT;i++) n[i]=atomic_exchange_explicit(&m55_pi_ns[i],0,memory_order_relaxed);
    if(!(m[PIM_OPEN]+m[PIM_REOPEN]+m[PIM_FAILED])) return;
    static const char *const names[PI_COUNT]={"retire","scene","submit","bc_resolve","command","barrier","debug",
        "scale","color","duplicate","depth","clear_scan","upload","validate","begin_rendering","post"};
    LOG("[M55 HORIZON PASS] open %llu reopen %llu failed %llu chunk %llu flush %llu\n",
        (unsigned long long)m[PIM_OPEN],(unsigned long long)m[PIM_REOPEN],(unsigned long long)m[PIM_FAILED],
        (unsigned long long)m[PIM_CHUNK],(unsigned long long)m[PIM_FLUSH]);
    for(unsigned i=0;i<PI_COUNT;i++)
        LOG("[M55 HORIZON PASS PHASE] phase %s ns %llu\n",names[i],(unsigned long long)n[i]);
    LOG("[M55 HORIZON PASS ATTACH] color %llu depth %llu stencil %llu load %llu clear %llu store %llu dropped %llu area_pixels %llu upload_calls %llu uploaded %llu\n",
        (unsigned long long)m[PIM_COLOR],(unsigned long long)m[PIM_DEPTH],(unsigned long long)m[PIM_STENCIL],
        (unsigned long long)m[PIM_LOAD],(unsigned long long)m[PIM_CLEAR],(unsigned long long)m[PIM_STORE],
        (unsigned long long)m[PIM_DUP],(unsigned long long)m[PIM_AREA],(unsigned long long)m[PIM_UPLOAD],(unsigned long long)m[PIM_UPLOADED]);
    LOG("[M55 HORIZON PASS VIEWS] color_calls %llu color_ns %llu depth_calls %llu depth_ns %llu bc_calls %llu bc_ns %llu\n",
        (unsigned long long)m[PIM_CVIEW],(unsigned long long)m[PIM_CVIEW_NS],
        (unsigned long long)m[PIM_DVIEW],(unsigned long long)m[PIM_DVIEW_NS],
        (unsigned long long)m[PIM_BVIEW],(unsigned long long)m[PIM_BVIEW_NS]);
}
#endif
"""
replace("static uint64_t prof_dsw, prof_cbuf, prof_set_hits, prof_set_miss;",helper+"\nstatic uint64_t prof_dsw, prof_cbuf, prof_set_hits, prof_set_miss;")
# Keep report in existing cadence; the mode check avoids draining other modes.
replace("#undef H\n}",r"""    { const char *e=getenv("LARECOMP_M55_DIAG");
      if(e && !strcmp(e,"25")) m55_pi_report(); }
#undef H
}""")
a=s.index("static void begin_pass(void) {")
b=s.index("\n}\n",a)+3
part=s[a:b]
def local(old,new):
    global part
    if part.count(old)!=1:
        raise RuntimeError("Unexpected V11.5 pass anchor (%d matches): %s"%(part.count(old),old))
    part=part.replace(old,new,1)
def before(anchor,phase):
    local(anchor,"    m55_pi_step(pi,"+phase+");\n"+anchor)
local("    if (in_pass && !st.rt_dirty) return;",
      """    if (in_pass && !st.rt_dirty) return;
    M55PassProbe storage;
    M55PassProbe *pi=m55_pi_sample() ? &storage : NULL;
    if(pi) {
        *pi=(M55PassProbe){0};
        pi->had=in_pass;
        pi->last=SDL_GetTicksNS();
    }""")
local("    vk_end_pass();","    vk_end_pass();\n    m55_pi_step(pi,PI_RETIRE);")
local("#ifdef __ANDROID__\n    {   // LARECOMP_VK_ASYNC:","    m55_pi_step(pi,PI_SCENE);\n#ifdef __ANDROID__\n    {   // LARECOMP_VK_ASYNC:")
# The upstream first-part submit has its own trigger. Count only timed chunks.
timed_chunk = "                if(m55_render_on()) m55_render_add(H_CHUNK_TRIGGER,1);\n"
local(timed_chunk + "                submit_profiled_split(GP_PASS_CHUNK);",
      timed_chunk + "                submit_profiled_split(GP_PASS_CHUNK);\n                m55_pi_count(pi,PIM_CHUNK);")
local("    if (dl_on == 2) renderer_flush();","    if (dl_on == 2) { renderer_flush(); m55_pi_count(pi,PIM_FLUSH); }")
local("#ifdef __ANDROID__\n    vk_bc_shadows_resolve","    m55_pi_step(pi,PI_SUBMIT);\n#ifdef __ANDROID__\n    vk_bc_shadows_resolve")
before("    st.rt_dirty = false;","PI_BC")
before("    static int no_barrier = -1;","PI_CMD")
local('    if (!no_barrier && AB("nobarrier") != 1) vk_full_barrier(cb);  // passes, copies and dispatches see each other\'s results',
      '    if (!no_barrier && AB("nobarrier") != 1) vk_full_barrier(cb);  // passes, copies and dispatches see each other\'s results\n    m55_pi_step(pi,PI_BARRIER);')
before("    {   // one scale for the pass:","PI_DEBUG")
before("    VkRenderingAttachmentInfo ca[8]","PI_SCALE")
local("        if (st.rt.has_cview[i])  // (a decoded BC texture drawn into as blocks: its shadow image)\n            v = vk_bc_shadow_view(t, &st.rt.cview[i], &vf, &ew, &eh);",
      """        if (st.rt.has_cview[i]) { // (a decoded BC texture drawn into as blocks: its shadow image)
            uint64_t tpi=m55_pi_view_start(pi);
            v = vk_bc_shadow_view(t, &st.rt.cview[i], &vf, &ew, &eh);
            m55_pi_view_end(pi,PIM_BVIEW,tpi);
        }""")
local("        if (!v) v = vk_view(t, &st.rt.cview[i], st.rt.has_cview[i], true, TEXTYPE_2D);",
      """        if (!v) {
            uint64_t tpi=m55_pi_view_start(pi);
            v = vk_view(t, &st.rt.cview[i], st.rt.has_cview[i], true, TEXTYPE_2D);
            m55_pi_view_end(pi,PIM_CVIEW,tpi);
        }""")
before("    // The same image in two color slots:","PI_COLOR")
before("    pass_depth = pass_stencil = VK_FORMAT_UNDEFINED;","PI_DUP")
local("        VkImageView v = vk_view(st.rt.depth, &st.rt.dview, st.rt.has_dview, true, TEXTYPE_2D);",
      """        uint64_t tpi=m55_pi_view_start(pi);
        VkImageView v = vk_view(st.rt.depth, &st.rt.dview, st.rt.has_dview, true, TEXTYPE_2D);
        m55_pi_view_end(pi,PIM_DVIEW,tpi);""")
before("    // A pass that begins with clears of whole attachments","PI_DEPTH")
before("    if (unowned_wb) {","PI_CLEAR")
local("            if (vk_tex_upload_for_load(st.rt.color[i])) {",
      """            m55_pi_count(pi,PIM_UPLOAD);
            if (vk_tex_upload_for_load(st.rt.color[i])) {
                m55_pi_count(pi,PIM_UPLOADED);""")
before("    VkRenderingInfo ri =","PI_UPLOAD")
local("    if (!vk_begin_rendering(cb, &ri, pass_color, pass_depth != VK_FORMAT_UNDEFINED ? pass_depth : pass_stencil,\n                            (VkSampleCountFlagBits)pass_samples))\n        return;",
      """    m55_pi_step(pi,PI_VALIDATE);
    bool pi_opened=vk_begin_rendering(cb, &ri, pass_color, pass_depth != VK_FORMAT_UNDEFINED ? pass_depth : pass_stencil,
                            (VkSampleCountFlagBits)pass_samples);
    m55_pi_step(pi,PI_BEGIN);
    if (!pi_opened) {
        m55_pi_commit(pi,false,&ri,pass_dup_null);
        return;
    }""")
# Earlier diagnostics can add accounting after stat_passes. Insert at
# the verified end of this function, after all existing accounting.
if not part.endswith("\n}\n"):
    raise RuntimeError("V11.5 missing begin_pass closing boundary")
if part.count("    in_pass = true;")!=1 or part.count("    pass_written = cleared_at_load;")!=1:
    raise RuntimeError("V11.5 missing successful pass publication")
tail=part[part.index("    in_pass = true;"):]
if re.search(r'\breturn\b',tail):
    raise RuntimeError("V11.5 unexpected exit after pass publication")
part=part[:-3]+"\n    m55_pi_step(pi,PI_POST);\n    m55_pi_commit(pi,true,&ri,pass_dup_null);\n}\n"
s=s[:a]+part+s[b:]
replace("[M55 V11.4] session diag","[M55 V11.5] session diag")
# Keep the exact pass hazards, attachment rules and previous memory policies.
for x in ("if (in_pass && !st.rt_dirty) return;",
          'if (!no_barrier && AB("nobarrier") != 1) vk_full_barrier(cb);',
          "ca[i].loadOp = VK_ATTACHMENT_LOAD_OP_LOAD;",
          "ca[i].storeOp = VK_ATTACHMENT_STORE_OP_STORE;",
          "ca[drop].imageView = VK_NULL_HANDLE;",
          "if (!armed_inplace) snapshots_invalidate_for(st.rt.color[i], \"cpu-upload\");",
          "pass_written = cleared_at_load;",
          "m55_pool_writable(slots[k].seq, done, pending)",
          'm55_fusion=diag && !strcmp(diag,"24") && vk_driver_is_turnip();',
          'm55_full_copy=diag && (!strcmp(diag,"22") || !strcmp(diag,"23")) && vk_driver_is_turnip();',
          'm55_success_cooldown=m55_full_copy && diag && !strcmp(diag,"23");',
          'offset_mode=mode && vk_driver_is_turnip() ? (!strcmp(mode,"19") ? 2 : !strcmp(mode,"18") ? 1 : 0) : 0;',
          "gpu_busy_total += ns;","q->out[k][1] = delivered;"):
    if x not in s: raise RuntimeError("V11.5 invariant missing: "+x)
test="#include <stdint.h>\n#include <stdbool.h>\n#include <assert.h>\n"+select+r"""
int main(void) {
    unsigned positions[16]={0};
    for(uint64_t block=0;block<1024;block++) {
        unsigned count=0;
        for(unsigned j=0;j<16;j++) if(m55_pi_select(block*16+j)) {++count;++positions[j];}
        assert(count==1);
    }
    for(unsigned j=0;j<16;j++) assert(positions[j]==64);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"sample.c";exe=Path(td)/"sample"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
for file in ("runtime/nvn/vulkan/device.c","runtime/platform/android.c"):
    p=root/file
    p.write_text(extend_mode(p.read_text()))
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('mode.matches("([1-9]|1[0-9]|2[0-4])")','mode.matches("([1-9]|1[0-9]|2[0-5])")')
replace('botwrecomp-V11.4-diag','botwrecomp-V11.5-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v11.4"','versionName = "0.6.4-beta-m55-v11.5"')
replace("versionCode = 119","versionCode = 120")
p.write_text(s)
print("PASS: V11.5 rotating pass sampling, phase/attachment instrumentation and unchanged rendering policy anchors")
