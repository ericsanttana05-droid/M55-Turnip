#!/usr/bin/env python3
"""V12.1: quiet opt-in in-place and isolated optional submission interval trial."""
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
        raise RuntimeError("Unexpected V12.1 anchor: "+old)
    s=s.replace(old,new,1)

once('q=d && (!strcmp(d,"28") || !strcmp(d,"29") || !strcmp(d,"30"));',
     'q=d && (!strcmp(d,"28") || !strcmp(d,"29") || !strcmp(d,"30") || !strcmp(d,"31") || !strcmp(d,"32"));')
once('if(mode && (!strcmp(mode,"28") || !strcmp(mode,"29") || !strcmp(mode,"30"))) {',
     'if(mode && (!strcmp(mode,"28") || !strcmp(mode,"29") || !strcmp(mode,"30") || !strcmp(mode,"31") || !strcmp(mode,"32"))) {')
old=r'''static bool m55_fb_trial(const char *mode,bool turnip,bool explicit_inplace,bool force_copy) {
    return mode && !strcmp(mode,"30") && turnip && !explicit_inplace && !force_copy;
}'''
pure=r'''static bool m55_fb_trial(const char *mode,bool turnip,bool explicit_inplace,bool force_copy) {
    return mode && (!strcmp(mode,"30") || !strcmp(mode,"31") || !strcmp(mode,"32")) &&
           turnip && !explicit_inplace && !force_copy;
}
static long m55_v121_chunk(long original,bool explicit_override,const char *mode,bool turnip) {
    return !explicit_override && mode && !strcmp(mode,"32") && turnip && original==2000 ? 3000 : original;
}'''
once(old,pure)
once('why="M55 DIAG30 experimental upstream in-place";',
     'why="M55 experimental upstream in-place (DIAG30/31/32)";')
# Do not activate the V11.7 recycle timing instrumentation for new modes.
# Keep explicit overrides, the Qualcomm default, and original mode27 logic.
once('''                LOG("[M55 V11.7 SUBMISSION FUSION] diag %s chunk_us %ld explicit %d trial %d\\n",
                    mode,chunk,(int)(e!=NULL),(int)trial);
            }''',
r'''                LOG("[M55 V11.7 SUBMISSION FUSION] diag %s chunk_us %ld explicit %d trial %d\n",
                    mode,chunk,(int)(e!=NULL),(int)trial);
            }
            {
                const char *mode=getenv("LARECOMP_M55_DIAG");
                if(mode && (!strcmp(mode,"31") || !strcmp(mode,"32"))) {
                    extern bool vk_driver_is_turnip(void);
                    chunk=m55_v121_chunk(chunk,e!=NULL,mode,vk_driver_is_turnip());
                    LOG("[M55 V12.1] diag %s optional_chunk_us %ld explicit %d; framebuffer probes off\n",
                        mode,chunk,(int)(e!=NULL));
                }
            }''')
# Ensure both modes keep the original V12.0 feedback counters disabled.
for a in (
    'v=d && (!strcmp(d,"29") || !strcmp(d,"30"));',
    'if (!g_inplace_copy && bit && bit < 1u << 8 && AB("copy") != 1)',
    'if (bit && !(written & bit))',
    'if (!nosnap && si >= 0 && snap_ok[si] && existing)',
    'if (in_pass && !st.rt_dirty && (pass_written & bit)) st.rt_dirty = true, stat_inplace_breaks++, (prof_dirty[0]++, m55_lc_dirty(0));',
    'if(elapsed>m55_sched_deadline(m55_sub_slots,base,depth)) return false;',
    'm55_adapt_chunk=adapt && !getenv("LARECOMP_VK_CHUNK_US");',
    '!(AB("chunk")<0 && m55_should_defer(false,elapsed,base)))',
):
    assert a in s,a
test="#include <stdbool.h>\n#include <string.h>\n#include <assert.h>\n"+pure+r"""
int main(void) {
    const char *modes[]={NULL,"17","27","28","29","30","31","32","33"};
    const long values[]={-1,0,500,2000,3000,7000};
    for(unsigned i=0;i<sizeof modes/sizeof modes[0];i++)
        for(int t=0;t<2;t++) for(int e=0;e<2;e++) for(int c=0;c<2;c++) {
            assert(m55_fb_trial(modes[i],t,e,c)==(i>=5 && i<=7 && t && !e && !c));
            for(unsigned k=0;k<sizeof values/sizeof values[0];k++)
                assert(m55_v121_chunk(values[k],e,modes[i],t)==
                      ((i==7 && t && !e && values[k]==2000)?3000:values[k]));
        }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"v121.c"; exe=Path(td)/"v121"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
once('versionName = "0.6.4-beta-m55-v12.0"','versionName = "0.6.4-beta-m55-v12.1"')
once("versionCode = 125","versionCode = 126")
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
once('mode.matches("([1-9]|[12][0-9]|30)")','mode.matches("([1-9]|[12][0-9]|3[0-2])")')
once("botwrecomp-V12.0-diag","botwrecomp-V12.1-diag")
p.write_text(s)
print("PASS: V12.1 quiet in-place trial, optional chunk precedence, unchanged synchronization")
