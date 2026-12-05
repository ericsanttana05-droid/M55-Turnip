#!/usr/bin/env python3
"""V9.8: cached completion freshness and bounded pool capacity A/B."""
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
        raise RuntimeError("Unexpected V9.8 anchor: "+old)
    s=s.replace(old,new,1)

# Keep static metadata bounded; allocate only the selected active capacity.
replace("M55_POOL_SLOTS = 256, M55_POOL_WAYS = 8, M55_POOL_SETS = 32",
        "M55_POOL_SLOTS = 512, M55_POOL_WAYS = 8, M55_POOL_SETS = 32")
policy=r"""
static unsigned m55_capacity(const char *diag,bool turnip) {
    if(!turnip || !diag) return 256;
    if(!strcmp(diag,"2")) return 384;
    if(!strcmp(diag,"12")) return 512;
    return 256;
}
static unsigned m55_active_set(uint64_t hash,unsigned slots) {
    unsigned sets=slots/M55_POOL_WAYS;
    return sets==48 ? (unsigned)hash%48u : (unsigned)hash&(sets-1u);
}
static unsigned m55_active_wrap(unsigned pos,unsigned slots) {
    return pos>=slots ? pos-slots : pos;
}
static uint64_t m55_refresh_done(uint64_t prior,uint64_t cached,uint64_t pending) {
    // The waiter publishes a completed prefix. Ignore a value outside
    // this recording epoch; never relax the existing pending guard.
    return pending && cached<pending && cached>prior ? cached : prior;
}
"""
replace("static unsigned m55_pool_set(uint64_t addr) {",
        policy+"\nstatic unsigned m55_pool_active=256;\nstatic bool m55_pool_refresh;\nstatic unsigned m55_pool_set(uint64_t addr) {")
replace("return (unsigned)addr & (M55_POOL_SETS - 1);",
        "return m55_active_set(addr,m55_pool_active);")
replace("unsigned k = (start + i) % M55_POOL_SLOTS;",
        "unsigned k = m55_active_wrap(start+i,m55_pool_active);")
replace("*cursor = (start + M55_POOL_SPILL_SCAN) % M55_POOL_SLOTS;",
        "*cursor = m55_active_wrap(start+M55_POOL_SPILL_SCAN,m55_pool_active);")
replace(".size = (VkDeviceSize)M55_POOL_SIZE * M55_POOL_SLOTS,",
        ".size = (VkDeviceSize)M55_POOL_SIZE * m55_pool_active,")
replace("for(unsigned i=0;i<M55_POOL_SLOTS;i++) {",
        "for(unsigned i=0;i<m55_pool_active;i++) {")
replace("if(hint && hint<=M55_POOL_SLOTS) {",
        "if(hint && hint<=m55_pool_active) {")
replace("static bool m55_share_on;",
        """static bool m55_share_on;
static _Atomic uint64_t m55_refresh_checks,m55_refresh_advances,m55_refresh_seq_sum;""")
replace("    if(m55_share_on) {\n        atomic_fetch_add_explicit(&m55_share_tries,1,memory_order_relaxed);",
r"""    if(m55_pool_refresh && m55_pressure_known()) {
        uint64_t before=m55_pool_done;
        uint64_t cached=atomic_load_explicit(&done_cached,memory_order_acquire);
        m55_pool_done=m55_refresh_done(before,cached,pending);
        atomic_fetch_add_explicit(&m55_refresh_checks,1,memory_order_relaxed);
        if(m55_pool_done>before) {
            atomic_fetch_add_explicit(&m55_refresh_advances,1,memory_order_relaxed);
            atomic_fetch_add_explicit(&m55_refresh_seq_sum,m55_pool_done-before,memory_order_relaxed);
        }
    }
    if(m55_share_on) {
        atomic_fetch_add_explicit(&m55_share_tries,1,memory_order_relaxed);""")
replace("    uint64_t sh_try=atomic_exchange_explicit(&m55_share_tries,0,memory_order_relaxed);",
r"""    uint64_t refresh_checks=atomic_exchange_explicit(&m55_refresh_checks,0,memory_order_relaxed);
    uint64_t refresh_advances=atomic_exchange_explicit(&m55_refresh_advances,0,memory_order_relaxed);
    uint64_t refresh_seq_sum=atomic_exchange_explicit(&m55_refresh_seq_sum,0,memory_order_relaxed);
    LOG("[M55 HORIZON CAPACITY] slots %u mib %u refresh %u checks %llu advances %llu seq_sum %llu\n",
        m55_pool_active,m55_pool_active/16u,(unsigned)m55_pool_refresh,
        (unsigned long long)refresh_checks,(unsigned long long)refresh_advances,(unsigned long long)refresh_seq_sum);
    uint64_t sh_try=atomic_exchange_explicit(&m55_share_tries,0,memory_order_relaxed);""")
# Avoid stale fixed capacity in readiness log.
oldready='    LOG("[M55 V9.2] UBO pool ready: 32 sets x 8 ways, 32-slot spill, adaptive 4 KiB / 1 KiB / 256-byte updates, 16 MiB cached coherent memory\\n");'
replace(oldready,r"""    LOG("[M55 V9.8] UBO pool ready: %u slots, %u MiB, %u sets x 8 ways, 32-slot spill, cached coherent memory\n",
        m55_pool_active,m55_pool_active/16u,m55_pool_active/M55_POOL_WAYS);""")
# Modes 2/11/12 compare capacities with refresh; 10 is old baseline.
# Mode 13 retains V9.7 exact sharing for research only.
old='diag && (!strcmp(diag, "1") || !strcmp(diag, "2") || !strcmp(diag, "3") || !strcmp(diag, "4") || !strcmp(diag, "5") || !strcmp(diag, "6") || !strcmp(diag, "7") || !strcmp(diag, "8") || !strcmp(diag, "9") || !strcmp(diag, "10"))'
new=old[:-1]+' || !strcmp(diag, "11") || !strcmp(diag, "12") || !strcmp(diag, "13"))'
if s.count(old)!=2: raise RuntimeError("Unexpected V9.8 exec diag anchors")
s=s.replace(old,new)
replace('!strcmp(diag, "9") || !strcmp(diag, "10"));',
        '!strcmp(diag, "9") || !strcmp(diag, "10") || !strcmp(diag, "11") || !strcmp(diag, "12") || !strcmp(diag, "13"));')
replace('if(diag && (!strcmp(diag,"2") || !strcmp(diag,"9") || !strcmp(diag,"10"))) return M55_SUB_MID;',
        'if(diag && (!strcmp(diag,"2") || !strcmp(diag,"9") || !strcmp(diag,"10") || !strcmp(diag,"11") || !strcmp(diag,"12") || !strcmp(diag,"13"))) return M55_SUB_MID;')
replace('bool adapt=h_diag && (!strcmp(h_diag,"2") || !strcmp(h_diag,"8") || !strcmp(h_diag,"10")) && vk_driver_is_turnip();',
        'bool adapt=h_diag && (!strcmp(h_diag,"2") || !strcmp(h_diag,"8") || !strcmp(h_diag,"10") || !strcmp(h_diag,"11") || !strcmp(h_diag,"12") || !strcmp(h_diag,"13")) && vk_driver_is_turnip();')
replace(r"""bool h_enable=h_diag && ((h_diag[0]>='1' && h_diag[0]<='9' && h_diag[1]=='\0') || !strcmp(h_diag,"10"));""",
        r"""bool h_enable=h_diag && ((h_diag[0]>='1' && h_diag[0]<='9' && h_diag[1]=='\0') || !strcmp(h_diag,"10") || !strcmp(h_diag,"11") || !strcmp(h_diag,"12") || !strcmp(h_diag,"13"));""")
replace('        m55_share_on = diag && !strcmp(diag,"2") && vk_driver_is_turnip();',
        """        m55_pool_active=m55_capacity(diag,vk_driver_is_turnip());
        m55_pool_refresh=diag && vk_driver_is_turnip() &&
            (!strcmp(diag,"2") || !strcmp(diag,"11") || !strcmp(diag,"12"));
        m55_share_on = diag && !strcmp(diag,"13") && vk_driver_is_turnip();
        LOG("[M55 V9.8] capacity %u slots; cached refresh %d\\n",m55_pool_active,(int)m55_pool_refresh);""")
replace("[M55 V9.7] session diag","[M55 V9.8] session diag")
for a in ("m55_pool_writable(slots[k].seq, done, pending)",
          "return pending && (!last || (last < pending && last <= done));",
          "vk_wait_seq(s->seq);","cq_resolve_done(s->seq);",
          "VK_MEMORY_PROPERTY_HOST_COHERENT_BIT","vkQueueSubmit2(g_vk.queue, 1, &si, submit_fence)",
          "memset(m55_pool_slots, 0, sizeof m55_pool_slots);"):
    if a not in s: raise RuntimeError("V9.8 invariant missing: "+a)
# Verify actual selection and spill helpers at all active sizes.
a=s.index("enum { M55_POOL_SIZE")
b=s.index("static bool m55_pool_matches",a)
# Include the actual set/pick and spill, not unrelated adaptive helpers.
base=s[a:b]
# m55_pool_matches follows cooldown helpers; omit the unused cooldown functions.
base=base[:base.index("typedef struct { unsigned attempts, partial, remaining; }")]
base=base.replace("static bool m55_pool_refresh;\n","")
spill=s[s.index("enum { M55_POOL_SPILL_SCAN"):s.index("// Every skipped byte")]
test=r"""
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
"""+base+spill+r"""
int main(void) {
    assert(m55_capacity("2",true)==384);
    assert(m55_capacity("12",true)==512);
    assert(m55_capacity("11",true)==256 && m55_capacity("10",true)==256);
    assert(m55_capacity("2",false)==256);
    assert(m55_refresh_done(5,7,8)==7);
    assert(m55_refresh_done(5,8,8)==5);
    assert(m55_refresh_done(5,4,8)==5);
    assert(m55_refresh_done(5,7,0)==5);
    M55PoolSlot slots[M55_POOL_SLOTS]={0};
    for(unsigned n=256;n<=512;n+=128) {
        m55_pool_active=n;
        for(uint64_t addr=0;addr<10000;addr++)
            assert(m55_pool_set(addr)<n/M55_POOL_WAYS);
        for(unsigned i=0;i<n;i++) slots[i]=(M55PoolSlot){9,123};
        assert(m55_pool_pick(slots,123,8,10)==-1);
        unsigned cursor=n-1;
        assert(m55_pool_spill(slots,&cursor,123,8,10)==-1);
        assert(cursor==31);
        slots[n-1].seq=8;
        cursor=n-1;
        int found=m55_pool_spill(slots,&cursor,123,8,10);
        // spill excludes the home set.
        if(m55_pool_set(123)!=n/M55_POOL_WAYS-1) assert(found==(int)n-1);
        assert(!m55_pool_writable(10,10,10));
        assert(m55_pool_writable(8,8,10));
    }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"capacity.c"
    exe=Path(td)/"capacity"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p=root/"runtime/nvn/vulkan/device.c"
s=p.read_text()
replace(old,new)
p.write_text(s)
p=root/"runtime/platform/android.c"
s=p.read_text()
replace(r"""    if (!diag || (strcmp(diag,"10") && (diag[0]<'1' || diag[0]>'9' || diag[1]!='\0'))) diag = "unknown";""",
        r"""    if (!diag || (strcmp(diag,"10") && strcmp(diag,"11") && strcmp(diag,"12") && strcmp(diag,"13") && (diag[0]<'1' || diag[0]>'9' || diag[1]!='\0'))) diag = "unknown";""")
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('mode.matches("([1-9]|10)")','mode.matches("([1-9]|1[0-3])")')
replace('botwrecomp-V9.7-diag','botwrecomp-V9.8-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v9.7"','versionName = "0.6.4-beta-m55-v9.8"')
replace("versionCode = 102","versionCode = 103")
p.write_text(s)
print("PASS: V9.8 active pool capacities, bounded spill, cached completion and retirement gates")
