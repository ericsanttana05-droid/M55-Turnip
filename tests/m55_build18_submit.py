#!/usr/bin/env python3
"""FD644 KGSL: small command list inline storage with Mesa's existing grow/fini implementation."""
from pathlib import Path
import subprocess
import tempfile
import sys
root = Path(sys.argv[1])
p = root / "src/freedreno/vulkan/tu_knl_kgsl.cc"
s = p.read_text()
for before, after in [["#include <stdint.h>","#include <stdint.h>\n#include <stddef.h>\n#include <stdlib.h>\n#include <string.h>"],["struct tu_kgsl_queue_submit {\n   struct util_dynarray commands;\n   struct util_dynarray ranges;\n   struct util_dynarray bind_cmds;\n   struct tu_sparse_vma *cur_vma;\n   unsigned cur_vma_range_start;\n};\n\nstatic void *\nkgsl_submit_create(struct tu_device *device)\n{\n   return vk_zalloc(&device->vk.alloc, sizeof(struct tu_kgsl_queue_submit), 8,\n                    VK_SYSTEM_ALLOCATION_SCOPE_DEVICE);\n}","struct tu_kgsl_queue_submit {\n   struct util_dynarray commands;\n   struct util_dynarray ranges;\n   struct util_dynarray bind_cmds;\n   struct tu_sparse_vma *cur_vma;\n   unsigned cur_vma_range_start;\n};\n\n/* An opaque submit owns these entries for exactly as long as its commands\n * dynarray. Mesa's existing inline-storage sentinel promotes to malloc on\n * growth and prevents freeing inline storage on fini. No kernel ABI change.\n */\nstruct m55_kgsl_inline_submit {\n   struct tu_kgsl_queue_submit base;\n   struct kgsl_command_object entries[8];\n};\nstatic_assert(offsetof(struct m55_kgsl_inline_submit, base) == 0);\nstatic_assert(alignof(struct m55_kgsl_inline_submit) <= 8);\n\nstatic void *\nkgsl_submit_create(struct tu_device *device)\n{\n   static const bool m55_inline = [] {\n      const char *e = getenv(\"M55_TURNIP_INLINE_SUBMIT\");\n      return !e || strcmp(e, \"0\") != 0;\n   }();\n   if (m55_inline && device->physical_device->dev_id.chip_id == 0x06060201) {\n      auto *s = static_cast<struct m55_kgsl_inline_submit *>(\n         vk_zalloc(&device->vk.alloc, sizeof(struct m55_kgsl_inline_submit), 8,\n                   VK_SYSTEM_ALLOCATION_SCOPE_DEVICE));\n      if (!s)\n         return NULL;\n      util_dynarray_init_from_stack(&s->base.commands, s->entries, sizeof(s->entries));\n      return &s->base;\n   }\n   return vk_zalloc(&device->vk.alloc, sizeof(struct tu_kgsl_queue_submit), 8,\n                    VK_SYSTEM_ALLOCATION_SCOPE_DEVICE);\n}"]]:
    if s.count(before) != 1:
        raise RuntimeError("Unexpected Mesa anchor: " + before)
    s = s.replace(before, after)
assert 'util_dynarray_fini(&submit->commands);' in s
assert 'vk_free(&device->vk.alloc, submit);' in s
assert 'util_dynarray_grow(&submit->commands, struct kgsl_command_object,' in s
assert '.cmdlist = reinterpret_cast<uintptr_t>(submit->commands.data)' in s
# Extract the actual Mesa dynarray functions (not a simulation of the storage lifecycle).
h = (root / "src/util/u_dynarray.h").read_text()
impl = (root / "src/util/u_dynarray.c").read_text()
start = h.index("struct util_dynarray\n{")
end = h.index("static inline void *\nutil_dynarray_grow_bytes_zero", start)
part = h[start:end]
# The extracted code references ralloc only for other ownership modes. Stub those unused paths to abort.
test = r"""
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <limits.h>
#define MUST_CHECK
#define ATTRIBUTE_NOINLINE
#define MAX3(a,b,c) ((a)>(b)?((a)>(c)?(a):(c)):((b)>(c)?(b):(c)))
#define unlikely(x) (x)
#define likely(x) (x)
static unsigned util_dynarray_is_data_stack_allocated;
static void ralloc_free(void *p) { (void)p; abort(); }
static void *reralloc_size(void *ctx, void *p, size_t n) { (void)ctx; (void)p; (void)n; abort(); }
""" + part + impl[impl.index("void *\nutil_dynarray_grow_bytes_slow"):]+r"""
struct entry { uint64_t address, size; uint32_t flags,id; };
int main(void) {
    struct { struct util_dynarray a; struct entry entries[8]; } s;
    util_dynarray_init_from_stack(&s.a, s.entries, sizeof s.entries);
    assert(s.a.size == 0 && s.a.data == s.entries);
    struct entry *p = util_dynarray_grow_bytes(&s.a, 8, sizeof(struct entry));
    assert(p == s.entries);
    for (unsigned i=0;i<8;i++) p[i] = (struct entry){i+100, i+1, 1, i};
    struct entry *q = util_dynarray_grow_bytes(&s.a, 1, sizeof(struct entry));
    assert(q && s.a.data != s.entries && s.a.mem_ctx == NULL);
    p = s.a.data;
    for (unsigned i=0;i<8;i++) assert(p[i].address==i+100 && p[i].id==i);
    assert(q == p+8);
    util_dynarray_fini(&s.a);
    util_dynarray_init_from_stack(&s.a, s.entries, sizeof s.entries);
    assert(util_dynarray_grow_bytes(&s.a, 1, sizeof(struct entry)) == s.entries);
    util_dynarray_fini(&s.a); /* must not free embedded storage */
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c = Path(td)/"test.c"; exe = Path(td)/"test"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
print("PASS: original Mesa inline dynarray lifecycle, growth preserves all command entries")
