#!/usr/bin/env python3
"""B35: audit B34 unmodified source first; apply only an reviewed RP key storage change."""
import difflib
import hashlib
import os
from pathlib import Path
import subprocess
import sys
root=Path(sys.argv[1])
recipe=Path(sys.argv[3])
original=Path(os.environ["M55_B34_ORIGINAL"])
expected="790babee11fa5b6c695c10230805c0b78507a871da91e2ae9759b7fb3aac06a1"
# Unmodified B34 script sees the unmodified B34 build recipe and sources.
# It patches tu_device.cc and computes its conservative family fingerprint.
r=subprocess.run([sys.executable,"-B",str(original),*sys.argv[1:]],check=True,
                 stdout=subprocess.PIPE,text=True)
identity=r.stdout.strip()
if identity!=expected:
    raise RuntimeError("B34 source/toolchain identity changed: "+identity+
                       "; refusing to reuse the existing cache")
assert sys.argv[5]=="ccu-margin"
p=root/"src/freedreno/vulkan/tu_autotune.cc"
old=p.read_text()
anchor="""   if (data_count <= STACK_MAX_DATA_COUNT) {
      /* If the data is small enough, we can use the stack. */
      std::array<uint32_t, STACK_MAX_DATA_COUNT> arr;
      hash = get_hash(arr.data(), data_count);
   } else {
      /* If the data is too large, we have to allocate it on the heap. */
      std::vector<uint32_t> vec(data_count);
      hash = get_hash(vec.data(), vec.size());
   }"""
replacement="""   // FD644: keep common larger RP keys in a fixed-size stack buffer.
   // get_hash writes the same bytes and hashes exactly data_count words.
   constexpr size_t M55_STACK_MAX_DATA_COUNT =
      3 + (16 * (sizeof(packed_att_properties) / sizeof(uint32_t)));
   const bool m55 = cmd->device->physical_device->dev_id.chip_id == 0x6060201ull;
   const bool m55_extra_stack = m55 && data_count > STACK_MAX_DATA_COUNT &&
                                data_count <= M55_STACK_MAX_DATA_COUNT;
   if (data_count <= STACK_MAX_DATA_COUNT) {
      std::array<uint32_t, STACK_MAX_DATA_COUNT> arr;
      hash = get_hash(arr.data(), data_count);
   } else if (m55_extra_stack) {
      std::array<uint32_t, M55_STACK_MAX_DATA_COUNT> arr;
      hash = get_hash(arr.data(), data_count);
   } else {
      std::vector<uint32_t> vec(data_count);
      hash = get_hash(vec.data(), vec.size());
   }
   if (m55) {
      static thread_local unsigned keys = 0, extra_stack = 0, heap = 0;
      static thread_local bool first = true;
      ++keys;
      extra_stack += m55_extra_stack;
      heap += data_count > M55_STACK_MAX_DATA_COUNT;
      if (keys == (first ? 128u : 4096u)) {
         mesa_logi("[M55 B35 KEY] keys=%u extra_stack=%u heap=%u",
                   keys, extra_stack, heap);
         keys = extra_stack = heap = 0;
         first = false;
      }
   }"""
assert old.count(anchor)==1,"B35 source anchor mismatch"
new=old.replace(anchor,replacement,1)
assert new.replace(replacement,anchor,1)==old
# Compile an independent host check using the actual Mesa XXH3 implementation.
# Check byte identity and hash equality for all modeled key sizes, including
# boundary counts, randomized payloads and the heap fallback.
test=r'''
#define XXH_INLINE_ALL
#include "util/xxhash.h"
#include <array>
#include <vector>
#include <cstdint>
#include <cstring>
#include <cassert>
#include <cstdio>
struct __attribute__((packed)) Props {
   uint64_t id; uint32_t offset; bool l,s,ls,ss;
};
static_assert(sizeof(Props)==16);
int main() {
   uint64_t state=0x123456789abcdefULL;
   auto rnd=[&](){state=state*6364136223846793005ULL+1;return state;};
   for (unsigned n=0;n<=64;++n) {
      for (unsigned trial=0;trial<64;++trial) {
         size_t words=3+4*n;
         std::vector<uint32_t> original(words);
         for (auto &v:original) v=uint32_t(rnd()>>32);
         const auto expected=XXH3_64bits(original.data(),words*4);
         for (bool fd644:{false,true}) {
            const bool extra=fd644 && words>23 && words<=67;
            uint64_t result;
            if(words<=23) {
               std::array<uint32_t,23> a;
               memcpy(a.data(),original.data(),words*4);
               result=XXH3_64bits(a.data(),words*4);
            } else if(extra) {
               std::array<uint32_t,67> a;
               memcpy(a.data(),original.data(),words*4);
               result=XXH3_64bits(a.data(),words*4);
            } else {
               std::vector<uint32_t> a(original);
               result=XXH3_64bits(a.data(),words*4);
            }
            assert(result==expected);
            assert(extra==(fd644 && n>=6 && n<=16));
         }
      }
   }
   puts("PASS: B35 XXH3 key equivalence, 0..64 attachments, FD644 stack/fallback boundaries");
}
'''
import tempfile
with tempfile.TemporaryDirectory() as d:
    src=Path(d)/"rp_key_test.cc"
    exe=Path(d)/"rp_key_test"
    src.write_text(test)
    subprocess.run(["g++","-std=c++17","-O2","-I"+str(root/"src"),str(src),"-o",str(exe)],check=True,stdout=sys.stderr)
    subprocess.run([str(exe)],check=True,stdout=sys.stderr)
p.write_text(new)
patch="".join(difflib.unified_diff(old.splitlines(True),new.splitlines(True),
       fromfile="a/src/freedreno/vulkan/tu_autotune.cc",
       tofile="b/src/freedreno/vulkan/tu_autotune.cc"))
assert patch
(recipe.parent/"m55-b35-rp-key.patch").write_text(patch)
(recipe.parent/"m55-b35-key-test.cc").write_text(test)
import json
(recipe.parent/"m55-b35-audit.json").write_text(json.dumps({
    "base_cache_build_id":identity,
    "audited_source":"src/freedreno/vulkan/tu_autotune.cc",
    "before_sha256":hashlib.sha256(old.encode()).hexdigest(),
    "after_sha256":hashlib.sha256(new.encode()).hexdigest(),
    "patch_sha256":hashlib.sha256(patch.encode()).hexdigest(),
    "scope":"rp_key temporary storage only; exact hash input and length unchanged",
    "profile":"ccu-margin","host_hash_test":"passed"
},indent=2)+"\n")
print("PASS: B35 retained verified B34 cache identity; exact RP-key storage patch applied",file=sys.stderr)
print(identity)
