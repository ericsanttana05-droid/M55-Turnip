#!/usr/bin/env python3
"""B24: bounded slow compute diagnostics; no compiler or cache policy changes."""
import difflib
from pathlib import Path
import sys

root = Path(sys.argv[1])
diff = []
def edit(rel, start, end, edits, headers):
    p = root / rel
    old = p.read_text()
    a = old.index(start)
    b = old.index(end, a+len(start))
    body = old[a:b]
    for x,y in edits:
        if body.count(x) != 1:
            raise RuntimeError("Unexpected B24 anchor in "+rel+": "+x)
        body = body.replace(x,y,1)
    new = old[:a]+body+old[b:]
    for h in headers:
        anchor = '#include "'+h+'"\n'
        if anchor not in new:
            first = new.index('#include "')
            new = new[:first]+anchor+new[first:]
    diff.extend(difflib.unified_diff(old.splitlines(True),new.splitlines(True),
                                    fromfile="a/"+rel,tofile="b/"+rel))
    p.write_text(new)

edit("src/freedreno/vulkan/tu_pipeline.cc",
     "tu_compute_pipeline_create(VkDevice device,",
     "tu_CreateComputePipelines(VkDevice device,", [
     ("   int64_t pipeline_start = os_time_get_nano();",
      """   int64_t pipeline_start = os_time_get_nano();
   const bool m55_trace = dev->physical_device->dev_id.chip_id == 0x6060201ull;
   int64_t m55_lookup = 0, m55_spirv = 0, m55_lower = 0, m55_create = 0, m55_insert = 0;
   int64_t m55_t = 0;
   bool m55_shader_hit = false;"""),
     ("   if (!executable_info) {\n      shader =",
      "   if (m55_trace) m55_t = os_time_get_nano();\n   if (!executable_info) {\n      shader ="),
     ("   if (application_cache_hit && cache != dev->mem_cache) {",
      """   if (m55_trace) {
      m55_lookup = os_time_get_nano() - m55_t;
      m55_shader_hit = shader != NULL;
   }
   if (application_cache_hit && cache != dev->mem_cache) {"""),
     ("      nir_shader *nir = tu_spirv_to_nir(dev, pipeline_mem_ctx, flags,\n                                        stage_info, &key, MESA_SHADER_COMPUTE);",
      """      if (m55_trace) m55_t = os_time_get_nano();
      nir_shader *nir = tu_spirv_to_nir(dev, pipeline_mem_ctx, flags,
                                        stage_info, &key, MESA_SHADER_COMPUTE);
      if (m55_trace) m55_spirv = os_time_get_nano() - m55_t;"""),
     ("      tu_lower_nir(dev, nir, &key, &ir3_key, &info);\n      result = tu_shader_create",
      """      if (m55_trace) m55_t = os_time_get_nano();
      tu_lower_nir(dev, nir, &key, &ir3_key, &info);
      if (m55_trace) {
         m55_lower = os_time_get_nano() - m55_t;
         m55_t = os_time_get_nano();
      }
      result = tu_shader_create"""),
     ("      if (!shader) {\n         goto fail;\n      }\n\n      shader = tu_pipeline_cache_insert(cache, shader);",
      """      if (m55_trace) m55_create = os_time_get_nano() - m55_t;
      if (!shader) {
         goto fail;
      }

      if (m55_trace) m55_t = os_time_get_nano();
      shader = tu_pipeline_cache_insert(cache, shader);
      if (m55_trace) m55_insert = os_time_get_nano() - m55_t;"""),
     ("   *pPipeline = tu_pipeline_to_handle(&pipeline->base);\n\n   return VK_SUCCESS;",
      """   *pPipeline = tu_pipeline_to_handle(&pipeline->base);

   if (m55_trace) {
      const int64_t total = os_time_get_nano() - pipeline_start;
      if (total >= 100000000) {
         mesa_logi("[M55 B24 COMPUTE] key=%02x%02x%02x%02x total_us=%lld lookup_us=%lld spirv_us=%lld lower_us=%lld create_us=%lld insert_us=%lld shader_hit=%u app_hit=%u explicit_cache=%u capture=%u instrs=%u max_reg=%d max_half_reg=%d",
                   (unsigned)pipeline_blake3[0], (unsigned)pipeline_blake3[1],
                   (unsigned)pipeline_blake3[2], (unsigned)pipeline_blake3[3],
                   (long long)(total/1000), (long long)(m55_lookup/1000),
                   (long long)(m55_spirv/1000), (long long)(m55_lower/1000),
                   (long long)(m55_create/1000), (long long)(m55_insert/1000),
                   (unsigned)m55_shader_hit, (unsigned)application_cache_hit,
                   (unsigned)(cache != dev->mem_cache), (unsigned)executable_info,
                   (unsigned)v->info.instrs_count, (int)v->info.max_reg,
                   (int)v->info.max_half_reg);
      }
   }
   return VK_SUCCESS;""")
     ], ["util/log.h","util/os_time.h"])

edit("src/freedreno/vulkan/tu_shader.cc",
     "tu_shader_create(struct tu_device *dev,",
     "tu_compile_shaders(struct tu_device *device,", [
     ("   struct tu_shader *shader = tu_shader_init(dev, key_data, key_size);",
      """   const bool m55_trace = dev->physical_device->dev_id.chip_id == 0x6060201ull &&
                          nir->info.stage == MESA_SHADER_COMPUTE;
   const int64_t m55_begin = m55_trace ? os_time_get_nano() : 0;
   int64_t m55_final = 0, m55_from = 0, m55_variant = 0, m55_safe = 0;
   struct tu_shader *shader = tu_shader_init(dev, key_data, key_size);"""),
     ("   ir3_finalize_nir(dev->compiler, &nir_options, nir);",
      """   const int64_t m55_finalize_start = m55_trace ? os_time_get_nano() : 0;
   ir3_finalize_nir(dev->compiler, &nir_options, nir);
   if (m55_trace) m55_final = os_time_get_nano() - m55_finalize_start;"""),
     ("   struct ir3_shader *ir3_shader =\n      ir3_shader_from_nir(dev->compiler, nir, &options);\n\n   shader->variant =\n      ir3_shader_create_variant(ir3_shader, ir3_key, executable_info);",
      """   int64_t m55_t = m55_trace ? os_time_get_nano() : 0;
   struct ir3_shader *ir3_shader =
      ir3_shader_from_nir(dev->compiler, nir, &options);

   if (m55_trace) {
      m55_from = os_time_get_nano() - m55_t;
      m55_t = os_time_get_nano();
   }
   shader->variant =
      ir3_shader_create_variant(ir3_shader, ir3_key, executable_info);
   if (m55_trace) m55_variant = os_time_get_nano() - m55_t;"""),
     ("      shader->safe_const_variant =\n         ir3_shader_create_variant(ir3_shader, &safe_constlen_key,\n                                   executable_info);",
      """      if (m55_trace) m55_t = os_time_get_nano();
      shader->safe_const_variant =
         ir3_shader_create_variant(ir3_shader, &safe_constlen_key,
                                   executable_info);
      if (m55_trace) m55_safe = os_time_get_nano() - m55_t;"""),
     ("   ir3_shader_destroy(ir3_shader);\n\n   shader->view_mask",
      """   ir3_shader_destroy(ir3_shader);
   if (m55_trace) {
      const int64_t total = os_time_get_nano() - m55_begin;
      if (total >= 100000000 && key_data && key_size >= 4) {
         const uint8_t *id = static_cast<const uint8_t *>(key_data);
         mesa_logi("[M55 B24 IR3] key=%02x%02x%02x%02x total_us=%lld finalize_us=%lld from_nir_us=%lld variant_us=%lld safe_variant_us=%lld",
                   (unsigned)id[0], (unsigned)id[1], (unsigned)id[2], (unsigned)id[3],
                   (long long)(total/1000), (long long)(m55_final/1000),
                   (long long)(m55_from/1000), (long long)(m55_variant/1000),
                   (long long)(m55_safe/1000));
      }
   }

   shader->view_mask""")
     ], ["util/log.h","util/os_time.h"])
assert diff
(root/"m55-b24-trace.patch").write_text("".join(diff))
print("PASS: B24 exact anchors; compute phase instrumentation, no shader/cache policy changes")
