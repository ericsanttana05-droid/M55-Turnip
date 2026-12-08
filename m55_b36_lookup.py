#!/usr/bin/env python3
"""B36: exact B35 base, single-lookup renderpass recording and history insertion."""
import difflib,hashlib,json,os,subprocess,sys,tempfile
from pathlib import Path
root=Path(sys.argv[1])
recipe=Path(sys.argv[3])
original=Path(os.environ["M55_B35_ORIGINAL"])
expected="790babee11fa5b6c695c10230805c0b78507a871da91e2ae9759b7fb3aac06a1"
r=subprocess.run([sys.executable,"-B",str(original),*sys.argv[1:]],check=True,
                 stdout=subprocess.PIPE,text=True)
identity=r.stdout.strip()
assert identity==expected
p=root/"src/freedreno/vulkan/tu_autotune.cc"
old=p.read_text()
base=json.loads((recipe.parent/"m55-b35-audit.json").read_text())
assert hashlib.sha256(old.encode()).hexdigest()==base["after_sha256"]
assert base["base_cache_build_id"]==identity
s=old
changes=[]
def replace(a,b):
    global s
    assert s.count(a)==1,"B36 exact source anchor mismatch: "+a
    s=s.replace(a,b,1)
    changes.append((a,b))
replace("""   auto it = this->batch->all_renderpasses.find(key.hash);
   if (it != this->batch->all_renderpasses.end()) {
      key = rp_key(key, it->second);
      if (record_instance)
         it->second++;
   } else {
      if (record_instance)
         this->batch->all_renderpasses[key.hash] = 1;
   }""",
"""   // FD644: combine the lookup and insertion for recording calls only.
   // Read-only lookups must not insert or increment anything.
   if (record_instance &&
       cmd->device->physical_device->dev_id.chip_id == 0x6060201ull) {
      auto result = this->batch->all_renderpasses.try_emplace(key.hash, 1u);
      if (!result.second) {
         key = rp_key(key, result.first->second);
         result.first->second++;
      }
      static thread_local unsigned calls = 0, inserted = 0;
      static thread_local bool first = true;
      ++calls;
      inserted += result.second;
      if (calls == (first ? 128u : 4096u)) {
         mesa_logi("[M55 B36 LOOKUP] calls=%u inserted=%u duplicates=%u",
                   calls, inserted, calls - inserted);
         calls = inserted = 0;
         first = false;
      }
   } else {
      auto it = this->batch->all_renderpasses.find(key.hash);
      if (it != this->batch->all_renderpasses.end()) {
         key = rp_key(key, it->second);
         if (record_instance)
            it->second++;
      } else {
         if (record_instance)
            this->batch->all_renderpasses[key.hash] = 1;
      }
   }""")
replace("""   std::unique_lock lock(rp_mutex);
   auto it = rp_histories->find(key);
   if (it != rp_histories->end())
      return it->second; /* Another thread created the history while we were waiting for the lock. */
   auto history = rp_histories->emplace(std::make_pair(key, key.hash));
   return rp_history_handle(history.first->second);""",
"""   std::unique_lock lock(rp_mutex);
   if (device->physical_device->dev_id.chip_id == 0x6060201ull) {
      // Same exclusive lock and ref acquisition; construct only if absent.
      auto history = rp_histories->try_emplace(key, key.hash);
      return rp_history_handle(history.first->second);
   }
   auto it = rp_histories->find(key);
   if (it != rp_histories->end())
      return it->second; /* Another thread created the history while we were waiting for the lock. */
   auto history = rp_histories->emplace(std::make_pair(key, key.hash));
   return rp_history_handle(history.first->second);""")
restored=s
for a,b in reversed(changes):
    assert restored.count(b)==1
    restored=restored.replace(b,a,1)
assert restored==old
# Host model using the actual Mesa XXH3 salt and a non-movable history type.
# Check observational equality for repeated keys, read-only probes, batch
# resets, counter wrap and concurrent history creation with the same lock.
test=r'''
#define XXH_INLINE_ALL
#include "util/xxhash.h"
#include <unordered_map>
#include <cstdint>
#include <cassert>
#include <cstdio>
#include <mutex>
#include <shared_mutex>
#include <thread>
#include <vector>
#include <atomic>
using Map=std::unordered_map<uint64_t,uint32_t>;
static uint64_t original(Map &m,uint64_t k,bool record) {
    auto it=m.find(k);
    if(it!=m.end()) {
        k=XXH3_64bits_withSeed(&k,sizeof(k),it->second);
        if(record) it->second++;
    } else if(record) m[k]=1;
    return k;
}
static uint64_t optimized(Map &m,uint64_t k,bool record) {
    if(!record)return original(m,k,false);
    auto r=m.try_emplace(k,1u);
    if(!r.second) {
        k=XXH3_64bits_withSeed(&k,sizeof(k),r.first->second);
        r.first->second++;
    }
    return k;
}
struct History {
    uint64_t hash;
    std::atomic<unsigned> refs{0};
    explicit History(uint64_t k):hash(k){}
    History(const History&)=delete;
    History(History&&)=delete;
};
int main() {
    Map a,b;
    uint64_t rng=0x123456789abcdefULL;
    for(unsigned i=0;i<100000;i++) {
        rng=rng*6364136223846793005ULL+1;
        uint64_t k=(rng>>32)%113;
        bool record=(rng&7)!=0;
        if(i%997==0){a.clear();b.clear();}
        assert(original(a,k,record)==optimized(b,k,record));
        assert(a==b);
    }
    a[42]=b[42]=UINT32_MAX;
    for(unsigned i=0;i<3;i++){
        assert(original(a,42,true)==optimized(b,42,true));
        assert(a==b);
    }
    std::unordered_map<uint64_t,History> histories;
    std::shared_mutex lock;
    std::vector<std::thread> threads;
    for(unsigned t=0;t<8;t++)threads.emplace_back([&](){
        for(unsigned i=0;i<10000;i++){
            uint64_t k=i%127;
            {
                std::shared_lock l(lock);
                auto it=histories.find(k);
                if(it!=histories.end()){
                    assert(it->second.hash==k);
                    it->second.refs.fetch_add(1);
                    continue;
                }
            }
            std::unique_lock l(lock);
            auto it=histories.try_emplace(k,k).first;
            assert(it->second.hash==k);
            it->second.refs.fetch_add(1);
        }
    });
    for(auto &t:threads)t.join();
    assert(histories.size()==127);
    unsigned sum=0;
    for(auto &x:histories)sum+=x.second.refs.load();
    assert(sum==80000);
    puts("PASS: B36 lookup key equality, read-only, reset, counter wrap, locked concurrent history creation");
}
'''
with tempfile.TemporaryDirectory() as d:
    src=Path(d)/"test.cc";exe=Path(d)/"test"
    src.write_text(test)
    subprocess.run(["g++","-std=c++17","-O2","-pthread","-I"+str(root/"src"),str(src),"-o",str(exe)],check=True,stdout=sys.stderr)
    subprocess.run([str(exe)],check=True,stdout=sys.stderr)
p.write_text(s)
patch="".join(difflib.unified_diff(old.splitlines(True),s.splitlines(True),fromfile="a/src/freedreno/vulkan/tu_autotune.cc",tofile="b/src/freedreno/vulkan/tu_autotune.cc"))
assert patch
(recipe.parent/"m55-b36-lookup.patch").write_text(patch)
(recipe.parent/"m55-b36-lookup-test.cc").write_text(test)
(recipe.parent/"m55-b36-audit.json").write_text(json.dumps({
    "base_cache_build_id":identity,"audited_source":"src/freedreno/vulkan/tu_autotune.cc",
    "before_sha256":hashlib.sha256(old.encode()).hexdigest(),
    "after_sha256":hashlib.sha256(s.encode()).hexdigest(),
    "patch_sha256":hashlib.sha256(patch.encode()).hexdigest(),
    "scope":"two exact FD644 runtime lookup changes; key and locking semantics unchanged",
    "host_test":"passed"
},indent=2)+"\n")
print("PASS: B36 exact B35 lineage and reviewed runtime lookup changes",file=sys.stderr)
print(identity)
