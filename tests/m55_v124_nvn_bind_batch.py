#!/usr/bin/env python3
"""V12.4: bounded bulk copies of contiguous recorded NVN resource bindings."""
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
        raise RuntimeError("Unexpected V12.4 anchor: "+old)
    s=s.replace(old,new,1)

# DIAG36 inherits exactly DIAG32 (not the DIAG35 descriptor experiment).
for old in (
    'q=d && (!strcmp(d,"28") || !strcmp(d,"29") || !strcmp(d,"30") || !strcmp(d,"31") || !strcmp(d,"32") || !strcmp(d,"33") || !strcmp(d,"34") || !strcmp(d,"35"));',
    'if(mode && (!strcmp(mode,"28") || !strcmp(mode,"29") || !strcmp(mode,"30") || !strcmp(mode,"31") || !strcmp(mode,"32") || !strcmp(mode,"33") || !strcmp(mode,"34") || !strcmp(mode,"35"))) {',
    'return mode && (!strcmp(mode,"30") || !strcmp(mode,"31") || !strcmp(mode,"32") || !strcmp(mode,"33") || !strcmp(mode,"34") || !strcmp(mode,"35")) &&',
    'if(mode && (!strcmp(mode,"31") || !strcmp(mode,"32") || !strcmp(mode,"33") || !strcmp(mode,"34") || !strcmp(mode,"35"))) {',
):
    var="d" if old.startswith("q=d") else "mode"
    once(old,old.replace('!strcmp('+var+',"35")','!strcmp('+var+',"35") || !strcmp('+var+',"36")'))
once('if(!strcmp(mode,"32") || !strcmp(mode,"35")) return 3000;',
     'if(!strcmp(mode,"32") || !strcmp(mode,"35") || !strcmp(mode,"36")) return 3000;')
once('why="M55 experimental upstream in-place (DIAG30-35)";',
     'why="M55 experimental upstream in-place (DIAG30-36)";')
once('[M55 V12.3] diag %s optional_chunk_us','[M55 V12.4] diag %s optional_chunk_us')

# Only recorded host command payloads, not deferred guest texture handles.
# For multi-element non-overlapping ranges, the scalar memcpy loop and
# contiguous memcpy copy precisely the same bytes to the same state.
helper=r"""
static bool m55_v124_batch(void *base,const void *src,uint64_t first,uint64_t count,
                           unsigned capacity,unsigned stride) {
    // Single elements retain the original compiler-inlined scalar copy.
    if(!src || first>=capacity || count<2 || count>capacity-first ||
       (stride!=8 && stride!=16) || capacity>32) return false;
    size_t bytes=(size_t)count*stride;
    unsigned char *dst=(unsigned char *)base+(size_t)first*stride;
    uintptr_t a=(uintptr_t)dst,b=(uintptr_t)src;
    // Do not change legacy iteration semantics if ranges overlap.
    if((a>=b ? a-b : b-a)<bytes) return false;
    memcpy(dst,src,bytes);
    return true;
}
"""
once("static void exec_list(uint64_t handle, int depth) {\n    uint64_t p = handle;",
     "#ifdef __ANDROID__\n"+helper+r"""
static bool m55_v124_bind_on(void) {
    static int enabled=-1;
    if(enabled<0) {
        const char *mode=getenv("LARECOMP_M55_DIAG");
        extern bool vk_driver_is_turnip(void);
        enabled=mode && !strcmp(mode,"36") && vk_driver_is_turnip();
        if(mode && !strcmp(mode,"36"))
            LOG("[M55 V12.4 NVN BIND] contiguous recorded resource bindings %d\n",enabled);
    }
    return enabled!=0;
}
#endif
static void exec_list(uint64_t handle, int depth) {
#ifdef __ANDROID__
    const bool bulk_bind=m55_v124_bind_on();
    _Static_assert(sizeof st.vbuf[0]==16 && sizeof st.ubuf[0][0]==16 &&
                   sizeof st.sbuf[0][0]==16 && sizeof st.tex[0][0]==8 &&
                   sizeof st.img[0][0]==8,"NVN recorded resource layout");
#endif
    uint64_t p = handle;""")
# If clamped, malformed, overlapping, or single-element, use the exact
# existing loop. Stage bounds are checked before forming the row pointer.
for op,field,cap,stride in (
    ("VERTEX_BUFFERS","vbuf",16,16),
    ("UNIFORM_BUFFERS","ubuf",18,16),
    ("STORAGE_BUFFERS","sbuf",16,16),
    ("TEXTURES","tex",32,8),
    ("IMAGES","img",8,8),
):
    if op=="VERTEX_BUFFERS":
        old=f"        case CMD_BIND_{op}:\n            for (uint64_t i = 0; i < r->x[1] && r->x[0] + i < {cap}; i++) memcpy(&st.{field}[r->x[0] + i], (uint8_t *)x + i * {stride}, {stride});"
        call=f"bulk_bind && m55_v124_batch(st.{field},x,r->x[0],r->x[1],{cap},{stride})"
    else:
        old=f"        case CMD_BIND_{op}:\n            for (uint64_t i = 0; i < r->x[2] && r->x[1] + i < {cap} && r->x[0] < 6; i++)\n                memcpy(&st.{field}[r->x[0]][r->x[1] + i], (uint8_t *)x + i * {stride}, {stride});"
        call=f"bulk_bind && r->x[0]<6 && m55_v124_batch(st.{field}[r->x[0]],x,r->x[1],r->x[2],{cap},{stride})"
    head,body=old.split("\n",1)
    once(old,head+"\n#ifdef __ANDROID__\n            if("+call+") break;\n#endif\n"+body)
# Check that the new path does not change the dispatch chain, draw calls,
# deferred guest reads, descriptor collection policy or GPU barriers.
for anchor in (
    'm55_collect_offsets=mode && !strcmp(mode,"35") && vk_driver_is_turnip();',
    'case CMD_BIND_TEXTURES_DEFERRED:',
    'memcpy(&st.tex[r->x[0]][r->x[1] + i], (const uint8_t *)(uintptr_t)r->x[3] + i * 8, 8);',
    'if ((dchain || dchain_after) && r->op != CMD_DISPATCH && !dchain_keeps(r->op))',
    'case CMD_DRAW_ARRAYS: frame_draws++; draw(r, false); split_long_pass(); break;',
    'case CMD_DRAW_ELEMENTS: frame_draws++; draw(r, true); split_long_pass(); break;',
    'if (!g_inplace_copy && bit && bit < 1u << 8 && AB("copy") != 1)',
    'if(elapsed>m55_sched_deadline(m55_sub_slots,base,depth)) return false;',
):
    assert anchor in s,anchor

test=r"""
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
"""+helper+r"""
static void legacy(void *base,const void *src,uint64_t first,uint64_t count,unsigned cap,unsigned stride) {
    for(uint64_t i=0;i<count && first+i<cap;i++)
        memcpy((unsigned char *)base+(first+i)*stride,(const unsigned char *)src+i*stride,stride);
}
int main(void) {
    unsigned char src[32*16],a[32*16],b[32*16];
    const unsigned caps[]={8,16,18,32};
    for(unsigned i=0;i<sizeof src;i++) src[i]=(unsigned char)(i*73u+i/9u);
    for(unsigned c=0;c<sizeof caps/sizeof caps[0];c++)
        for(unsigned stride=8;stride<=16;stride+=8)
            for(uint64_t first=0;first<=caps[c]+1;first++)
                for(uint64_t count=0;count<=caps[c]+1;count++) {
                    unsigned cap=caps[c];
                    memset(a,0xa5,sizeof a); memset(b,0xa5,sizeof b);
                    legacy(a,src,first,count,cap,stride);
                    bool hit=m55_v124_batch(b,src,first,count,cap,stride);
                    assert(hit==(first<cap && count>=2 && count<=cap-first));
                    if(!hit) legacy(b,src,first,count,cap,stride);
                    assert(!memcmp(a,b,sizeof a));
                }
    memset(a,0x51,sizeof a);memcpy(b,a,sizeof a);
    assert(!m55_v124_batch(a,a+8,0,3,16,16));
    assert(!m55_v124_batch(a,a,1,3,16,16));
    assert(!m55_v124_batch(a,src,UINT64_MAX,2,16,16));
    assert(!m55_v124_batch(a,src,0,UINT64_MAX,16,16));
    assert(!m55_v124_batch(a,0,0,2,16,16));
    assert(!memcmp(a,b,sizeof a));
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"v124.c"; exe=Path(td)/"v124"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
once('versionName = "0.6.4-beta-m55-v12.3"','versionName = "0.6.4-beta-m55-v12.4"')
once("versionCode = 128","versionCode = 129")
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
once('mode.matches("([1-9]|[12][0-9]|3[0-5])")','mode.matches("([1-9]|[12][0-9]|3[0-6])")')
once("botwrecomp-V12.3-diag","botwrecomp-V12.4-diag")
p.write_text(s)
print("PASS: V12.4 bounded NVN resource binding copies, overlap/invalid fallback, original draw and sync anchors")
