#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
UPSTREAM=95004f933db5d017815a6264c32c542ad0967eeb
SRC="$ROOT/botw_m55_workdir"
DIST="$ROOT/botw_m55_dist"
: "${ANDROID_HOME:?Android SDK required}"
export ANDROID_NDK="$ANDROID_HOME/ndk/30.0.16248370"
export ANDROID_NDK_LINUX="$ANDROID_NDK"
export PATH="$ANDROID_HOME/cmake/3.30.4/bin:$PATH"
export CMAKE_BUILD_PARALLEL_LEVEL=2
test -s "$HOME/.botwrecompandroid/keystore.properties" || { echo "Permanent signing key required"; exit 1; }
test -x "$ANDROID_NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/clang"
test ! -e "$SRC" || { echo "Use a fresh checkout (workdir already exists)"; exit 1; }
mkdir -p "$SRC" "$DIST"
git -C "$SRC" init -q
git -C "$SRC" remote add origin https://github.com/mamcjr/BOTWRecompAndroid.git
git -C "$SRC" fetch --depth=1 origin "$UPSTREAM"
git -C "$SRC" checkout --detach FETCH_HEAD
test "$(git -C "$SRC" rev-parse HEAD)" = "$UPSTREAM"
git -C "$SRC" submodule update --init --recursive
cd "$SRC"
python3 - <<'PY'
from pathlib import Path
def replace(path, before, after, count=1):
    p = Path(path)
    s = p.read_text()
    assert s.count(before) == count, f"Unexpected source: {path}"
    p.write_text(s.replace(before, after))
# Use Google's documented HTTPS mirror for Maven Central in both repository scopes.
replace("android/botwrecompandroid/settings.gradle.kts", "mavenCentral()",
        'maven { url = uri("https://maven-central.storage-download.googleapis.com/maven2/") }', 2)
base = "android/botwrecompandroid/app/"
replace(base+"src/main/cpp/CMakeLists.txt",
        "target_compile_options(main PRIVATE -O2 -g -fno-strict-aliasing",
        "target_compile_options(main PRIVATE -O3 -mtune=cortex-a710 -g -fno-strict-aliasing")
replace(base+"build.gradle.kts", 'applicationId = "com.botwrecomp.android"',
        'applicationId = "com.botwrecomp.android.m55.v2"')
replace(base+"build.gradle.kts", 'versionName = "0.6.3-beta"',
        'versionName = "0.6.3-beta-m55-v6.2"')
replace(base+"src/main/AndroidManifest.xml", 'android:label="BOTWRecompAndroid"',
        'android:label="BOTWRecomp M55"')
replace(base+"src/main/res/xml/shortcuts.xml", 'android:targetPackage="com.botwrecomp.android"',
        'android:targetPackage="com.botwrecomp.android.m55.v2"', 3)
replace(base+"build.gradle.kts", 'versionCode = 61', 'versionCode = 77')
# Keep the upstream 7 GiB heap guard, all GPU synchronization and byte equality checks.
replace("runtime/nvn/vulkan/exec.c", "static uint64_t ga_load_copy(uint64_t at, uint64_t size) {\n    static struct { uint64_t at, size, off, seq, gen; bool valid; } cache[64];\n    static int reuse = -1;\n    if (reuse < 0) { const char *e = getenv(\"LARECOMP_GCOPY_REUSE\"); reuse = !e || atoi(e) != 0; }\n    uint64_t seq = vk_pending_seq();\n    unsigned slot = (unsigned)((at >> 8) ^ (size >> 8)) & 63;\n    const uint8_t *src = (const uint8_t *)(uintptr_t)(HEAP_BASE + at);\n    if (reuse && cache[slot].valid && cache[slot].seq == seq && cache[slot].gen == gcopy_gen &&\n        cache[slot].at == at && cache[slot].size == size && !memcmp(ga_ptr + cache[slot].off, src, size))\n        return cache[slot].off;\n    uint64_t off = ga_ring(size);\n    if (off == ~0ull) return off;\n    memcpy(ga_ptr + off, src, size);\n    ga_wrote(off, size);\n    cache[slot].at = at; cache[slot].size = size; cache[slot].off = off;\n    cache[slot].seq = seq; cache[slot].gen = gcopy_gen; cache[slot].valid = true;\n    return off;\n}", "// M55 V2: four-way immutable load-copy cache. All original lifetime and byte checks remain.\nenum { M55_GA_SETS = 64, M55_GA_WAYS = 4 };\ntypedef struct { uint64_t at, size, off, seq, gen; bool valid; } M55GaCopy;\nstatic M55GaCopy m55_ga_cache[M55_GA_SETS][M55_GA_WAYS];\nstatic unsigned m55_ga_next[M55_GA_SETS];\nstatic uint64_t m55_ga_hits, m55_ga_misses, m55_ga_bytes;\nstatic uint64_t ga_load_copy(uint64_t at, uint64_t size) {\n    static int reuse = -1;\n    if (reuse < 0) { const char *e = getenv(\"LARECOMP_GCOPY_REUSE\"); reuse = !e || atoi(e) != 0; }\n    uint64_t seq = vk_pending_seq(), gen = gcopy_gen;\n    uint64_t h = ((at >> 8) * 0x9E3779B97F4A7C15ull) ^ ((size >> 8) * 0xC2B2AE3D27D4EB4Full);\n    unsigned set = (unsigned)(h ^ (h >> 32)) & (M55_GA_SETS - 1);\n    const uint8_t *src = (const uint8_t *)(uintptr_t)(HEAP_BASE + at);\n    M55GaCopy *victim = NULL;\n    if (reuse) {\n        for (unsigned i = 0; i < M55_GA_WAYS; i++) {\n            M55GaCopy *c = &m55_ga_cache[set][i];\n            if (!c->valid || c->seq != seq || c->gen != gen) {\n                if (!victim) victim = c;\n                continue;\n            }\n            if (c->at != at || c->size != size) continue;\n            if (!memcmp(ga_ptr + c->off, src, size)) {\n                m55_ga_hits++;\n                m55_ga_bytes += size;\n                return c->off;\n            }\n            victim = c;\n            break;\n        }\n    }\n    uint64_t off = ga_ring(size);\n    if (off == ~0ull) return off;\n    memcpy(ga_ptr + off, src, size);\n    ga_wrote(off, size);\n    m55_ga_misses++;\n    if (reuse) {\n        if (!victim) victim = &m55_ga_cache[set][m55_ga_next[set]++ % M55_GA_WAYS];\n        *victim = (M55GaCopy){.at = at, .size = size, .off = off, .seq = seq, .gen = gen, .valid = true};\n    }\n    return off;\n}")
replace("runtime/nvn/vulkan/exec.c", "    uint64_t len = e->hi - e->lo;\n    VkCommandBuffer barrier_cb = VK_NULL_HANDLE;", "    uint64_t len = e->hi - e->lo;\n    // M55 V2: unchanged resident range needs no per-block scan.\n    if (len >= 4096 && !memcmp(g, e->shadow, len)) return;\n    VkCommandBuffer barrier_cb = VK_NULL_HANDLE;")
replace("runtime/nvn/vulkan/exec.c", "static void gres_reset(void) {\n    pthread_mutex_lock(&gc_lock);", "static void gres_reset(void) {\n    LOG(\"[M55 V2] arena reuse: %llu hits, %llu copied, %.1f MB reused; fallback ring %llu, table %llu\\n\",\n        (unsigned long long)m55_ga_hits, (unsigned long long)m55_ga_misses, m55_ga_bytes / 1048576.0,\n        (unsigned long long)stat_gres_fail[2], (unsigned long long)stat_gres_fail[1]);\n    memset(m55_ga_cache, 0, sizeof m55_ga_cache);\n    memset(m55_ga_next, 0, sizeof m55_ga_next);\n    m55_ga_hits = m55_ga_misses = m55_ga_bytes = 0;\n    pthread_mutex_lock(&gc_lock);")
replace("runtime/nvn/vulkan/exec.c", "static uint64_t ga_ring(uint64_t size) {\n    size = (size + 255) & ~255ull;\n    if (size > GA_SEG) return ~0ull;\n    if (ga_head / GA_SEG != (ga_head + size - 1) / GA_SEG || ga_head + size > GA_SIZE - 4096) {  // (the last 4 KB: GMISS)\n        ga_head = (ga_head / GA_SEG + 1) * GA_SEG;\n        if (ga_head >= GA_SIZE) ga_head = GA_RES;\n        uint64_t q = ga_seg_seq[ga_head / GA_SEG];\n        if (q >= vk_pending_seq()) return ~0ull;\n        if (q) vk_wait_seq(q);  // (the segment's last readers done)\n    }\n    uint64_t off = ga_head;\n    ga_head += size;\n    ga_seg_seq[off / GA_SEG] = vk_pending_seq();\n    return off;\n}", "static uint64_t ga_ring(uint64_t size) {\n    size = (size + 255) & ~255ull;\n    if (!size || size > GA_SEG) return ~0ull;\n    // M55 V2: only advance the ring after the destination segment is available.\n    // Never allocate the last 4 KB (GMISS), even after crossing a segment boundary.\n    uint64_t off = ga_head;\n    if (off / GA_SEG != (off + size - 1) / GA_SEG || off + size > GA_SIZE - 4096) {\n        off = (off / GA_SEG + 1) * GA_SEG;\n        if (off >= GA_SIZE || off + size > GA_SIZE - 4096) off = GA_RES;\n    }\n    if (off != ga_head || off % GA_SEG == 0) {\n        uint64_t q = ga_seg_seq[off / GA_SEG];\n        if (q >= vk_pending_seq()) return ~0ull;\n        if (q) vk_wait_seq(q);\n    }\n    ga_head = off + size;\n    ga_seg_seq[off / GA_SEG] = vk_pending_seq();\n    return off;\n}")
replace("runtime/nvn/vulkan/exec.c", "static uint64_t stat_upload_bytes;", "static uint64_t stat_upload_bytes;\n// M55 V3: separate arena and descriptor reuse from generic transient uploads.\nstatic _Atomic uint64_t m55_arena_hits, m55_arena_copies, m55_arena_reused, m55_arena_written, m55_gmap_hits, m55_gmap_misses;")
replace("runtime/nvn/vulkan/exec.c", "static struct { uint64_t seq; uint32_t tab[(GMAP_MAX + 1) * 4]; VkSpan span; } c[8];\n    static int next;\n    uint64_t seq = vk_pending_seq();\n    for (int i = 0; i < 8; i++)\n        if (c[i].seq == seq && !memcmp(c[i].tab, gmap_tab, sizeof c[i].tab)) return c[i].span;", "static struct { uint64_t seq; uint32_t tab[(GMAP_MAX + 1) * 4]; VkSpan span; } c[16];\n    static int next, recent;\n    uint64_t seq = vk_pending_seq();\n    // Try the most recent table first, then the other entries; exact equality is still required.\n    for (int k = 0; k < 16; k++) {\n        int i = (recent + 16 - k) % 16;\n        if (c[i].seq == seq && !memcmp(c[i].tab, gmap_tab, sizeof c[i].tab)) {\n            recent = i;\n            atomic_fetch_add_explicit(&m55_gmap_hits, 1, memory_order_relaxed);\n            return c[i].span;\n        }\n    }\n    atomic_fetch_add_explicit(&m55_gmap_misses, 1, memory_order_relaxed);")
replace("runtime/nvn/vulkan/exec.c", "    next = (next + 1) % 8;\n    return sp;\n}\n#endif", "    recent = next;\n    next = (next + 1) % 16;\n    return sp;\n}\n#endif")
replace("runtime/nvn/vulkan/exec.c", "                m55_ga_hits++;\n                m55_ga_bytes += size;", "                m55_ga_hits++;\n                m55_ga_bytes += size;\n                atomic_fetch_add_explicit(&m55_arena_hits, 1, memory_order_relaxed);\n                atomic_fetch_add_explicit(&m55_arena_reused, size, memory_order_relaxed);")
replace("runtime/nvn/vulkan/exec.c", "    m55_ga_misses++;\n    if (reuse) {", "    m55_ga_misses++;\n    atomic_fetch_add_explicit(&m55_arena_copies, 1, memory_order_relaxed);\n    atomic_fetch_add_explicit(&m55_arena_written, size, memory_order_relaxed);\n    if (reuse) {")
replace("runtime/nvn/vulkan/exec.c", "    // M55 V2: unchanged resident range needs no per-block scan.\n    if (len >= 4096 && !memcmp(g, e->shadow, len)) return;\n    VkCommandBuffer barrier_cb = VK_NULL_HANDLE;\n    for (uint64_t b = 0; b < len;) {", "    // M55 V3: skip unchanged 4 KiB chunks, compare changed chunks at original 256 B granularity.\n    VkCommandBuffer barrier_cb = VK_NULL_HANDLE;\n    for (uint64_t b = 0; b < len;) {\n        if (len - b >= 4096 && !memcmp(g + b, e->shadow + b, 4096)) { b += 4096; continue; }")
replace("runtime/nvn/vulkan/exec.c", "    int compiles = atomic_exchange(&stat_compiles, 0);", "    uint64_t mh = atomic_exchange_explicit(&m55_arena_hits, 0, memory_order_relaxed);\n    uint64_t mc = atomic_exchange_explicit(&m55_arena_copies, 0, memory_order_relaxed);\n    uint64_t mr = atomic_exchange_explicit(&m55_arena_reused, 0, memory_order_relaxed);\n    uint64_t mw = atomic_exchange_explicit(&m55_arena_written, 0, memory_order_relaxed);\n    uint64_t gh = atomic_exchange_explicit(&m55_gmap_hits, 0, memory_order_relaxed);\n    uint64_t gm = atomic_exchange_explicit(&m55_gmap_misses, 0, memory_order_relaxed);\n    LOG(\"[M55 V3] arena hits %llu copies %llu reused %.1f MiB written %.1f MiB; gmap hits %llu misses %llu\\n\",\n        (unsigned long long)mh, (unsigned long long)mc, mr / 1048576.0, mw / 1048576.0,\n        (unsigned long long)gh, (unsigned long long)gm);\n    int compiles = atomic_exchange(&stat_compiles, 0);")
replace("runtime/hle/framepace.c", "    int fps = forced >= 0 ? forced : fps_mode_now() == 1 ? 30 : fps_mode_now() == 3 ? 20\n            : fps_mode_now() == 4 ? vk_between_fps() : 60;", "    const int mode = fps_mode_now(); // one sample for a consistent cap (cf. Peanuts Native frame-rate notes)\n    int fps = forced >= 0 ? forced : mode == 1 ? 30 : mode == 3 ? 20\n            : mode == 4 ? vk_between_fps() : 60;")
replace("runtime/hle/framepace.c", "        static int fits;\n        bool can = (iv == 3 && fps_mode_now() != 3 && w > 0 && w < 26.0) ||\n                   (iv == 2 && fps_mode_now() == 2 && w > 0 && w < 13.0);\n        fits = can ? fits + 1 : 0;\n        if (fits > 60) iv--, slow = iv == 1 ? 0.5f : 1.0f, fits = 0;", "        static uint64_t fits_since, fits_last;\n        const int mode = fps_mode_now();\n        bool can = !paused && !held && !no_escape && !old_rules && !g_thermal_hot &&\n                   ((iv == 3 && mode != 3 && w > 0 && w < 26.0) ||\n                    (iv == 2 && mode == 2 && w > 0 && w < 13.0));\n        if (!can) fits_since = 0;\n        else {\n            if (!fits_since || now - fits_last > 250000000ull) fits_since = now;\n            if (now - fits_since >= 2000000000ull) {\n                iv--; slow = iv == 1 ? 0.5f : 1.0f; fits_since = 0;\n                LOG(\"[M55 V3] pacing recovered: interval %u, work %.1f ms\\n\", iv, w);\n            }\n        }\n        fits_last = now;")
replace("runtime/hle/framepace.c", "    last_iv = g_vfr_iv = iv;", "    if (last_iv && iv != last_iv)\n        LOG(\"[M55 V3] interval %u -> %u, work %.1f ms, ratio %.3f, thermal hot %d\\n\", last_iv, iv, w, ratio, (int)g_thermal_hot);\n    last_iv = g_vfr_iv = iv;")
replace("runtime/nvn/vulkan/exec.c", "static uint64_t stat_upload_bytes;", "static uint64_t stat_upload_bytes;\n// M55 V4: counters for real submission and vertex upload work; sampled in renderer_stats.\nstatic _Atomic uint64_t m55_wb_wait, m55_wb_submit, m55_wb_alt, m55_submit_present, m55_submit_upload;\nstatic _Atomic uint64_t m55_vc_clean, m55_vc_dirty, m55_vc_bytes, m55_vc_full;")
replace("runtime/nvn/vulkan/exec.c", "#define WB_SMALL 128\n#define WB_BIG 32\n#define WB_SLOTS (WB_SMALL + WB_BIG)", "#define WB_SMALL_MAX 256\n#define WB_BIG_MAX 48\n#define WB_SMALL (vk_low_ram() ? 128 : WB_SMALL_MAX)\n#define WB_BIG (vk_low_ram() ? 32 : WB_BIG_MAX)\n#define WB_SLOTS (WB_SMALL_MAX + WB_BIG_MAX)")
replace("runtime/nvn/vulkan/exec.c", "        wb_ptr = info.pMappedData;\n    }\n    // (the slot by the copy's size", "        wb_ptr = info.pMappedData;\n        LOG(\"[M55 V4] write-back pool: %d small, %d large, %.2f MiB\\n\", WB_SMALL, WB_BIG, (double)bi.size / 1048576.0);\n    }\n    // (the slot by the copy's size")
replace("runtime/nvn/vulkan/exec.c", "    WbEntry *e = &wb_ent[base + *next];\n    if (e->busy) {", "    WbEntry *e = &wb_ent[base + *next];\n    // The apply path sorts by order, not by slot. Prefer an idle slot before forcing a GPU wait.\n    if (e->busy) {\n        for (int d = 1; d < count; d++) {\n            int k = (*next + d) % count;\n            if (!wb_ent[base + k].busy) {\n                *next = k;\n                e = &wb_ent[base + k];\n                atomic_fetch_add_explicit(&m55_wb_alt, 1, memory_order_relaxed);\n                break;\n            }\n        }\n    }\n    if (e->busy) {")
replace("runtime/nvn/vulkan/exec.c", "        if (seq >= vk_pending_seq()) renderer_submit();  // (its copy is in the work being recorded: send it)\n        wait_why = \"write-back slots full\";", "        atomic_fetch_add_explicit(&m55_wb_wait, 1, memory_order_relaxed);\n        if (seq >= vk_pending_seq()) {\n            atomic_fetch_add_explicit(&m55_wb_submit, 1, memory_order_relaxed);\n            renderer_submit();  // the copy is still being recorded: submit it before waiting\n        }\n        wait_why = \"write-back slots full\";")
replace("runtime/nvn/vulkan/exec.c", "    if (!s->main_begun && !s->upload_begun && !wait && !signal) return;\n    VkCommandBufferSubmitInfo cbs[2];", "    if (!s->main_begun && !s->upload_begun && !wait && !signal) return;\n    if (wait || signal) atomic_fetch_add_explicit(&m55_submit_present, 1, memory_order_relaxed);\n    VkCommandBufferSubmitInfo cbs[2];")
replace("runtime/nvn/vulkan/exec.c", "    vc_flush();\n#ifdef __ANDROID__\n    ga_flush_dirty();", "    vc_flush();\n    if (s->upload_begun) atomic_fetch_add_explicit(&m55_submit_upload, 1, memory_order_relaxed);\n#ifdef __ANDROID__\n    ga_flush_dirty();")
replace("runtime/nvn/vulkan/exec.c", "    prof_vc_scan_ns += SDL_GetTicksNS() - t0;\n    VkCommandBuffer cb = vk_upload_cmd();", "    prof_vc_scan_ns += SDL_GetTicksNS() - t0;\n    // Begin the upload command buffer only if there are dirty pages to copy.\n    VkCommandBuffer cb = VK_NULL_HANDLE;\n    uint64_t clean = 0, dirty = 0, bytes = 0, full = 0;")
replace("runtime/nvn/vulkan/exec.c", "        VkBufferCopy cp[64];\n        int nc = 0;\n        for (uint64_t p = e->lo / VC_PAGE;", "        VkBufferCopy cp[128];\n        int nc = 0;\n        for (uint64_t p = e->lo / VC_PAGE;")
replace("runtime/nvn/vulkan/exec.c", "            if (nc == 64) { nc = 1; cp[0] = (VkBufferCopy){e->lo, 0, e->hi - e->lo}; break; }  // (scattered: the whole range)", "            if (nc == (int)(sizeof cp / sizeof cp[0])) { full++; nc = 1; cp[0] = (VkBufferCopy){e->lo, 0, e->hi - e->lo}; break; }  // scattered: bounded fallback")
replace("runtime/nvn/vulkan/exec.c", "        if (nc && gmem_buf) copy_buffer(cb, gmem_buf, e->buf, (uint32_t)nc, cp);", "        if (nc) {\n            dirty++;\n            if (!cb) cb = vk_upload_cmd();\n            for (int k = 0; k < nc; k++) bytes += cp[k].size;\n        } else clean++;\n        if (nc && gmem_buf) copy_buffer(cb, gmem_buf, e->buf, (uint32_t)nc, cp);")
replace("runtime/nvn/vulkan/exec.c", "        e->gen = g;\n    }\n    vc_npend = 0;\n}", "        e->gen = g;\n    }\n    atomic_fetch_add_explicit(&m55_vc_clean, clean, memory_order_relaxed);\n    atomic_fetch_add_explicit(&m55_vc_dirty, dirty, memory_order_relaxed);\n    atomic_fetch_add_explicit(&m55_vc_bytes, bytes, memory_order_relaxed);\n    atomic_fetch_add_explicit(&m55_vc_full, full, memory_order_relaxed);\n    vc_npend = 0;\n}")
replace("runtime/nvn/vulkan/exec.c", "    int compiles = atomic_exchange(&stat_compiles, 0);", "    LOG(\"[M55 V4] writeback wait %llu forced-submit %llu alternate-slot %llu; submits present %llu with-upload %llu; vertex clean %llu dirty %llu copied %.1f MiB full %llu\\n\",\n        (unsigned long long)atomic_exchange_explicit(&m55_wb_wait, 0, memory_order_relaxed),\n        (unsigned long long)atomic_exchange_explicit(&m55_wb_submit, 0, memory_order_relaxed),\n        (unsigned long long)atomic_exchange_explicit(&m55_wb_alt, 0, memory_order_relaxed),\n        (unsigned long long)atomic_exchange_explicit(&m55_submit_present, 0, memory_order_relaxed),\n        (unsigned long long)atomic_exchange_explicit(&m55_submit_upload, 0, memory_order_relaxed),\n        (unsigned long long)atomic_exchange_explicit(&m55_vc_clean, 0, memory_order_relaxed),\n        (unsigned long long)atomic_exchange_explicit(&m55_vc_dirty, 0, memory_order_relaxed),\n        atomic_exchange_explicit(&m55_vc_bytes, 0, memory_order_relaxed) / 1048576.0,\n        (unsigned long long)atomic_exchange_explicit(&m55_vc_full, 0, memory_order_relaxed));\n    int compiles = atomic_exchange(&stat_compiles, 0);")
replace("runtime/nvn/vulkan/device.c", "OPT_DEMOTE, OPT_TERM, OPT_N };", "OPT_DEMOTE, OPT_TERM, OPT_B8, OPT_N };")
replace("runtime/nvn/vulkan/device.c", "                                               \"not needed below 1.3\"};", "                                               \"not needed below 1.3\", \"8-bit storage disabled\"};")
replace("runtime/nvn/vulkan/device.c", "{VK_KHR_8BIT_STORAGE_EXTENSION_NAME, VK_API_VERSION_1_2},", "{VK_KHR_8BIT_STORAGE_EXTENSION_NAME, VK_API_VERSION_1_2, OPT_B8},")
replace("runtime/nvn/vulkan/device.c", "        h12.pNext = NULL;\n        void *q =", "        h12.pNext = NULL;\n        // M55 V5: don't query extension-specific structures when the Vulkan 1.1 driver lacks the extension.\n        if (g_vk.api < VK_API_VERSION_1_2 && !cg[OPT_B8]) q_sbl.pNext = &q_i8;\n        void *q =")
replace("runtime/nvn/vulkan/device.c", "        e_tl.pNext = x;\n        void *head = &e_b16;", "        e_tl.pNext = x;\n        // M55 V5: mirror the query chain in device creation; never request an unsupported 8-bit extension.\n        if (g_vk.api < VK_API_VERSION_1_2 && !cg[OPT_B8]) {\n            e_sbl.pNext = &e_i8;\n            LOG(\"[M55 V5] Vulkan 1.1 compatibility: 8-bit storage extension absent; using existing non-8-bit storage path\\n\");\n        }\n        void *head = &e_b16;")
replace("runtime/nvn/vulkan/exec.c", "static bool sync_shaders(void) {\n    static _Atomic int v = -1;\n    int cached = atomic_load_explicit(&v, memory_order_relaxed);\n    if (cached < 0) {\n        cached = getenv(\"LARECOMP_SYNC_SHADERS\") != NULL ? 1 : 0;\n        atomic_store_explicit(&v, cached, memory_order_relaxed);\n    }\n    return cached != 0;\n}", "// M55 V5.1: isolate first-use shader/pipeline skips on the legacy Qualcomm driver.\nstatic bool m55_legacy_qcom(void) {\n#ifdef __ANDROID__\n    extern bool vk_driver_is_qualcomm(void);\n    return g_vk.phys && g_vk.api == VK_API_VERSION_1_1 && vk_driver_is_qualcomm();\n#else\n    return false;\n#endif\n}\nstatic bool sync_shaders(void) {\n    static _Atomic int v = -1;\n    int cached = atomic_load_explicit(&v, memory_order_relaxed);\n    if (cached < 0) {\n        const char *override = getenv(\"LARECOMP_SYNC_SHADERS\");\n        if (override) cached = 1; // preserve upstream presence-based debug switch\n        else {\n            if (!g_vk.phys) return false; // don't cache before driver selection\n            const char *opt = getenv(\"LARECOMP_M55_NATIVE_SYNC\");\n            cached = m55_legacy_qcom() && (!opt || atoi(opt) != 0);\n        }\n        atomic_store_explicit(&v, cached, memory_order_relaxed);\n        if (cached && m55_legacy_qcom())\n            LOG(\"[M55 V5.1] Qualcomm Vulkan 1.1: synchronous first-use shader and pipeline builds\\n\");\n    }\n    return cached != 0;\n}")
replace("runtime/nvn/vulkan/exec.c", "    return e >= 0 ? e != 0 : __atomic_load_n(&g_settings.pipe_prewarm, __ATOMIC_RELAXED);\n}", "    // Keep background prewarming out of the synchronous legacy-driver experiment.\n    if (m55_legacy_qcom() && sync_shaders()) return false;\n    return e >= 0 ? e != 0 : __atomic_load_n(&g_settings.pipe_prewarm, __ATOMIC_RELAXED);\n}")
PY
python3 "$ROOT/tests/m55_v57_remove_keepalive.py" "$SRC"
python3 "$ROOT/tests/m55_v61_timeline.py" "$SRC"
python3 "$ROOT/tests/m55_v62_compute.py" "$SRC"
git diff --check
git diff > "$DIST/m55-v6.2.patch"
test -s "$DIST/m55-v6.2.patch"
git submodule status --recursive > "$DIST/submodules.txt"
printf '%s\n' "$UPSTREAM" > "$DIST/upstream-commit.txt"
# Preserve upstream source and licenses, including LSFG and submodules.
# No game assets, user data, or proprietary Lossless.dll are fetched.
tar --exclude-vcs -czf "$DIST/BOTWRecomp-M55-V6.2-source.tar.gz" -C "$SRC" .
bash android/deps/build_deps.sh
bash android/deps/build_ffmpeg.sh
bash android/deps/build_gen_deps.sh
cd android/botwrecompandroid
# Retry transient repository errors only; do not hide real compiler failures.
gradle_log="$DIST/gradle-build.log"
for attempt in 1 2 3; do
    echo "Gradle build attempt $attempt/3"
    if bash gradlew --no-daemon --max-workers=2 :app:assembleRelease 2>&1 | tee "$gradle_log"; then
        break
    fi
    if [ "$attempt" -eq 3 ] || ! grep -Eqi 'status code (429|502|503|504)|Too Many Requests|Read timed out|Connection reset' "$gradle_log"; then
        exit 1
    fi
    delay=$((30 * attempt))
    echo "Transient dependency/network failure; retry in ${delay}s"
    sleep "$delay"
done
APK=app/build/outputs/apk/release/app-release.apk
test -s "$APK"
cp "$APK" "$DIST/BOTWRecomp-M55.apk"
BT="$ANDROID_HOME/build-tools/36.0.0"
"$BT/apksigner" verify --verbose "$DIST/BOTWRecomp-M55.apk"
"$BT/aapt" dump badging "$DIST/BOTWRecomp-M55.apk" | tee "$DIST/apk-badging.txt"
grep -F "package: name='com.botwrecomp.android.m55.v2' versionCode='77'" "$DIST/apk-badging.txt"
python3 - "$DIST/BOTWRecomp-M55.apk" <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    for lib in ("libmain.so", "libSDL3.so", "libshaderc_shared.so", "libzig.so", "libpymain.so", "libavcodec.so"):
        assert "lib/arm64-v8a/" + lib in z.namelist(), lib
PY
(cd "$DIST" && sha256sum BOTWRecomp-M55.apk > SHA256SUMS)
