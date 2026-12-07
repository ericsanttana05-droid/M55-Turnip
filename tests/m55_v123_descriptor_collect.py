#!/usr/bin/env python3
"""V12.3: collect dynamic descriptor indices during existing write assembly."""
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
        raise RuntimeError("Unexpected V12.3 anchor: "+old)
    s=s.replace(old,new,1)

# DIAG35 inherits DIAG32, including 3ms optional chunk and quiet in-place.
for old in (
    'q=d && (!strcmp(d,"28") || !strcmp(d,"29") || !strcmp(d,"30") || !strcmp(d,"31") || !strcmp(d,"32") || !strcmp(d,"33") || !strcmp(d,"34"));',
    'if(mode && (!strcmp(mode,"28") || !strcmp(mode,"29") || !strcmp(mode,"30") || !strcmp(mode,"31") || !strcmp(mode,"32") || !strcmp(mode,"33") || !strcmp(mode,"34"))) {',
    'return mode && (!strcmp(mode,"30") || !strcmp(mode,"31") || !strcmp(mode,"32") || !strcmp(mode,"33") || !strcmp(mode,"34")) &&',
    'if(mode && (!strcmp(mode,"31") || !strcmp(mode,"32") || !strcmp(mode,"33") || !strcmp(mode,"34"))) {',
):
    var="d" if old.startswith("q=d") else "mode"
    once(old,old.replace('!strcmp('+var+',"34")','!strcmp('+var+',"34") || !strcmp('+var+',"35")'))
once('if(!strcmp(mode,"32")) return 3000;','if(!strcmp(mode,"32") || !strcmp(mode,"35")) return 3000;')
once('why="M55 experimental upstream in-place (DIAG30-34)";','why="M55 experimental upstream in-place (DIAG30-35)";')
once('[M55 V12.2] diag %s optional_chunk_us','[M55 V12.3] diag %s optional_chunk_us')

# Retain stable insertion ordering, including equal binding numbers.
# The collector records exactly the writes emitted by the existing two loops.
# Validate index order and live buffer pointers before changing any offset.
helper=r"""
static bool m55_v123_offsets(int n,unsigned count,const uint8_t *positions,
                             const VkWriteDescriptorSet *w,VkDescriptorBufferInfo *bi,
                             uint32_t *dyn,uint32_t *ndyn) {
    if(n<0 || n>MAX_BIND || count>(unsigned)n) return false;
    for(unsigned k=0;k<count;k++) {
        unsigned i=positions[k];
        if(i>=(unsigned)n || (k && positions[k-1]>=i) ||
           w[i].descriptorType!=VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC ||
           w[i].pBufferInfo!=&bi[i]) return false;
    }
    uint32_t bind[MAX_BIND];
    for(unsigned j=0;j<count;j++) {
        unsigned i=positions[j],k=j;
        while(k && bind[k-1]>w[i].dstBinding) {
            bind[k]=bind[k-1];
            if(dyn) dyn[k]=dyn[k-1];
            --k;
        }
        bind[k]=w[i].dstBinding;
        if(dyn) dyn[k]=(uint32_t)bi[i].offset;
        bi[i].offset=0;
    }
    if(ndyn) *ndyn=count;
    return true;
}
"""
start="static VkDescriptorSet m55_stage_set_impl("
end="static VkDescriptorSet stage_set("
a=s.index(start); z=s.index(end,a)
part=s[a:z]
original=part
def local(old,new):
    global part
    if part.count(old)!=1:
        raise RuntimeError("Unexpected V12.3 stage anchor: "+old)
    part=part.replace(old,new,1)
local("    static int offset_mode=-1;","    static int offset_mode=-1;\n    static bool m55_collect_offsets;")
local('        offset_mode=mode && vk_driver_is_turnip() ? (!strcmp(mode,"19") ? 2 : !strcmp(mode,"18") ? 1 : 0) : 0;',
r'''        offset_mode=mode && vk_driver_is_turnip() ? (!strcmp(mode,"19") ? 2 : !strcmp(mode,"18") ? 1 : 0) : 0;
        m55_collect_offsets=mode && !strcmp(mode,"35") && vk_driver_is_turnip();
        if(m55_collect_offsets) LOG("[M55 V12.3 DESCRIPTOR] emitted dynamic index collection enabled\n");''')
local("    bool planned=plan_mode && plan->valid;","    bool planned=plan_mode && plan->valid;\n    uint8_t m55_dyn_positions[MAX_BIND];\n    unsigned m55_dyn_count=0;\n    bool m55_dyn_overflow=false;")
# Assert the original assembly contains exactly two increments, one at the
# successful end of each write loop, and no other mutation of n.
mark="        n++;\n    }"
if part.count(mark)!=2:
    raise RuntimeError("Expected two emitted-write increments")
part=part.replace(mark,r"""#ifdef __ANDROID__
        if(m55_collect_offsets && w[n].descriptorType==VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC) {
            if(n<MAX_BIND && m55_dyn_count<MAX_BIND)
                m55_dyn_positions[m55_dyn_count++]=(uint8_t)n;
            else m55_dyn_overflow=true;
        }
#endif
        n++;
    }""")
local("    if(!direct)\n#endif\n    {   // dynamic uniform buffers:",
r"""    if(m55_collect_offsets && !direct && !m55_dyn_overflow)
        direct=m55_v123_offsets(n,m55_dyn_count,m55_dyn_positions,w,bi,dyn,ndyn);
    if(!direct)
#endif
    {   // dynamic uniform buffers:""")
# Descriptor cache, allocation and write calls must be byte-for-byte unchanged.
anchor="        static struct { M55SetKey keys[2]; VkDescriptorSet ds[2]; } cache[4096];"
tail="        cache[slot].ds[0] = ds;"
def cache(t):
    x=t.index(anchor); y=t.index(tail,x)+len(tail)
    return t[x:y]
assert cache(part)==cache(original)
s=s[:a]+"#ifdef __ANDROID__\n_Static_assert(MAX_BIND<=256,\"dynamic position index width\");\n"+helper+"#endif\n"+part+s[z:]
for anchor in (
    'if (n) vkUpdateDescriptorSets(g_vk.dev, (uint32_t)n, w, 0, NULL);',
    'if (ndyn) *ndyn = nd;',
    'bi[i].offset = 0;',
    'if (!g_inplace_copy && bit && bit < 1u << 8 && AB("copy") != 1)',
    'if(elapsed>m55_sched_deadline(m55_sub_slots,base,depth)) return false;',
    'v=d && (!strcmp(d,"29") || !strcmp(d,"30"));',
):
    assert anchor in s,anchor
# Compile the exact production helper and differential test against the
# original full traversal. Include duplicate bindings, non-dynamic writes,
# empty sets, null output pointers, high offsets and invalid index lists.
test=r"""
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
#define MAX_BIND 96
enum { VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC=2 };
typedef struct { uint64_t offset; } VkDescriptorBufferInfo;
typedef struct { uint32_t descriptorType,dstBinding; const VkDescriptorBufferInfo *pBufferInfo; } VkWriteDescriptorSet;
"""+helper+r"""
static uint32_t rng=123456789u;
static uint32_t rnd(void) { rng=rng*1664525u+1013904223u; return rng>>8; }
static void legacy(int n,const VkWriteDescriptorSet *w,VkDescriptorBufferInfo *bi,uint32_t *dyn,uint32_t *ndyn) {
    uint32_t nd=0,bind[MAX_BIND];
    for(int i=0;i<n;i++) {
        if(w[i].descriptorType!=VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC) continue;
        uint32_t k=nd++;
        while(k>0 && bind[k-1]>w[i].dstBinding) { bind[k]=bind[k-1];if(dyn) dyn[k]=dyn[k-1];k--; }
        bind[k]=w[i].dstBinding;
        if(dyn) dyn[k]=(uint32_t)bi[i].offset;
        bi[i].offset=0;
    }
    if(ndyn) *ndyn=nd;
}
int main(void) {
    for(unsigned round=0;round<4000;round++) {
        int n=(int)(round%(MAX_BIND+1));
        VkDescriptorBufferInfo old[MAX_BIND]={0},now[MAX_BIND]={0};
        VkWriteDescriptorSet w[MAX_BIND]={0};
        uint8_t positions[MAX_BIND];unsigned count=0;
        uint32_t a[MAX_BIND]={0},b[MAX_BIND]={0},na=999,nb=999;
        for(int i=0;i<n;i++) {
            unsigned type=1+rnd()%3;
            old[i].offset=now[i].offset=((uint64_t)rnd()<<24)|rnd();
            w[i]=(VkWriteDescriptorSet){type,rnd()%24,&now[i]};
            if(type==2) positions[count++]=(uint8_t)i;
        }
        bool output=round&1, num=round&2;
        if(count) {
            uint8_t bad[MAX_BIND];memcpy(bad,positions,count);
            bad[count-1]=(uint8_t)n;
            assert(!m55_v123_offsets(n,count,bad,w,now,b,&nb));
            assert(!memcmp(old,now,sizeof old) && nb==999);
        }
        legacy(n,w,old,output?a:0,num?&na:0);
        assert(m55_v123_offsets(n,count,positions,w,now,output?b:0,num?&nb:0));
        assert(!memcmp(old,now,sizeof old) && !memcmp(a,b,sizeof a) && na==nb);
    }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"v123.c"; exe=Path(td)/"v123"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
once('versionName = "0.6.4-beta-m55-v12.2"','versionName = "0.6.4-beta-m55-v12.3"')
once("versionCode = 127","versionCode = 128")
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
once('mode.matches("([1-9]|[12][0-9]|3[0-4])")','mode.matches("([1-9]|[12][0-9]|3[0-5])")')
once("botwrecomp-V12.2-diag","botwrecomp-V12.3-diag")
p.write_text(s)
print("PASS: V12.3 dynamic emitted indices differential tests, descriptor cache unchanged, original fallback retained")
