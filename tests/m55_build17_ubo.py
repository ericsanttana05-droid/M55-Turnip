#!/usr/bin/env python3
"""FD644-only shortcut for single UBO writes, preserving the existing encoder."""
from pathlib import Path
import sys
import subprocess
import tempfile
p = Path(sys.argv[1]) / "src/freedreno/vulkan/tu_descriptor_set.cc"
s = p.read_text()
for before, after in [["#include \"tu_descriptor_set.h\"","#include \"tu_descriptor_set.h\"\n#include <cstdlib>\n#include <cstring>"],["template <chip CHIP>\nvoid\ntu_update_descriptor_sets(","// FD644: direct path for the common single uniform-buffer update.\n// No new descriptor representation, cache coherency rule or shader lowering.\nstatic inline bool\nm55_single_ubo(bool enabled, VkDescriptorType type, uint32_t count)\n{\n   return enabled && count == 1 &&\n          (type == VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER ||\n           type == VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC);\n}\n\ntemplate <chip CHIP>\nvoid\ntu_update_descriptor_sets("],["   uint32_t i, j;\n   for (i = 0; i < descriptorWriteCount; i++) {","   static const bool m55_switch = [] {\n      const char *e = std::getenv(\"M55_TURNIP_UBO_FAST\");\n      return !e || std::strcmp(e, \"0\") != 0;\n   }();\n   const bool m55_enabled = m55_switch &&\n      device->physical_device->dev_id.chip_id == 0x06060201 &&\n      std::strcmp(device->physical_device->instance->knl->name, \"kgsl\") == 0;\n   uint32_t i, j;\n   for (i = 0; i < descriptorWriteCount; i++) {"],["      const VkWriteDescriptorSetAccelerationStructureKHR *accel_structs = NULL;\n\n      /* for immutable samplers with push descriptors: */","      // Single UBO descriptors have no immutable sampler or pNext payload.\n      // Exactly the generic loop's destination and encoder, including null UBOs.\n      if (m55_single_ubo(m55_enabled, writeset->descriptorType,\n                         writeset->descriptorCount)) {\n         ptr += binding_layout->size / 4 * writeset->dstArrayElement;\n         write_ubo_descriptor(ptr, writeset->pBufferInfo);\n         continue;\n      }\n\n      const VkWriteDescriptorSetAccelerationStructureKHR *accel_structs = NULL;\n\n      /* for immutable samplers with push descriptors: */"]]:
    if s.count(before) != 1:
        raise RuntimeError("Unexpected pinned Mesa anchor: " + before)
    s = s.replace(before, after)
helper = "// FD644: direct path for the common single uniform-buffer update.\n// No new descriptor representation, cache coherency rule or shader lowering.\nstatic inline bool\nm55_single_ubo(bool enabled, VkDescriptorType type, uint32_t count)\n{\n   return enabled && count == 1 &&\n          (type == VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER ||\n           type == VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC);\n}\n"
assert helper in s
assert 'write_ubo_descriptor(ptr, writeset->pBufferInfo + j);' in s
assert 'write_ubo_descriptor(ptr, writeset->pBufferInfo);' in s
assert 'ptr += binding_layout->dynamic_offset_offset / 4;' in s
test = r"""
#include <cstdint>
#include <cassert>
enum VkDescriptorType {VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC,
VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, VK_DESCRIPTOR_TYPE_INLINE_UNIFORM_BLOCK};
""" + helper + r"""
int main() {
    assert(m55_single_ubo(true,VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER,1));
    assert(m55_single_ubo(true,VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC,1));
    assert(!m55_single_ubo(false,VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER,1));
    assert(!m55_single_ubo(true,VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER,0));
    assert(!m55_single_ubo(true,VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER,2));
    assert(!m55_single_ubo(true,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1));
    assert(!m55_single_ubo(true,VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,1));
    assert(!m55_single_ubo(true,VK_DESCRIPTOR_TYPE_INLINE_UNIFORM_BLOCK,1));
}
"""
with tempfile.TemporaryDirectory() as td:
    c = Path(td)/"test.cc"; exe = Path(td)/"test"
    c.write_text(test)
    subprocess.run(["c++","-std=c++17","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
print("PASS: single UBO selection; generic path and exact destination/encoder preserved")
