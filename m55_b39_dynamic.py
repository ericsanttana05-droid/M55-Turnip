#!/usr/bin/env python3
"""B39: replace fixed hash with four per-device dynamic candidates and shared probe budget."""
import difflib,hashlib,json,os,subprocess,sys,tempfile
from pathlib import Path
root=Path(sys.argv[1])
recipe=Path(sys.argv[3])
expected="790babee11fa5b6c695c10230805c0b78507a871da91e2ae9759b7fb3aac06a1"
r=subprocess.run([sys.executable,"-B",os.environ["M55_B38_ORIGINAL"],*sys.argv[1:]],check=True,stdout=subprocess.PIPE,text=True)
identity=r.stdout.strip()
assert identity==expected
p=root/"src/freedreno/vulkan/tu_autotune.cc"
h=root/"src/freedreno/vulkan/tu_autotune.h"
old=p.read_text(); old_h=h.read_text()
base=json.loads((recipe.parent/"m55-b38-audit.json").read_text())
assert hashlib.sha256(old.encode()).hexdigest()==base["after_sha256"]
assert base["base_cache_build_id"]==identity
s=old; changes=[]
def replace(a,b):
    global s
    assert s.count(a)==1,"B39 exact source anchor mismatch: "+a
    s=s.replace(a,b,1)
    changes.append((a,b))
registry=r'''
struct m55_b39_registry {
   static constexpr uint64_t ttl = 20'000'000'000ull;
   struct slot { uint64_t hash=0, score=0, last=0, token=0; };
   slot slots[4]{};
   uint64_t serial=0, eligible=0, last_probe=0;
   unsigned n_active=0, n_probe=0, n_denied=0, n_learned=0, n_reset=0;
   unsigned n_admitted=0, n_observed=0;
   bool live(const slot &s,uint64_t now) const {
      return s.token && now>=s.last && now-s.last<=ttl;
   }
   uint64_t token(uint64_t hash,uint64_t now) const {
      for(const auto &s:slots) if(live(s,now)&&s.hash==hash) return s.token;
      return 0;
   }
   unsigned active(uint64_t now) const {
      unsigned n=0;
      for(const auto &s:slots) n+=live(s,now);
      return n;
   }
   bool observe(uint64_t hash,uint64_t ticks,uint64_t now) {
      if(!ticks || ticks>192000000ull) return false;
      ++n_observed;
      for(auto &s:slots) if(live(s,now)&&s.hash==hash) {
         s.score=(3*s.score+ticks)/4; s.last=now; return false;
      }
      if(ticks<19200) return false;
      slot *candidate=nullptr;
      for(auto &s:slots) {
         if(!live(s,now)){candidate=&s;break;}
         if(!candidate||s.score<candidate->score)candidate=&s;
      }
      if(live(*candidate,now)&&ticks<=candidate->score+candidate->score/4)return false;
      *candidate={hash,ticks,now,++serial};
      ++n_admitted;
      return true;
   }
   bool permit_probe() {
      if(eligible-last_probe<32){++n_denied;return false;}
      last_probe=eligible;++n_probe;return true;
   }
};
'''
replace("struct m55_b38_policy {",registry.replace("struct m55_b39_registry {","struct tu_autotune::m55_b39_registry {",1)+"\nstruct m55_b38_policy {")
ha="   uint64_t last_reap_ts = 0;"
hb=ha+"""
   // Per-device discovery and budget. No raw history pointers in the registry.
   struct m55_b39_registry;
   std::mutex m55_b39_mutex;
   std::unique_ptr<m55_b39_registry> m55_b39;"""
assert old_h.count(ha)==1
new_h=old_h.replace(ha,hb,1)
replace("   bool m55_b38_observed = false;","""   bool m55_b38_observed = false;
   bool m55_b39_eligible = false;
   bool m55_b39_discovered = false;""")
replace("""   // Only allocated for the observed candidate hash, per history and device.
   std::mutex m55_b38_mutex;
   std::unique_ptr<m55_b38_policy> m55_b38;""",
"""   // Allocated only after dynamic admission; token changes invalidate old learning.
   std::mutex m55_b38_mutex;
   std::unique_ptr<m55_b38_policy> m55_b38;
   uint64_t m55_b39_token = 0;""")
replace("""   uint64_t m55_b38_generation = 0;
   if (device->physical_device->dev_id.chip_id == 0x6060201ull &&
       key.hash == 0x4de459e4c5073cd8ull &&""",
"""   uint64_t m55_b38_generation = 0;
   bool m55_b39_eligible = false;
   if (device->physical_device->dev_id.chip_id == 0x6060201ull &&""")
replace("""         std::scoped_lock lock(history.m55_b38_mutex);
         if (!history.m55_b38)
            history.m55_b38 = std::make_unique<m55_b38_policy>();
         const auto d = history.m55_b38->choose(sig, os_time_get_nano());
         m55_b38_mode = d.gmem ? render_mode::GMEM : render_mode::SYSMEM;
         if (d.sample) {
            config.m55_enable_sample_timestamp();
            m55_b38_generation = d.generation;
            if (d.probe || d.learned)
               mesa_logi("[M55 B38 PICK] hash=%016" PRIx64 " generation=%" PRIu64
                         " gmem=%u probe=%u learned=%u draws=%u",
                         key.hash,d.generation,unsigned(d.gmem),unsigned(d.probe),
                         unsigned(d.learned),rp_state->drawcall_count);
         }""",
"""         m55_b39_eligible = true;
         const uint64_t now = os_time_get_nano();
         std::scoped_lock discovery_lock(m55_b39_mutex);
         if (!m55_b39) m55_b39 = std::make_unique<m55_b39_registry>();
         auto &reg = *m55_b39;
         ++reg.eligible;
         const uint64_t token = reg.token(key.hash,now);
         if (token) {
            ++reg.n_active;
            // Lock order: registry then history. Observation never holds both.
            std::scoped_lock history_lock(history.m55_b38_mutex);
            if (!history.m55_b38)
               history.m55_b38 = std::make_unique<m55_b38_policy>();
            auto &policy = *history.m55_b38;
            if (history.m55_b39_token != token) {
               policy.reset(sig,now);
               history.m55_b39_token = token;
               ++reg.n_reset;
            }
            const uint64_t before = policy.generation;
            auto d = policy.choose(sig,now);
            reg.n_reset += before != policy.generation;
            if (d.probe && !reg.permit_probe()) {
               d.gmem = false; d.probe = false;
            }
            reg.n_learned += d.learned && d.gmem;
            m55_b38_mode = d.gmem ? render_mode::GMEM : render_mode::SYSMEM;
            if (d.sample) {
               config.m55_enable_sample_timestamp();
               m55_b38_generation = d.generation;
               if (d.probe || d.learned)
                  mesa_logi("[M55 B39 PICK] hash=%016" PRIx64 " generation=%" PRIu64
                            " token=%" PRIu64 " gmem=%u probe=%u learned=%u draws=%u",
                            key.hash,d.generation,token,unsigned(d.gmem),unsigned(d.probe),
                            unsigned(d.learned),rp_state->drawcall_count);
            }
         }
         if ((reg.eligible & 2047u)==0) {
            mesa_logi("[M55 B39 STAT] eligible=%" PRIu64 " active_calls=%u slots=%u"
                      " probes=%u denied=%u learned_gmem=%u resets=%u admitted=%u observed=%u",
                      reg.eligible,reg.n_active,reg.active(now),reg.n_probe,reg.n_denied,
                      reg.n_learned,reg.n_reset,reg.n_admitted,reg.n_observed);
            reg.n_active=reg.n_probe=reg.n_denied=reg.n_learned=reg.n_reset=0;
            reg.n_admitted=reg.n_observed=0;
         }""")
replace("   (*rp_ctx)->m55_b38_generation = m55_b38_generation;","""   (*rp_ctx)->m55_b38_generation = m55_b38_generation;
   (*rp_ctx)->m55_b39_eligible = m55_b39_eligible;""")
replace("         if (entry.m55_b38_generation && !entry.m55_b38_observed) {",
"""         // Only actual eligible SYSMEM samples, once per entry, discover hot passes.
         if (entry.m55_b39_eligible && !entry.m55_b39_discovered) {
            entry.m55_b39_discovered = true;
            if (valid && entry.sysmem) {
               const uint64_t now = os_time_get_nano();
               std::scoped_lock lock(at.m55_b39_mutex);
               if (at.m55_b39 && at.m55_b39->observe(hash,rp_ticks+bin_ticks,now))
                  mesa_logi("[M55 B39 HOT] hash=%016" PRIx64 " ticks=%" PRIu64
                            " token=%" PRIu64 " slots=%u",
                            hash,rp_ticks+bin_ticks,at.m55_b39->token(hash,now),
                            at.m55_b39->active(now));
            }
         }
         if (entry.m55_b38_generation && !entry.m55_b38_observed) {""")
replace("[M55 B38 OBS]","[M55 B39 OBS]")
assert "key.hash == 0x4de459e4c5073cd8ull" not in s
restored=s
for a,b in reversed(changes):
    assert restored.count(b)==1
    restored=restored.replace(b,a,1)
assert restored==old and new_h.replace(hb,ha,1)==old_h
test=r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
'''+registry+r'''
int main(){
   m55_b39_registry r;
   uint64_t now=100;
   assert(!r.observe(7,0,now));
   assert(!r.observe(7,100,now));
   for(uint64_t k=1;k<=4;k++)assert(r.observe(k,20000*k,now));
   assert(r.active(now)==4);
   auto token=r.token(1,now);
   assert(token && !r.observe(5,21000,now));
   assert(r.observe(5,30000,now)&&!r.token(1,now)&&r.active(now)==4);
   assert(r.observe(1,100000,now)&&r.token(1,now)!=token&&r.active(now)==4);
   assert(!r.observe(1,100000,now)&&r.active(now)==4);
   uint64_t prev=0;unsigned count=0;
   for(unsigned i=0;i<4096;i++){
      ++r.eligible;
      if(r.permit_probe()){
         assert(r.eligible-prev>=32);
         prev=r.eligible;++count;
      }
   }
   assert(count==128&&r.n_probe==128&&r.n_denied==3968);
   now+=m55_b39_registry::ttl+1;
   assert(r.active(now)==0);
   assert(r.observe(99,50000,now)&&r.active(now)==1);
   puts("PASS: B39 dynamic four-slot admission, eviction/token, expiry, exact global probe spacing");
}
'''
with tempfile.TemporaryDirectory() as d:
    src=Path(d)/"test.cc";exe=Path(d)/"test"
    src.write_text(test)
    subprocess.run(["g++","-std=c++17","-O2",str(src),"-o",str(exe)],check=True,stdout=sys.stderr)
    subprocess.run([str(exe)],check=True,stdout=sys.stderr)
p.write_text(s);h.write_text(new_h)
def diff(a,b,path):
    return "".join(difflib.unified_diff(a.splitlines(True),b.splitlines(True),fromfile="a/"+path,tofile="b/"+path))
patch=diff(old,s,"src/freedreno/vulkan/tu_autotune.cc")+diff(old_h,new_h,"src/freedreno/vulkan/tu_autotune.h")
assert patch
(recipe.parent/"m55-b39-dynamic.patch").write_text(patch)
(recipe.parent/"m55-b39-dynamic-test.cc").write_text(test)
(recipe.parent/"m55-b39-audit.json").write_text(json.dumps({
    "base_cache_build_id":identity,"audited_source":"src/freedreno/vulkan/tu_autotune.cc + tu_autotune.h",
    "before_sha256":hashlib.sha256(old.encode()).hexdigest(),
    "after_sha256":hashlib.sha256(s.encode()).hexdigest(),
    "header_before_sha256":hashlib.sha256(old_h.encode()).hexdigest(),
    "header_after_sha256":hashlib.sha256(new_h.encode()).hexdigest(),
    "patch_sha256":hashlib.sha256(patch.encode()).hexdigest(),
    "scope":"FD644 bounded runtime dynamic pass selection; no shader/cache format change",
    "host_test":"passed"
},indent=2)+"\n")
print("PASS: B39 exact B38 lineage, four-slot discovery and shared probe budget",file=sys.stderr)
print(identity)
