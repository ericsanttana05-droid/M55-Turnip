#!/usr/bin/env python3
"""V12.2: isolated optional chunk interval sensitivity on V12.1 quiet in-place."""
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
        raise RuntimeError("Unexpected V12.2 anchor: "+old)
    s=s.replace(old,new,1)

# Modes 33/34 inherit precisely the quiet policy and feedback path of 32.
for old in (
    'q=d && (!strcmp(d,"28") || !strcmp(d,"29") || !strcmp(d,"30") || !strcmp(d,"31") || !strcmp(d,"32"));',
    'if(mode && (!strcmp(mode,"28") || !strcmp(mode,"29") || !strcmp(mode,"30") || !strcmp(mode,"31") || !strcmp(mode,"32"))) {',
    'return mode && (!strcmp(mode,"30") || !strcmp(mode,"31") || !strcmp(mode,"32")) &&',
    'if(mode && (!strcmp(mode,"31") || !strcmp(mode,"32"))) {',
):
    var="d" if old.startswith("q=d") else "mode"
    once(old,old.replace('!strcmp('+var+',"32")','!strcmp('+var+',"32") || !strcmp('+var+',"33") || !strcmp('+var+',"34")'))
once('why="M55 experimental upstream in-place (DIAG30/31/32)";',
     'why="M55 experimental upstream in-place (DIAG30-34)";')
old=r'''static long m55_v121_chunk(long original,bool explicit_override,const char *mode,bool turnip) {
    return !explicit_override && mode && !strcmp(mode,"32") && turnip && original==2000 ? 3000 : original;
}'''
new=r'''static long m55_v121_chunk(long original,bool explicit_override,const char *mode,bool turnip) {
    if(explicit_override || !mode || !turnip || original!=2000) return original;
    if(!strcmp(mode,"32")) return 3000;
    if(!strcmp(mode,"33")) return 4000;
    if(!strcmp(mode,"34")) return 5000;
    return original;
}'''
once(old,new)
once('[M55 V12.1] diag %s optional_chunk_us','[M55 V12.2] diag %s optional_chunk_us')
# Preserve previous behavior and original synchronization/override guards.
for a in (
    'v=d && (!strcmp(d,"29") || !strcmp(d,"30"));',
    'if (!g_inplace_copy && bit && bit < 1u << 8 && AB("copy") != 1)',
    'if (bit && !(written & bit))',
    'if (!nosnap && si >= 0 && snap_ok[si] && existing)',
    'if(elapsed>m55_sched_deadline(m55_sub_slots,base,depth)) return false;',
    'm55_adapt_chunk=adapt && !getenv("LARECOMP_VK_CHUNK_US");',
    '!(AB("chunk")<0 && m55_should_defer(false,elapsed,base)))',
):
    assert a in s,a
# Test actual production helper source after modification, not a duplicate.
a=s.index("static bool m55_fb_trial(")
z=s.index("\n}",s.index("static long m55_v121_chunk(",a))+2
pure=s[a:z]
test="#include <stdbool.h>\n#include <string.h>\n#include <assert.h>\n"+pure+r"""
int main(void) {
    const char *modes[]={NULL,"17","27","28","29","30","31","32","33","34","35"};
    const long values[]={-1,0,500,2000,3000,4000,5000,7000};
    for(unsigned i=0;i<sizeof modes/sizeof modes[0];i++)
        for(int t=0;t<2;t++) for(int e=0;e<2;e++) for(int c=0;c<2;c++) {
            assert(m55_fb_trial(modes[i],t,e,c)==(i>=5 && i<=9 && t && !e && !c));
            for(unsigned k=0;k<sizeof values/sizeof values[0];k++) {
                long want=values[k];
                if(t && !e && want==2000 && i>=7 && i<=9) want=3000+(i-7)*1000;
                assert(m55_v121_chunk(values[k],e,modes[i],t)==want);
            }
        }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"v122.c"; exe=Path(td)/"v122"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
once('versionName = "0.6.4-beta-m55-v12.1"','versionName = "0.6.4-beta-m55-v12.2"')
once("versionCode = 126","versionCode = 127")
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
once('mode.matches("([1-9]|[12][0-9]|3[0-2])")','mode.matches("([1-9]|[12][0-9]|3[0-4])")')
once("botwrecomp-V12.1-diag","botwrecomp-V12.2-diag")
p.write_text(s)
print("PASS: V12.2 2/3/4/5ms optional interval sensitivity, explicit overrides, quiet feedback policy and synchronization anchors")
