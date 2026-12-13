#!/usr/bin/env python3
"""V13.1: reduce redundant async notifications and improve snapshot pool selection.
Independent implementation, inspired by Fractal's idle-thread efficiency approach.
"""
from pathlib import Path
import sys
import subprocess
import tempfile

root=Path(sys.argv[1])
p=root/"runtime/nvn/vulkan/async.c"
s=p.read_text()
def once(old,new):
    global s
    if s.count(old)!=1:
        raise RuntimeError("V13.1 unexpected anchor: "+old)
    s=s.replace(old,new,1)

# The mode is initialized before the consumer starts, and before any pool access.
# 0: unchanged notification and first-fit policy; 1: notifications; 2: both.
helper=r"""
static pthread_once_t m55_eco_once=PTHREAD_ONCE_INIT;
static int m55_eco_mode;
static unsigned m55_less_waiters;  // protected exclusively by q_lock
static void m55_eco_init(void) {
    const char *v=getenv("LARECOMP_M55_ASYNC_ECO");
    m55_eco_mode=(!v || !strcmp(v,"2")) ? 2 : !strcmp(v,"1") ? 1 : 0;
    LOG("[M55 V13.1 ASYNC] eco %d (0=legacy,1=wake,2=wake+pool)\n",m55_eco_mode);
}
static inline void m55_wait_less(void) {
    if(m55_eco_mode) m55_less_waiters++;
    pthread_cond_wait(&q_less,&q_lock);
    if(m55_eco_mode) m55_less_waiters--;
}
static inline bool m55_notify_less(int mode,unsigned waiters) {
    return !mode || waiters!=0;
}
static inline bool m55_notify_more(int mode,bool was_empty) {
    return !mode || was_empty;
}
static int m55_pool_pick(const size_t *caps,int count,size_t want,bool best) {
    int idx=-1;
    for(int i=0;i<count;i++) {
        if(caps[i]<want) continue;
        if(idx<0 || caps[i]<caps[idx]) idx=i;
        if(!best) break;
    }
    return idx;
}
"""
# Replace all existing q_less waits, and retain all original predicate loops.
old="pthread_cond_wait(&q_less, &q_lock);"
assert s.count(old)==3
s=s.replace(old,"m55_wait_less();")
once("static int on = -1;", "static int on = -1;\n"+helper)
once("        pthread_cond_broadcast(&q_less);",
     "        if(m55_notify_less(m55_eco_mode,m55_less_waiters)) pthread_cond_broadcast(&q_less);")
once("static uint64_t push(int type, uint64_t a, void *p) {\n    pthread_mutex_lock(&q_lock);",
     "static uint64_t push(int type, uint64_t a, void *p) {\n    pthread_once(&m55_eco_once,m55_eco_init);\n    pthread_mutex_lock(&q_lock);")
once("    uint64_t id = ++q_tail;", "    const bool m55_was_empty=q_head==q_tail;\n    uint64_t id = ++q_tail;")
once("    pthread_cond_signal(&q_more);",
     "    if(m55_notify_more(m55_eco_mode,m55_was_empty)) pthread_cond_signal(&q_more);")
once("""        for (int i = 0; i < snap_npool; i++)
            if (snap_cap(snap_pool[i]) >= want) { b = snap_pool[i]; snap_pool[i] = snap_pool[--snap_npool]; break; }""",
"""        pthread_once(&m55_eco_once,m55_eco_init);
        size_t caps[4];
        for(int i=0;i<snap_npool;i++) caps[i]=snap_cap(snap_pool[i]);
        int pick=m55_pool_pick(caps,snap_npool,want,m55_eco_mode==2);
        if(pick>=0) { b=snap_pool[pick]; snap_pool[pick]=snap_pool[--snap_npool]; }""")
# Preserve queue bounds, fences, snapshot lifetime, ordering, and ADPF.
for anchor in ("while (q_head == q_tail) pthread_cond_wait(&q_more, &q_lock);",
               "while (q_done < id) m55_wait_less();",
               "q_done = r.id;", "q_head++;", "if (type == REQ_PRESENT) q_presents++;",
               "if (r.type == REQ_PRESENT) q_presents--;",
               "mark_fences(handle, next, 0);", "push(REQ_EXEC, handle, copy);",
               "snap_buf_put(r.p);", "plat_render_work(frame_cpu, fps_mode_now() == 5 ? 8333333ull : 16666667ull);"):
    assert anchor in s,anchor
# Test the actual helper bodies, not a reimplementation.
a=helper.index("static inline bool m55_notify_less")
test=r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
"""+helper[a:]+r"""
int main(void) {
    uint32_t rng=0x35c481u;
    for(unsigned k=0;k<65536;k++) {
        size_t caps[4];
        for(int i=0;i<4;i++) {rng=rng*1664525u+1013904223u; caps[i]=(rng>>16)&1023u;}
        rng=rng*1664525u+1013904223u;
        int count=(rng>>16)%5;
        size_t want=(rng>>22)&1023u;
        int first=-1,best=-1;
        for(int i=0;i<count;i++) if(caps[i]>=want) {
            if(first<0) first=i;
            if(best<0 || caps[i]<caps[best]) best=i;
        }
        assert(m55_pool_pick(caps,count,want,false)==first);
        assert(m55_pool_pick(caps,count,want,true)==best);
    }
    for(unsigned waiters=0;waiters<16;waiters++) {
        assert(m55_notify_less(0,waiters));
        assert(m55_notify_less(1,waiters)==(waiters>0));
        assert(m55_notify_less(2,waiters)==(waiters>0));
    }
    assert(m55_notify_more(0,false) && m55_notify_more(0,true));
    assert(!m55_notify_more(1,false) && m55_notify_more(1,true));
    assert(!m55_notify_more(2,false) && m55_notify_more(2,true));
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"eco.c";exe=Path(td)/"eco"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
once('versionName = "0.6.4-beta-m55-v12.7"','versionName = "0.6.4-beta-m55-v13.1"')
once("versionCode = 132","versionCode = 133")
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
once("botwrecomp-V12.7-diag","botwrecomp-V13.1-diag")
p.write_text(s)
print("PASS: V13.1 async helper tests (65536 pool cases); original wait predicates and fences retained")
