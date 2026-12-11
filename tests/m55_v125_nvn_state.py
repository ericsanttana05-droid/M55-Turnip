#!/usr/bin/env python3
"""V12.5: recorded graphics state batch and exact unchanged vertex-state elision."""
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
        raise RuntimeError("Unexpected V12.5 anchor: "+old)
    s=s.replace(old,new,1)

# 37 inherits the DIAG36 resource batch, quiet in-place and 3ms interval.
for old in (
    'q=d && (!strcmp(d,"28") || !strcmp(d,"29") || !strcmp(d,"30") || !strcmp(d,"31") || !strcmp(d,"32") || !strcmp(d,"33") || !strcmp(d,"34") || !strcmp(d,"35") || !strcmp(d,"36"));',
    'if(mode && (!strcmp(mode,"28") || !strcmp(mode,"29") || !strcmp(mode,"30") || !strcmp(mode,"31") || !strcmp(mode,"32") || !strcmp(mode,"33") || !strcmp(mode,"34") || !strcmp(mode,"35") || !strcmp(mode,"36"))) {',
    'return mode && (!strcmp(mode,"30") || !strcmp(mode,"31") || !strcmp(mode,"32") || !strcmp(mode,"33") || !strcmp(mode,"34") || !strcmp(mode,"35") || !strcmp(mode,"36")) &&',
    'if(mode && (!strcmp(mode,"31") || !strcmp(mode,"32") || !strcmp(mode,"33") || !strcmp(mode,"34") || !strcmp(mode,"35") || !strcmp(mode,"36"))) {',
):
    var="d" if old.startswith("q=d") else "mode"
    once(old,old.replace('!strcmp('+var+',"36")','!strcmp('+var+',"36") || !strcmp('+var+',"37")'))
once('if(!strcmp(mode,"32") || !strcmp(mode,"35") || !strcmp(mode,"36")) return 3000;',
     'if(!strcmp(mode,"32") || !strcmp(mode,"35") || !strcmp(mode,"36") || !strcmp(mode,"37")) return 3000;')
once('why="M55 experimental upstream in-place (DIAG30-36)";','why="M55 experimental upstream in-place (DIAG30-37)";')
once('[M55 V12.4] diag %s optional_chunk_us','[M55 V12.5] diag %s optional_chunk_us')
once('enabled=mode && !strcmp(mode,"36") && vk_driver_is_turnip();\n        if(mode && !strcmp(mode,"36"))',
     'enabled=mode && (!strcmp(mode,"36") || !strcmp(mode,"37")) && vk_driver_is_turnip();\n        if(mode && (!strcmp(mode,"36") || !strcmp(mode,"37")))')

helper=r"""
// Caller already compared the exact live state and count. The legacy
// write is required on any change, including count-only changes.
static inline void m55_v125_vertex_copy(void *dst,const void *src,size_t bytes,
                                        bool changed,bool enabled) {
    if(!enabled || changed) memcpy(dst,src,bytes);
}
"""
once("static bool m55_v124_bind_on(void) {",helper+r"""
static bool m55_v125_state_on(void) {
    static int enabled=-1;
    if(enabled<0) {
        const char *mode=getenv("LARECOMP_M55_DIAG");
        extern bool vk_driver_is_turnip(void);
        enabled=mode && !strcmp(mode,"37") && vk_driver_is_turnip();
        if(mode && !strcmp(mode,"37"))
            LOG("[M55 V12.5 NVN STATE] contiguous state updates and unchanged vertex writes %d\n",enabled);
    }
    return enabled!=0;
}
static bool m55_v124_bind_on(void) {""")
once("    const bool bulk_bind=m55_v124_bind_on();",
     """    const bool bulk_bind=m55_v124_bind_on();
    const bool state_opt=m55_v125_state_on();
    _Static_assert(sizeof st.viewport[0]==16 && sizeof st.scissor[0]==16 &&
                   sizeof st.depth_range[0]==8,"NVN state layout");""")

# Only recorded multi-element state copies with V12.4's non-overlap,
# bounds, size and stride checks. No state compare or command skipping.
for op,field,stride in (
    ("VIEWPORTS","viewport",16),("SCISSORS","scissor",16),("DEPTH_RANGES","depth_range",8),
):
    old=f"        case CMD_SET_{op}:\n            for (uint64_t i = 0; i < r->x[1] && r->x[0] + i < 16; i++) memcpy(st.{field}[r->x[0] + i], (uint8_t *)x + i * {stride}, {stride});"
    head,body=old.split("\n",1)
    once(old,head+f"\n#ifdef __ANDROID__\n            if(state_opt && m55_v124_batch(st.{field},x,r->x[0],r->x[1],16,{stride})) break;\n#endif\n"+body)

# Preserve original count assignments, dirty bit and generation increments.
# No additional memcmp or cached state; skip only the already-equal write.
for field,count,stride in (("attrib","nattrib",4),("stream","nstream",8)):
    old=f"""            bool chg = n != st.{count} || memcmp(st.{field}, x, n * {stride}) != 0;
            if (chg) vi_gen++;
            if (!g_vk.dyn_vi) pipeline_dirty |= chg;
            st.{count} = n;
            memcpy(st.{field}, x, n * {stride});"""
    once(old,old.replace(f"            memcpy(st.{field}, x, n * {stride});",
        f"""#ifdef __ANDROID__
            m55_v125_vertex_copy(st.{field},x,n * {stride},chg,state_opt);
#else
            memcpy(st.{field}, x, n * {stride});
#endif"""))

for anchor in (
    'm55_collect_offsets=mode && !strcmp(mode,"35") && vk_driver_is_turnip();',
    'case CMD_BIND_TEXTURES_DEFERRED:',
    'memcpy(&st.tex[r->x[0]][r->x[1] + i], (const uint8_t *)(uintptr_t)r->x[3] + i * 8, 8);',
    'if ((dchain || dchain_after) && r->op != CMD_DISPATCH && !dchain_keeps(r->op))',
    'case CMD_DRAW_ARRAYS: frame_draws++; draw(r, false); split_long_pass(); break;',
    'case CMD_DRAW_ELEMENTS: frame_draws++; draw(r, true); split_long_pass(); break;',
    'if (!g_inplace_copy && bit && bit < 1u << 8 && AB("copy") != 1)',
    'if(elapsed>m55_sched_deadline(m55_sub_slots,base,depth)) return false;',
    'if (in_pass && !st.rt_dirty) return;',
):
    assert anchor in s,anchor

# Extract the actual production batch helper; test both state paths with
# complete byte equality, including untouched tail and count-only changes.
a=s.index("static bool m55_v124_batch(")
z=s.index("\n}",a)+2
test=r"""
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
"""+s[a:z]+"\n"+helper+r"""
static void legacy(void *base,const void *src,uint64_t first,uint64_t count,unsigned stride) {
    for(uint64_t i=0;i<count && first+i<16;i++)
        memcpy((unsigned char *)base+(first+i)*stride,(const unsigned char *)src+i*stride,stride);
}
static uint32_t rng=9127351u;
static unsigned rnd(void) {rng=rng*1664525u+1013904223u;return rng>>8;}
int main(void) {
    unsigned char src[256],a[256],b[256];
    for(unsigned stride=8;stride<=16;stride+=8)
        for(unsigned first=0;first<=17;first++)
            for(unsigned count=0;count<=17;count++) {
                for(unsigned i=0;i<sizeof src;i++) src[i]=(unsigned char)rnd();
                memset(a,0x5a,sizeof a);memset(b,0x5a,sizeof b);
                legacy(a,src,first,count,stride);
                if(!m55_v124_batch(b,src,first,count,16,stride)) legacy(b,src,first,count,stride);
                assert(!memcmp(a,b,sizeof a));
            }
    for(unsigned stride=4;stride<=8;stride+=4)
        for(unsigned oldn=0;oldn<=16;oldn++)
            for(unsigned n=0;n<=16;n++)
                for(unsigned pattern=0;pattern<3;pattern++)
                    for(unsigned enabled=0;enabled<2;enabled++) {
                        for(unsigned i=0;i<sizeof a;i++) a[i]=(unsigned char)rnd();
                        memcpy(b,a,sizeof b);memcpy(src,a,sizeof src);
                        if(n && pattern==1) src[0]^=1;
                        if(n && pattern==2) src[n*stride-1]^=1;
                        bool chg0=n!=oldn || memcmp(a,src,n*stride)!=0;
                        bool chg1=n!=oldn || memcmp(b,src,n*stride)!=0;
                        assert(chg0==chg1);
                        memcpy(a,src,n*stride);
                        m55_v125_vertex_copy(b,src,n*stride,chg1,enabled!=0);
                        assert(!memcmp(a,b,sizeof a));
                    }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"v125.c";exe=Path(td)/"v125"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
once('versionName = "0.6.4-beta-m55-v12.4"','versionName = "0.6.4-beta-m55-v12.5"')
once("versionCode = 129","versionCode = 130")
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
once('mode.matches("([1-9]|[12][0-9]|3[0-6])")','mode.matches("([1-9]|[12][0-9]|3[0-7])")')
once("botwrecomp-V12.4-diag","botwrecomp-V12.5-diag")
p.write_text(s)
print("PASS: V12.5 bounded NVN state batches, exact unchanged vertex-state elision and original dirty/sync anchors")
