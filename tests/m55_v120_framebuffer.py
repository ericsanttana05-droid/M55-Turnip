#!/usr/bin/env python3
"""V12.0: matched framebuffer experiment on the V11.9 quiet policy."""
from pathlib import Path
import subprocess
import tempfile
import sys

root=Path(sys.argv[1])
p=root/"runtime/nvn/vulkan/exec.c"
s=p.read_text()
def once(old,new):
    global s
    if s.count(old)!=1:
        raise RuntimeError("Unexpected V12.0 anchor: "+old)
    s=s.replace(old,new,1)

pure=r"""
static bool m55_fb_trial(const char *mode,bool turnip,bool explicit_inplace,bool force_copy) {
    return mode && !strcmp(mode,"30") && turnip && !explicit_inplace && !force_copy;
}
"""
once('q=d && !strcmp(d,"28");','q=d && (!strcmp(d,"28") || !strcmp(d,"29") || !strcmp(d,"30"));')
once('if(mode && !strcmp(mode,"28")) {','if(mode && (!strcmp(mode,"28") || !strcmp(mode,"29") || !strcmp(mode,"30"))) {')
anchor="static uint64_t stat_inplace_breaks;  // (passes ended so a draw reads a target the pass wrote: resolve_feedback)"
once(anchor,anchor+r"""
#ifdef __ANDROID__
"""+pure+r"""
static _Atomic uint64_t m55_fb_reuse,m55_fb_copies,m55_fb_regions,m55_fb_texels,m55_fb_active;
static bool m55_fb_probe(void) {
    static _Atomic int state=-1;
    int v=atomic_load_explicit(&state,memory_order_relaxed);
    if(v<0) {
        const char *d=getenv("LARECOMP_M55_DIAG");
        v=d && (!strcmp(d,"29") || !strcmp(d,"30"));
        atomic_store_explicit(&state,v,memory_order_relaxed);
    }
    return v!=0;
}
static void m55_fb_report(void) {
    if(!m55_fb_probe()) return;
    uint64_t copies=atomic_exchange_explicit(&m55_fb_copies,0,memory_order_relaxed);
    uint64_t reuse=atomic_exchange_explicit(&m55_fb_reuse,0,memory_order_relaxed);
    uint64_t regions=atomic_exchange_explicit(&m55_fb_regions,0,memory_order_relaxed);
    uint64_t texels=atomic_exchange_explicit(&m55_fb_texels,0,memory_order_relaxed);
    uint64_t active=atomic_exchange_explicit(&m55_fb_active,0,memory_order_relaxed);
    LOG("[M55 V12.0 FRAMEBUFFER] copies %llu snapshot_reuse %llu regions %llu texel_layers %llu copy_while_pass_open %llu\n",
        (unsigned long long)copies,(unsigned long long)reuse,(unsigned long long)regions,
        (unsigned long long)texels,(unsigned long long)active);
}
#endif
""")
# The old setting and explicit overrides remain authoritative except for the
# intentionally requested DIAG30 experiment, which uses the upstream path.
once('''                    }
#endif
                    g_inplace_copy = fb_copy || !inplace;''',
r"""                    }
                    if(m55_fb_trial(getenv("LARECOMP_M55_DIAG"),vk_driver_is_turnip(),fi!=NULL,fb_copy)) {
                        inplace=true;
                        why="M55 DIAG30 experimental upstream in-place";
                    }
#endif
                    g_inplace_copy = fb_copy || !inplace;""")
once("            if (!nosnap && si >= 0 && snap_ok[si] && existing) {\n                feedback_tex[nfeedback] = t;",
r"""            if (!nosnap && si >= 0 && snap_ok[si] && existing) {
#ifdef __ANDROID__
                if(m55_fb_probe()) atomic_fetch_add_explicit(&m55_fb_reuse,1,memory_order_relaxed);
#endif
                feedback_tex[nfeedback] = t;""")
once("            stat_feedback_copies++;",
r"""            stat_feedback_copies++;
#ifdef __ANDROID__
            const bool m55_fb_sample=m55_fb_probe();
            uint64_t m55_fb_area=0;
            if(m55_fb_sample && in_pass)
                atomic_fetch_add_explicit(&m55_fb_active,1,memory_order_relaxed);
#endif""")
copy="                vkCmdCopyImage(cb, src->image, VK_IMAGE_LAYOUT_GENERAL, dst->image, VK_IMAGE_LAYOUT_GENERAL, 1, &rg);"
once(copy,copy+r"""
#ifdef __ANDROID__
                if(m55_fb_sample)
                    m55_fb_area+=(uint64_t)rg.extent.width*rg.extent.height*rg.extent.depth*rg.dstSubresource.layerCount;
#endif""")
once("            }\n            if (g_debug_frame && (src->aspect & VK_IMAGE_ASPECT_DEPTH_BIT)) {",
r"""            }
#ifdef __ANDROID__
            if(m55_fb_sample) {
                atomic_fetch_add_explicit(&m55_fb_copies,1,memory_order_relaxed);
                atomic_fetch_add_explicit(&m55_fb_regions,dst->levels,memory_order_relaxed);
                atomic_fetch_add_explicit(&m55_fb_texels,m55_fb_area,memory_order_relaxed);
            }
#endif
            if (g_debug_frame && (src->aspect & VK_IMAGE_ASPECT_DEPTH_BIT)) {""")
reset="    stat_feedback_copies = stat_feedback_reads = stat_inplace_breaks = stat_upload_bytes = stat_build_wait_ns = stat_pipe_binds = stat_set_binds = 0;"
once(reset,reset+"\n#ifdef __ANDROID__\n    m55_fb_report();\n#endif")
for anchor in (
    'if (!g_inplace_copy && bit && bit < 1u << 8 && AB("copy") != 1)',
    'if (bit && !(written & bit))',
    'if (!nosnap && si >= 0 && snap_ok[si] && existing)',
    'snapshots_invalidate_for(t, uploaded_sync ? "cpu-upload" : "unowned");',
    'if (in_pass && !st.rt_dirty && (pass_written & bit)) st.rt_dirty = true, stat_inplace_breaks++, (prof_dirty[0]++, m55_lc_dirty(0));',
    'm55_pool_refresh',
    'if(elapsed>m55_sched_deadline(m55_sub_slots,base,depth)) return false;'
):
    assert anchor in s,anchor
# Host test actual production opt-in/precedence helper.
test="#include <stdbool.h>\n#include <string.h>\n#include <assert.h>\n"+pure+r"""
int main(void) {
    const char *modes[]={NULL,"17","27","28","29","30","31"};
    for(unsigned i=0;i<sizeof modes/sizeof modes[0];i++)
        for(int t=0;t<2;t++) for(int e=0;e<2;e++) for(int c=0;c<2;c++)
            assert(m55_fb_trial(modes[i],t,e,c)==(i==5 && t && !e && !c));
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"fb.c"; exe=Path(td)/"fb"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
once('versionName = "0.6.4-beta-m55-v11.9"','versionName = "0.6.4-beta-m55-v12.0"')
once("versionCode = 124","versionCode = 125")
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
once('mode.matches("([1-9]|1[0-9]|2[0-8])")','mode.matches("([1-9]|[12][0-9]|30)")')
once("botwrecomp-V11.9-diag","botwrecomp-V12.0-diag")
p.write_text(s)
print("PASS: V12.0 matched quiet framebuffer probes, opt-in precedence, original copy/reuse/synchronization anchors")
