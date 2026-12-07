#!/usr/bin/env python3
"""B27: FD644 KGSL inline storage for transient command descriptors."""
import difflib
from pathlib import Path
import sys

root = Path(sys.argv[1])
# Verify the upstream small-buffer ownership contract before using it.
dyn = (root/"src/util/u_dynarray.h").read_text()
for anchor in (
    "util_dynarray_init_from_stack(struct util_dynarray *buf, void *data, unsigned capacity)",
    "buf->mem_ctx = &util_dynarray_is_data_stack_allocated;",
    "if (buf->mem_ctx == &util_dynarray_is_data_stack_allocated) {\n      } else if (buf->mem_ctx)",
    "data = malloc(capacity);\n         if (data) {\n            memcpy(data, buf->data, buf->size);\n            buf->mem_ctx = NULL;",
):
    assert dyn.count(anchor) == 1, "Unexpected dynarray ownership contract: "+anchor
slow = (root/"src/util/u_dynarray.c").read_text()
assert "util_dynarray_ensure_cap(buf, newsize)" in slow
assert "buf->size = newsize;" in slow
rel = "src/freedreno/vulkan/tu_knl_kgsl.cc"
p = root/rel
old = p.read_text()
anchor = """static void *
kgsl_submit_create(struct tu_device *device)
{
   return vk_zalloc(&device->vk.alloc, sizeof(struct tu_kgsl_queue_submit), 8,
                    VK_SYSTEM_ALLOCATION_SCOPE_DEVICE);
}"""
new = """/* The descriptor storage belongs to this submission, not the GPU.
 * KGSL copies the userspace descriptor list during the ioctl; the existing
 * path already frees it in kgsl_submit_finish.  The dynarray borrowed-buffer
 * mode skips freeing inline storage and promotes to malloc on overflow.
 */
struct tu_kgsl_queue_submit_inline {
   struct tu_kgsl_queue_submit base;
   struct kgsl_command_object inline_commands[16];
};
static_assert(offsetof(struct tu_kgsl_queue_submit_inline, base) == 0);
static_assert(alignof(struct tu_kgsl_queue_submit_inline) <= 8);
static_assert(sizeof(struct kgsl_command_object) == 32);

static void *
kgsl_submit_create(struct tu_device *device)
{
   if (device->physical_device->dev_id.chip_id == 0x6060201ull) {
      auto *storage = static_cast<struct tu_kgsl_queue_submit_inline *>(
         vk_zalloc(&device->vk.alloc, sizeof(struct tu_kgsl_queue_submit_inline), 8,
                   VK_SYSTEM_ALLOCATION_SCOPE_DEVICE));
      if (storage) {
         util_dynarray_init_from_stack(&storage->base.commands,
                                       storage->inline_commands,
                                       sizeof(storage->inline_commands));
         return &storage->base;
      }
      // If the larger allocation fails, keep the original small allocation.
   }
   return vk_zalloc(&device->vk.alloc, sizeof(struct tu_kgsl_queue_submit), 8,
                    VK_SYSTEM_ALLOCATION_SCOPE_DEVICE);
}"""
assert old.count(anchor)==1, "Unexpected KGSL creation anchor"
for required in (
    "util_dynarray_fini(&submit->commands);",
    "vk_free(&device->vk.alloc, submit);",
    "util_dynarray_grow(&submit->commands, struct kgsl_command_object,",
    ".cmdlist = reinterpret_cast<uintptr_t>(submit->commands.data),",
):
    assert old.count(required)==1, "Unexpected KGSL lifetime anchor: "+required
s=old.replace(anchor,new,1)
# Explicit declaration for offsetof if not already included.
if "#include <stddef.h>" not in s:
    i=s.index("#include ")
    s=s[:i]+"#include <stddef.h>\n"+s[i:]
p.write_text(s)
delta="".join(difflib.unified_diff(old.splitlines(True),s.splitlines(True),
                                  fromfile="a/"+rel,tofile="b/"+rel))
assert delta
(root/"m55-b27-kgsl.patch").write_text(delta)
print("PASS: B27 exact KGSL/dynarray lifetime anchors; FD644 inline16, normal overflow/fini, original ioctl and sync paths")
