#!/usr/bin/env python3
"""V9.6: bounded middle ring, sampled UBO lifetime and session log identity."""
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
        raise RuntimeError("Unexpected V9.6 anchor: "+old)
    s=s.replace(old,new,1)

replace("enum { M55_SUB_BASE=16, M55_SUB_TRIAL=24 };",
        "enum { M55_SUB_BASE=16, M55_SUB_MID=20, M55_SUB_TRIAL=24 };")
replace('return diag && (!strcmp(diag,"2") || !strcmp(diag,"7")) ? M55_SUB_TRIAL : M55_SUB_BASE;',
r"""if(diag && (!strcmp(diag,"2") || !strcmp(diag,"9"))) return M55_SUB_MID;
    if(diag && (!strcmp(diag,"7") || !strcmp(diag,"8"))) return M55_SUB_TRIAL;
    return M55_SUB_BASE;""")
policy=r"""
static unsigned m55_sched_bin(unsigned slots,uint64_t depth) {
    unsigned medium=slots/2, high=slots*3/4;
    return depth<medium ? 0u : depth<high ? 1u : 2u;
}
static uint64_t m55_sched_deadline(unsigned slots,uint64_t base,uint64_t depth) {
    unsigned bin=m55_sched_bin(slots,depth);
    return bin==0 ? base : bin==1 ? base+base/2 : base*2;
}
static unsigned m55_lifetime_class(uint64_t seq,uint64_t done,uint64_t pending) {
    if(!seq) return 0;
    if(seq>=pending) return 3;
    return seq<=done ? 1 : 2;
}
"""
# Use new pure helpers; historical pressure buckets stay 12/18 for UBO comparison.
replace("""static uint64_t m55_optional_deadline(uint64_t base,uint64_t depth) {
    unsigned bin=m55_pressure_bin(depth);
    return bin==0 ? base : bin==1 ? base+base/2 : base*2;
}
static bool m55_optional_defer(uint64_t elapsed,uint64_t base,uint64_t depth) {
    return elapsed<=m55_optional_deadline(base,depth);
}
""",policy)
replace("    unsigned bin=m55_pressure_bin(depth);\n    if(bin==1)",
        "    unsigned bin=m55_sched_bin(m55_sub_slots,depth);\n    if(bin==1)")
replace("    if(!m55_optional_defer(elapsed,base,depth)) return false;",
        "    if(elapsed>m55_sched_deadline(m55_sub_slots,base,depth)) return false;")
replace("       H_SYNC_CALLS,H_SYNC_FUTURE,H_SYNC_BACKLOG,H_SYNC_UNKNOWN,H_COUNT };",
        """       H_SYNC_CALLS,H_SYNC_FUTURE,H_SYNC_BACKLOG,H_SYNC_UNKNOWN,
       H_LIFE_SAMPLES,H_LIFE_EMPTY,H_LIFE_RETIRED,H_LIFE_INFLIGHT,H_LIFE_PENDING,
       H_LIFE_MATCH_RETIRED,H_LIFE_MATCH_INFLIGHT,H_LIFE_MATCH_PENDING,H_LIFE_AGE_SUM,H_COUNT };""")
replace("#undef H\n}",
r"""    LOG("[M55 HORIZON LIFETIME] samples %llu empty %llu retired %llu inflight %llu pending %llu match_retired %llu match_inflight %llu match_pending %llu inflight_age_sum %llu\n",
        H(H_LIFE_SAMPLES),H(H_LIFE_EMPTY),H(H_LIFE_RETIRED),H(H_LIFE_INFLIGHT),H(H_LIFE_PENDING),
        H(H_LIFE_MATCH_RETIRED),H(H_LIFE_MATCH_INFLIGHT),H(H_LIFE_MATCH_PENDING),H(H_LIFE_AGE_SUM));
#undef H
}""")
# Sample 1/128 rejected allocations: read existing slot metadata only, no
# new queries, writes, locks, allocations or changes to slot selection.
replace("""    if (k < 0) {
        if(m55_render_on() && m55_pressure_known())
            m55_render_add(H_UBO_BUSY_LOW+m55_pressure_bin(m55_cached_depth(submit_seq)),1);
        atomic_fetch_add_explicit(&m55_pool_busy, 1, memory_order_relaxed);""",
"""    if (k < 0) {
        if(m55_render_on()) {
            if(m55_pressure_known())
                m55_render_add(H_UBO_BUSY_LOW+m55_pressure_bin(m55_cached_depth(submit_seq)),1);
            static unsigned h_life_sample;
            if((++h_life_sample & 127u)==0) {
                uint64_t count[4]={0},match[4]={0},ages=0;
                for(unsigned i=0;i<M55_POOL_SLOTS;i++) {
                    M55PoolSlot slot=m55_pool_slots[i];
                    unsigned kind=m55_lifetime_class(slot.seq,m55_pool_done,pending);
                    count[kind]++;
                    if(kind && slot.addr==addr) match[kind]++;
                    if(kind==2) ages+=pending-slot.seq;
                }
                m55_render_add(H_LIFE_SAMPLES,1);
                m55_render_add(H_LIFE_EMPTY,count[0]);
                m55_render_add(H_LIFE_RETIRED,count[1]);
                m55_render_add(H_LIFE_INFLIGHT,count[2]);
                m55_render_add(H_LIFE_PENDING,count[3]);
                m55_render_add(H_LIFE_MATCH_RETIRED,match[1]);
                m55_render_add(H_LIFE_MATCH_INFLIGHT,match[2]);
                m55_render_add(H_LIFE_MATCH_PENDING,match[3]);
                m55_render_add(H_LIFE_AGE_SUM,ages);
            }
        }
        atomic_fetch_add_explicit(&m55_pool_busy, 1, memory_order_relaxed);""")
old='diag && (!strcmp(diag, "1") || !strcmp(diag, "2") || !strcmp(diag, "3") || !strcmp(diag, "4") || !strcmp(diag, "5") || !strcmp(diag, "6") || !strcmp(diag, "7"))'
new=old[:-1]+' || !strcmp(diag, "8") || !strcmp(diag, "9"))'
if s.count(old)!=2: raise RuntimeError("Unexpected exec diag anchors")
s=s.replace(old,new)
replace('!strcmp(diag, "6") || !strcmp(diag, "7"));',
        '!strcmp(diag, "6") || !strcmp(diag, "7") || !strcmp(diag, "8") || !strcmp(diag, "9"));')
replace("h_diag[0]<='7'","h_diag[0]<='9'")
replace('bool adapt=h_diag && !strcmp(h_diag,"2") && vk_driver_is_turnip();',
        'bool adapt=h_diag && (!strcmp(h_diag,"2") || !strcmp(h_diag,"8")) && vk_driver_is_turnip();')
replace(r"""    if(h_enable) LOG("[M55 V9.5] optional submission pressure control: chunk %d split %d; thresholds 12/18; 1x/1.5x/2x\n",
        (int)m55_adapt_chunk,(int)m55_adapt_split);""",
r"""    if(h_enable) LOG("[M55 V9.6] session diag %s slots %u chunk %d split %d thresholds %u/%u; 1x/1.5x/2x\n",
        h_diag,m55_sub_slots,(int)m55_adapt_chunk,(int)m55_adapt_split,m55_sub_slots/2,m55_sub_slots*3/4);""")
for a in ("vk_wait_seq(s->seq);","cq_resolve_done(s->seq);","vk_wait_seq(seq > s ? s : seq);",
          "m55_pool_writable(slots[k].seq, done, pending)","vkQueueSubmit2(g_vk.queue, 1, &si, submit_fence)"):
    if a not in s: raise RuntimeError("V9.6 invariant missing: "+a)
ring=s[s.index("enum { M55_SUB_BASE"):s.index("static unsigned m55_sub_slots")]
test=r"""
#include <stdint.h>
#include <string.h>
#include <assert.h>
"""+ring+policy+r"""
int main(void) {
    assert(m55_sub_limit("2")==20 && m55_sub_limit("9")==20);
    assert(m55_sub_limit("8")==24 && m55_sub_limit("7")==24);
    assert(m55_sub_limit("6")==16 && m55_sub_limit("3")==16);
    for(unsigned n=16;n<=24;n+=4) {
        unsigned slot=0;
        for(unsigned i=0;i<10000;i++) {
            assert(slot==i%n);
            slot=m55_sub_next(slot,n);
        }
    }
    assert(m55_sub_depth_bin(25,1)==3);
    assert(m55_sched_bin(20,9)==0 && m55_sched_bin(20,10)==1);
    assert(m55_sched_bin(20,14)==1 && m55_sched_bin(20,15)==2);
    assert(m55_sched_bin(24,11)==0 && m55_sched_bin(24,12)==1);
    assert(m55_sched_bin(24,17)==1 && m55_sched_bin(24,18)==2);
    assert(m55_sched_deadline(20,2000000,10)==3000000);
    assert(m55_sched_deadline(20,3000000,15)==6000000);
    assert(m55_lifetime_class(0,8,12)==0);
    assert(m55_lifetime_class(8,8,12)==1);
    assert(m55_lifetime_class(9,8,12)==2);
    assert(m55_lifetime_class(12,8,12)==3);
    assert(m55_lifetime_class(12,12,12)==3);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"unified.c"
    exe=Path(td)/"unified"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p=root/"runtime/nvn/vulkan/device.c"
s=p.read_text()
replace(old,new)
p.write_text(s)

# Keep unique archived logs and the upstream ParcelFileDescriptor lifecycle.
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('    private static final String LOG_NAME = "botwrecomp-log.txt", LOG_PREVIOUS = "botwrecomp-log-previous.txt";', r"""    private static Uri m55LogUri, m55LogTree;
    private static String m55LogName(String mode) {
        String safe = mode != null && mode.matches("[1-9]") ? mode : "unknown";
        java.text.SimpleDateFormat fmt = new java.text.SimpleDateFormat("yyyyMMdd-HHmmss-SSS", java.util.Locale.US);
        fmt.setTimeZone(java.util.TimeZone.getTimeZone("UTC"));
        return "botwrecomp-V9.6-diag" + safe + "-" + fmt.format(new java.util.Date()) + "Z-" +
                java.util.UUID.randomUUID().toString().substring(0, 12) + ".txt";
    }""")
replace("""    // A file descriptor to write the log to, -1 without a usable folder. first: the run's first open - the last run's
    // log becomes the previous one and a new file starts; otherwise this run's is appended to. The descriptor stays
    // logPfd's until closeLog (native code writes to a dup): detachFd() tells a provider that waits for close() that
    // there will be none, and HarmonyOS's Android layer then left the file at 0 KB (#634). Native code closes it and
    // opens it again every few seconds and when the app goes to the background (runtime/platform/android.c).""",
"""    // The activity owns logPfd until closeLog; native writes to its own duplicate.
    // Keep one uniquely named document per process and folder and append on reopen.""")
replace("    public static synchronized int openLog(boolean first) {",
        "    public static synchronized int openLog(boolean first, String diagnosticMode) {")
replace("""            List<Doc> kids = self.children(tree, treeId);
            Doc cur = named(kids, LOG_NAME), prev = named(kids, LOG_PREVIOUS);
            if (first && cur != null) {
                if (prev != null) DocumentsContract.deleteDocument(cr, DocumentsContract.buildDocumentUriUsingTree(tree, prev.id));
                DocumentsContract.renameDocument(cr, DocumentsContract.buildDocumentUriUsingTree(tree, cur.id), LOG_PREVIOUS);
                cur = null;
            }
            Uri file = cur != null ? DocumentsContract.buildDocumentUriUsingTree(tree, cur.id)
                : DocumentsContract.createDocument(cr, DocumentsContract.buildDocumentUriUsingTree(tree, treeId), "text/plain", LOG_NAME);
            if (file == null) return -1;""",
"""            if (m55LogUri == null || !tree.equals(m55LogTree)) {
                Uri file = DocumentsContract.createDocument(cr,
                        DocumentsContract.buildDocumentUriUsingTree(tree, treeId), "text/plain",
                        m55LogName(diagnosticMode));
                if (file == null) return -1;
                m55LogUri = file;
                m55LogTree = tree;
            }
            Uri file = m55LogUri;""")
replace('first ? new String[] {"wt", "w"} : new String[] {"wa", "rw"}',
        'new String[] {"wa", "rw"}')
p.write_text(s)

p=root/"runtime/platform/android.c"
s=p.read_text()
replace("""    if (m && sig[1] == 'Z') fd = (*env)->CallStaticIntMethod(env, c, m, (jboolean)first);""",
r"""    if (m && sig[1] == 'Z') {
        const char *diag = getenv("LARECOMP_M55_DIAG");
        if (!diag || diag[0]<'1' || diag[0]>'9' || diag[1]!='\0') diag = "unknown";
        jstring mode = (*env)->NewStringUTF(env, diag);
        if (mode) {
            fd = (*env)->CallStaticIntMethod(env, c, m, (jboolean)first, mode);
            (*env)->DeleteLocalRef(env, mode);
        }
    }""")
replace('log_java("openLog", "(Z)I", first)',
        'log_java("openLog", "(ZLjava/lang/String;)I", first)')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v9.5"','versionName = "0.6.4-beta-m55-v9.6"')
replace("versionCode = 100","versionCode = 101")
p.write_text(s)

# Match the launcher help with the new export format. Keep other language
# dictionaries intact; they fall back to this English key.
p=root/"runtime/ui/launcher.mm"
s=p.read_text()
replace("""                       "Writes what the app reports (GPU, driver, errors) to botwrecomp-log.txt in a folder you "
                       "choose (create one, e.g. Download/BOTWRecomp), to open on the phone and send with a "
                       "bug report. Turn it on and play until the problem shows; after a crash, the run "
                       "before is kept as botwrecomp-log-previous.txt.")) {""",
"""                       "Saves a separate diagnostic log for each app session in the folder you choose. "
                       "The name includes the version, UTC date and time, and diagnostic mode when available. "
                       "Previous exported logs are kept; delete old files manually when no longer needed.")) {""")
p.write_text(s)
p=root/"runtime/ui/i18n_pt.inc"
s=p.read_text()
replace('{"Writes what the app reports (GPU, driver, errors) to botwrecomp-log.txt in a folder you choose (create one, e.g. Download/BOTWRecomp), to open on the phone and send with a bug report. Turn it on and play until the problem shows; after a crash, the run before is kept as botwrecomp-log-previous.txt.",',
        '{"Saves a separate diagnostic log for each app session in the folder you choose. The name includes the version, UTC date and time, and diagnostic mode when available. Previous exported logs are kept; delete old files manually when no longer needed.",')
replace('"Grava o que o app informa (GPU, driver, erros) no botwrecomp-log.txt, numa pasta que você escolhe (crie uma, por exemplo Download/BOTWRecomp), para abrir no celular e enviar com um relato de bug. Ligue e jogue até o problema aparecer; depois de um travamento, a execução anterior fica no botwrecomp-log-previous.txt."',
        '"Salva um log separado para cada sessão do aplicativo na pasta escolhida. O nome inclui versão, data e hora UTC e o modo de diagnóstico quando disponível. Os logs exportados anteriores são preservados; apague os arquivos antigos manualmente quando não precisar mais deles."')
p.write_text(s)

print("PASS: V9.6 middle ring, bounded scheduling, lifetime classes, unique SAF exports")
