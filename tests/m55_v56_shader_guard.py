#!/usr/bin/env python3
"""Apply bounded storage access emission and test representative generated GLSL."""
import argparse
import pathlib
import subprocess
import tempfile

BEGIN = "            sp(&c->body, \"      uint fw = ok ? gfind(uint(ga)) : 0xFFFFFFFFu;\\n\");"
END = "        } else if (c->glsl) {  // gmem_.w[]: 32-bit words; sub-word accesses within the containing word"
HELPER_ANCHOR = "    }\n    if (c->uses_rscale) {  // (vertex shaders too: texel fetches from scaled targets)"
BODY = "            if (maxwell_no_int64 && maxwell_gmem_map_all) {\n                // V5.6: the fallback descriptor can be only 4 KiB, not the virtual heap.\n                if (!store) {\n                    if (size < 4) {\n                        if (d != RZ) {\n                            char guarded[160];\n                            snprintf(guarded, sizeof guarded, gl_small[size], \"m55_read(ga, ok, 0u)\");\n                            c->reg_used[d] = 1;\n                            sp(&c->body, \"      r%d = %s;\\n\", d, guarded);\n                        }\n                    } else {\n                        for (int k = 0; k < nw; k++)\n                            if (d != RZ && d + k < RZ) {\n                                c->reg_used[d + k] = 1;\n                                sp(&c->body, \"      r%d = m55_read(ga, ok, %du);\\n\", d + k, k);\n                            }\n                    }\n                } else {\n                    c->uses_gmem_store = true;\n                    c->info->uses_gmem_store = true;\n                    if (size < 4) {\n                        uint32_t m = size < 2 ? 0xFFu : 0xFFFFu;\n                        sp(&c->body, \"      m55_store_small(ga, ok, 0x%xu, uint(ga & %uu) * 8u, %s);\\n\",\n                           m, size < 2 ? 3u : 2u, R(d));\n                    } else {\n                        for (int k = 0; k < nw; k++)\n                            sp(&c->body, \"      m55_store(ga, ok, %du, %s);\\n\", k, R(d == RZ ? RZ : d + k));\n                    }\n                }\n            } else {\n"
HELPER = "        if (maxwell_no_int64 && maxwell_gmem_map_all) {\n            if (maxwell_gmem_size < 0x100000000ull)\n                sp(&s, \"bool m55_heap_ok(uint a) { return a < 0x%08xu; }\\n\", (uint32_t)maxwell_gmem_size);\n            else sp(&s, \"bool m55_heap_ok(uint a) { return true; }\\n\");\n            sp(&s, \"%s\", \"bool m55_word_ok(uint ga, bool ok, uint k) {\\n    uint a = ga + k * 4u;\\n    return ok && a >= ga && m55_heap_ok(a);\\n}\\nuint m55_read(uint ga, bool ok, uint k) {\\n    if (!m55_word_ok(ga, ok, k)) return 0u;\\n    uint a = ga + k * 4u;\\n    uint fw = gfind(a);\\n    if (fw != 0xFFFFFFFFu) {\\n        if (fw < uint(gfast_.w.length())) return gfast_.w[fw];\\n        return 0u;\\n    }\\n\");\n            if (GMISS_ON(stage)) sp(&s, \"%s\", \"    return gmiss(a);\\n}\\n\");\n            else sp(&s, \"%s\", \"    uint wi = a >> 2;\\n    if (wi < uint(gmem_.w.length())) return gmem_.w[wi];\\n    return 0u;\\n}\\n\");\n            if (c->uses_gmem_store) sp(&s, \"%s\", \"void m55_store(uint ga, bool ok, uint k, uint v) {\\n    if (!m55_word_ok(ga, ok, k)) return;\\n    uint a = ga + k * 4u;\\n    uint fw = gfind(a);\\n    if (fw != 0xFFFFFFFFu) {\\n        if (fw < uint(gfast_.w.length())) gfast_.w[fw] = v;\\n    } else {\\n        uint wi = a >> 2;\\n        if (wi < uint(gmem_.w.length())) gmem_.w[wi] = v;\\n    }\\n}\\nvoid m55_store_small(uint ga, bool ok, uint mask, uint sh, uint value) {\\n    if (!m55_word_ok(ga, ok, 0u)) return;\\n    uint fw = gfind(ga);\\n    uint m = mask << sh;\\n    uint v = (value & mask) << sh;\\n    if (fw != 0xFFFFFFFFu) {\\n        if (fw < uint(gfast_.w.length())) {\\n            atomicAnd(gfast_.w[fw], ~m);\\n            atomicOr(gfast_.w[fw], v);\\n        }\\n    } else {\\n        uint wi = ga >> 2;\\n        if (wi < uint(gmem_.w.length())) {\\n            atomicAnd(gmem_.w[wi], ~m);\\n            atomicOr(gmem_.w[wi], v);\\n        }\\n    }\\n}\\n\");\n        }\n"
COMMON = "bool m55_word_ok(uint ga, bool ok, uint k) {\n    uint a = ga + k * 4u;\n    return ok && a >= ga && m55_heap_ok(a);\n}\n"
READ_START = "uint m55_read(uint ga, bool ok, uint k) {\n    if (!m55_word_ok(ga, ok, k)) return 0u;\n    uint a = ga + k * 4u;\n    uint fw = gfind(a);\n    if (fw != 0xFFFFFFFFu) {\n        if (fw < uint(gfast_.w.length())) return gfast_.w[fw];\n        return 0u;\n    }\n"
READ_MISS = "    return gmiss(a);\n}\n"
READ_FALLBACK = "    uint wi = a >> 2;\n    if (wi < uint(gmem_.w.length())) return gmem_.w[wi];\n    return 0u;\n}\n"
STORE = "void m55_store(uint ga, bool ok, uint k, uint v) {\n    if (!m55_word_ok(ga, ok, k)) return;\n    uint a = ga + k * 4u;\n    uint fw = gfind(a);\n    if (fw != 0xFFFFFFFFu) {\n        if (fw < uint(gfast_.w.length())) gfast_.w[fw] = v;\n    } else {\n        uint wi = a >> 2;\n        if (wi < uint(gmem_.w.length())) gmem_.w[wi] = v;\n    }\n}\nvoid m55_store_small(uint ga, bool ok, uint mask, uint sh, uint value) {\n    if (!m55_word_ok(ga, ok, 0u)) return;\n    uint fw = gfind(ga);\n    uint m = mask << sh;\n    uint v = (value & mask) << sh;\n    if (fw != 0xFFFFFFFFu) {\n        if (fw < uint(gfast_.w.length())) {\n            atomicAnd(gfast_.w[fw], ~m);\n            atomicOr(gfast_.w[fw], v);\n        }\n    } else {\n        uint wi = ga >> 2;\n        if (wi < uint(gmem_.w.length())) {\n            atomicAnd(gmem_.w[wi], ~m);\n            atomicOr(gmem_.w[wi], v);\n        }\n    }\n}\n"

def replace_once(s, before, after):
    if s.count(before) != 1:
        raise RuntimeError("Unexpected upstream anchor: " + before)
    return s.replace(before, after)

def apply(root):
    p = root / "runtime/nvn/maxwell/translate.c"
    m = root / "runtime/nvn/vulkan/shader_meta_cache.h"
    s = p.read_text()
    s = replace_once(s, BEGIN, BODY + BEGIN)
    s = replace_once(s, END, "            }\n" + END)
    s = replace_once(s, HELPER_ANCHOR, HELPER + HELPER_ANCHOR)
    cache = replace_once(m.read_text(), "#define MW_META_VERSION 3u", "#define MW_META_VERSION 4u")
    p.write_text(s)
    m.write_text(cache)
    print("[M55 V5.6] bounded mapped 32-bit shader global storage; metadata epoch 4")

def test(root):
    # Compile the exact GLSL helper strings emitted by the patch in all read/write and miss-log variants.
    # Full game translation, descriptor bindings and execution still require device validation.
    source = (root / "runtime/nvn/maxwell/translate.c").read_text()
    assert HELPER in source and BODY in source
    assert "#define MW_META_VERSION 4u" in (root / "runtime/nvn/vulkan/shader_meta_cache.h").read_text()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        for writable in (False, True):
            for miss in (False, True):
                ro = "" if writable else "readonly "
                glsl = "#version 450\nlayout(local_size_x=1) in;\n"
                glsl += "layout(set=0,binding=0,std430) " + ro + "buffer Fast { uint w[]; } gfast_;\n"
                glsl += "layout(set=0,binding=1,std430) " + ro + "buffer Mem { uint w[]; } gmem_;\n"
                glsl += "layout(set=0,binding=2,std430) buffer Result { uint v; } result_;\n"
                glsl += "uint gfind(uint a) { return a < 16u ? a >> 2 : 0xFFFFFFFFu; }\n"
                glsl += "bool m55_heap_ok(uint a) { return a < 0xd0000000u; }\n"
                if miss:
                    glsl += "uint gmiss(uint a) { return 0u; }\n"
                glsl += COMMON + READ_START + (READ_MISS if miss else READ_FALLBACK)
                if writable:
                    glsl += STORE
                glsl += "void main() { uint a = gl_GlobalInvocationID.x; result_.v = m55_read(a, true, 3u);"
                if writable:
                    glsl += "m55_store(a, true, 1u, result_.v); m55_store_small(a, true, 255u, 0u, result_.v);"
                glsl += "}\n"
                path = tmp / "guard.comp"
                spv = tmp / "guard.spv"
                path.write_text(glsl)
                subprocess.run(["glslangValidator", "-V", "--target-env", "vulkan1.1", "-o", str(spv), str(path)], check=True)
                subprocess.run(["spirv-val", "--target-env", "vulkan1.1", str(spv)], check=True)
    print("PASS: four bounded shader helper GLSL/SPIR-V variants (not a GPU execution test)")

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=pathlib.Path)
    p.add_argument("--test", action="store_true")
    a = p.parse_args()
    (test if a.test else apply)(a.root)
