#!/usr/bin/env python3
"""V9.7: bounded exact immutable snapshot sharing, with V9.6 control."""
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
        raise RuntimeError("Unexpected V9.7 anchor: "+old)
    s=s.replace(old,new,1)

# Existing read-only uniform/vertex buffer, coherent host mapping, render
# serialization and idle reset remain the prerequisites.
helper=r"""
enum { M55_SHARE_HINTS=512 };
static unsigned m55_share_key(uint64_t addr) {
    addr ^= addr >> 33;
    addr *= UINT64_C(0xff51afd7ed558ccd);
    addr ^= addr >> 33;
    return (unsigned)addr & (M55_SHARE_HINTS-1);
}
static bool m55_share_candidate(M55PoolSlot slot,uint64_t addr,uint64_t pending) {
    return pending && slot.seq && slot.seq<=pending && slot.addr==addr;
}
static bool m55_share_equal(const uint8_t *snapshot,const uint8_t *src) {
    // Including the prefix; no hash, address, generation or tail-only
    // comparison can authorize reuse of an immutable allocation.
    return !memcmp(snapshot,src,M55_POOL_SIZE);
}
static bool m55_share_extend(M55PoolSlot *slot,uint64_t addr,uint64_t pending,
                             const uint8_t *snapshot,const uint8_t *src) {
    if(!m55_share_candidate(*slot,addr,pending) || !m55_share_equal(snapshot,src))
        return false;
    slot->seq=pending;
    return true;
}
"""
replace("static bool m55_pool_enabled, m55_pool_tried;",helper+r"""
static bool m55_pool_enabled, m55_pool_tried;
static bool m55_share_on;
static uint16_t m55_share_hint[M55_SHARE_HINTS]; // slot + 1; stale hints checked
static _Atomic uint64_t m55_share_tries,m55_share_candidates,m55_share_hits;
static _Atomic uint64_t m55_share_live,m55_share_pending,m55_share_retired;
static _Atomic uint64_t m55_share_samples,m55_share_ns;
static unsigned m55_share_sample_cursor;
""")
replace("    bool sample = (m55_fine_sample_seq++ & 127u) == 0;",
r"""    if(m55_share_on) {
        atomic_fetch_add_explicit(&m55_share_tries,1,memory_order_relaxed);
        unsigned hint=m55_share_hint[m55_share_key(addr)];
        if(hint && hint<=M55_POOL_SLOTS) {
            unsigned i=hint-1;
            M55PoolSlot *slot=&m55_pool_slots[i];
            if(m55_share_candidate(*slot,addr,pending)) {
                uint64_t old_seq=slot->seq;
                uint64_t off=(uint64_t)i*M55_POOL_SIZE;
                uint8_t *ptr=m55_pool_ptr+off;
                bool timed=(m55_share_sample_cursor++ & 127u)==0;
                uint64_t t=timed ? SDL_GetTicksNS() : 0;
                bool equal=m55_share_extend(slot,addr,pending,ptr,(const uint8_t *)(uintptr_t)addr);
                if(timed) {
                    atomic_fetch_add_explicit(&m55_share_samples,1,memory_order_relaxed);
                    atomic_fetch_add_explicit(&m55_share_ns,SDL_GetTicksNS()-t,memory_order_relaxed);
                }
                atomic_fetch_add_explicit(&m55_share_candidates,1,memory_order_relaxed);
                atomic_fetch_add_explicit(&m55_pool_compared,M55_POOL_SIZE,memory_order_relaxed);
                if(equal) {
                    // Only CPU metadata changed. The existing same-submission
                    // guest_copy cache is filled by the caller as usual.
                    *out=(VkSpan){m55_pool_buf,off,ptr};
                    atomic_fetch_add_explicit(&m55_share_hits,1,memory_order_relaxed);
                    atomic_fetch_add_explicit(old_seq==pending ? &m55_share_pending :
                        old_seq<=m55_pool_done ? &m55_share_retired : &m55_share_live,1,memory_order_relaxed);
                    atomic_fetch_add_explicit(&m55_pool_saved,M55_POOL_SIZE,memory_order_relaxed);
                    m55_pool_result(true);
                    return true;
                }
            }
        }
    }
    bool sample = (m55_fine_sample_seq++ & 127u) == 0;""")
replace("    m55_pool_slots[k] = (M55PoolSlot){pending, addr};",
        """    m55_pool_slots[k] = (M55PoolSlot){pending, addr};
    if(m55_share_on) m55_share_hint[m55_share_key(addr)]=(uint16_t)(k+1);""")
replace("    memset(m55_pool_slots, 0, sizeof m55_pool_slots);",
        """    memset(m55_pool_slots, 0, sizeof m55_pool_slots);
    memset(m55_share_hint,0,sizeof m55_share_hint);
    m55_share_sample_cursor=0;""")
replace("    if (!m55_pool_enabled) return;\n    uint64_t partial",
r"""    if (!m55_pool_enabled) return;
    uint64_t sh_try=atomic_exchange_explicit(&m55_share_tries,0,memory_order_relaxed);
    uint64_t sh_cand=atomic_exchange_explicit(&m55_share_candidates,0,memory_order_relaxed);
    uint64_t sh_hit=atomic_exchange_explicit(&m55_share_hits,0,memory_order_relaxed);
    uint64_t sh_live=atomic_exchange_explicit(&m55_share_live,0,memory_order_relaxed);
    uint64_t sh_pending=atomic_exchange_explicit(&m55_share_pending,0,memory_order_relaxed);
    uint64_t sh_retired=atomic_exchange_explicit(&m55_share_retired,0,memory_order_relaxed);
    uint64_t sh_samples=atomic_exchange_explicit(&m55_share_samples,0,memory_order_relaxed);
    uint64_t sh_ns=atomic_exchange_explicit(&m55_share_ns,0,memory_order_relaxed);
    LOG("[M55 HORIZON IMMUTABLE] enabled %u tries %llu candidates %llu shared %llu inflight %llu pending %llu retired %llu zero_write_bytes %llu samples %llu compare_ns %llu\n",
        (unsigned)m55_share_on,(unsigned long long)sh_try,(unsigned long long)sh_cand,
        (unsigned long long)sh_hit,(unsigned long long)sh_live,(unsigned long long)sh_pending,
        (unsigned long long)sh_retired,(unsigned long long)(sh_hit*M55_POOL_SIZE),
        (unsigned long long)sh_samples,(unsigned long long)sh_ns);
    uint64_t partial""")
# DIAG=2: immutable + V9.6 20-slot adaptive. DIAG=10: exact V9.6
# scheduling/memory control; all previous modes retained.
replace('if(diag && (!strcmp(diag,"2") || !strcmp(diag,"9"))) return M55_SUB_MID;',
        'if(diag && (!strcmp(diag,"2") || !strcmp(diag,"9") || !strcmp(diag,"10"))) return M55_SUB_MID;')
old='diag && (!strcmp(diag, "1") || !strcmp(diag, "2") || !strcmp(diag, "3") || !strcmp(diag, "4") || !strcmp(diag, "5") || !strcmp(diag, "6") || !strcmp(diag, "7") || !strcmp(diag, "8") || !strcmp(diag, "9"))'
new=old[:-1]+' || !strcmp(diag, "10"))'
if s.count(old)!=2: raise RuntimeError("Unexpected V9.7 exec diag anchors")
s=s.replace(old,new)
replace('!strcmp(diag, "8") || !strcmp(diag, "9"));',
        '!strcmp(diag, "8") || !strcmp(diag, "9") || !strcmp(diag, "10"));')
replace("        m55_adaptive_fixed = diag && !strcmp(diag, \"3\") ? 0 :",
        """        m55_share_on = diag && !strcmp(diag,"2") && vk_driver_is_turnip();
        LOG("[M55 V9.7] immutable UBO sharing: %s\\n",m55_share_on ? "on" : "off");
        m55_adaptive_fixed = diag && !strcmp(diag, "3") ? 0 :""")
replace(r"""bool h_enable=h_diag && h_diag[0]>='1' && h_diag[0]<='9' && h_diag[1]=='\0';""",
        r"""bool h_enable=h_diag && ((h_diag[0]>='1' && h_diag[0]<='9' && h_diag[1]=='\0') || !strcmp(h_diag,"10"));""")
replace('bool adapt=h_diag && (!strcmp(h_diag,"2") || !strcmp(h_diag,"8")) && vk_driver_is_turnip();',
        'bool adapt=h_diag && (!strcmp(h_diag,"2") || !strcmp(h_diag,"8") || !strcmp(h_diag,"10")) && vk_driver_is_turnip();')
replace("[M55 V9.6] session diag","[M55 V9.7] session diag")
for a in ("m55_pool_writable(slots[k].seq, done, pending)","m55_pool_writable(slots[k].seq, done, pending)",
          "VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT | VK_BUFFER_USAGE_VERTEX_BUFFER_BIT",
          "VK_MEMORY_PROPERTY_HOST_COHERENT_BIT","vk_wait_seq(s->seq);","cq_resolve_done(s->seq);",
          "m55_pool_reset();","guest_copy_flush();"):
    if a not in s: raise RuntimeError("V9.7 invariant missing: "+a)
test=r"""
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
enum { M55_POOL_SIZE=65536 };
typedef struct { uint64_t seq,addr; } M55PoolSlot;
"""+s[s.index("static bool m55_pool_writable("):s.index("static unsigned m55_pool_set(")].split("// Address is a hint")[0]+helper+r"""
int main(void) {
    static uint8_t a[M55_POOL_SIZE],b[M55_POOL_SIZE];
    uint64_t addr=0x1234000;
    M55PoolSlot slot={8,addr};
    memset(a,42,sizeof a);memcpy(b,a,sizeof a);
    assert(m55_share_key(addr)<M55_SHARE_HINTS);
    assert(!m55_share_extend(&slot,addr+1,10,a,b));
    assert(!m55_share_extend(&slot,addr,7,a,b));
    b[0]^=1;assert(!m55_share_extend(&slot,addr,10,a,b));b[0]^=1;
    b[65535]^=1;assert(!m55_share_extend(&slot,addr,10,a,b));b[65535]^=1;
    assert(slot.seq==8);
    assert(m55_share_extend(&slot,addr,10,a,b));
    assert(slot.seq==10 && !memcmp(a,b,sizeof a));
    assert(!m55_pool_writable(slot.seq,8,11));
    assert(!m55_pool_writable(slot.seq,10,10));
    assert(m55_pool_writable(slot.seq,10,11));
    assert(m55_share_extend(&slot,addr,10,a,b));
    M55PoolSlot empty={0,addr};
    assert(!m55_share_extend(&empty,addr,10,a,b));
    // Mutate every 257th byte; no prefix/tail/interior mismatch allowed.
    for(unsigned i=0;i<M55_POOL_SIZE;i+=257) {
        b[i]^=1;assert(!m55_share_extend(&slot,addr,11,a,b));
        assert(slot.seq==10);b[i]^=1;
    }
    assert(m55_share_extend(&slot,addr,11,a,b) && slot.seq==11);
    assert(!m55_pool_writable(slot.seq,10,12));
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"immutable.c"
    exe=Path(td)/"immutable"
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
replace(r"""    if (!diag || diag[0]<'1' || diag[0]>'9' || diag[1]!='\0') diag = "unknown";""",
        r"""    if (!diag || (strcmp(diag,"10") && (diag[0]<'1' || diag[0]>'9' || diag[1]!='\0'))) diag = "unknown";""")
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('mode.matches("[1-9]")','mode.matches("([1-9]|10)")')
replace('botwrecomp-V9.6-diag','botwrecomp-V9.7-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v9.6"','versionName = "0.6.4-beta-m55-v9.7"')
replace("versionCode = 101","versionCode = 102")
p.write_text(s)
print("PASS: V9.7 full snapshot equality, stale hint rejection, extended retirement and control mode")
