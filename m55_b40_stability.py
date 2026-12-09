#!/usr/bin/env python3
"""B40: stable load classes, bounded device state, single registry lock."""
import difflib,hashlib,json,os,subprocess,sys,tempfile
from pathlib import Path
root=Path(sys.argv[1]); recipe=Path(sys.argv[3])
expected="790babee11fa5b6c695c10230805c0b78507a871da91e2ae9759b7fb3aac06a1"
r=subprocess.run([sys.executable,"-B",os.environ["M55_B39_ORIGINAL"],*sys.argv[1:]],check=True,stdout=subprocess.PIPE,text=True)
identity=r.stdout.strip()
assert identity==expected
p=root/"src/freedreno/vulkan/tu_autotune.cc"
h=root/"src/freedreno/vulkan/tu_autotune.h"
old=p.read_text(); header=h.read_text()
base=json.loads((recipe.parent/"m55-b39-audit.json").read_text())
assert hashlib.sha256(old.encode()).hexdigest()==base["after_sha256"]
assert hashlib.sha256(header.encode()).hexdigest()==base["header_after_sha256"]
assert base["base_cache_build_id"]==identity
s=old; changes=[]
def replace(a,b):
    global s
    assert s.count(a)==1,"B40 exact source anchor mismatch: "+a[:140]
    s=s.replace(a,b,1);changes.append((a,b))
def span(a,b,new):
    assert s.count(a)==1 and s.count(b)==1, "B40 span anchor mismatch: "+a[:140]
    start=s.index(a);end=s.index(b,start)
    replace(s[start:end],new)
old_registry=r'''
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
policy=r'''
struct m55_b38_policy {
   static constexpr uint64_t window_ns = 15'000'000'000ull;
   static constexpr uint64_t freshness_ns = 10'000'000'000ull;
   static constexpr uint64_t cap_ticks = 192000000ull;
   using signature_t = std::array<uint64_t, 10>;
   struct bucket {
      std::array<uint64_t, 8> ticks{}, samples{};
      unsigned n = 0, pos = 0;
      uint64_t last = 0;
      void add(uint64_t t, uint64_t z, uint64_t now) {
         ticks[pos] = t; samples[pos] = z;
         pos = (pos + 1) % ticks.size();
         if (n < ticks.size()) ++n;
         last = now;
      }
      uint64_t mean(const std::array<uint64_t, 8> &v) const {
         uint64_t sum = 0;
         for (unsigned i = 0; i < n; ++i) sum += v[i];
         return n ? sum / n : 0;
      }
   };
   struct decision { bool gmem, sample, probe, learned; uint64_t generation; };
   signature_t sig{};
   bucket sys, gm;
   uint64_t generation = 0, start = 0, seq = 0;
   bool blocked = false;
   void reset(const signature_t &s, uint64_t now) {
      sig = s; sys = {}; gm = {}; start = now;
      seq = 0; blocked = false; ++generation;
   }
   bool comparable(uint64_t now) const {
      if (sys.n < 5 || gm.n < 5 || now < sys.last || now < gm.last ||
          now - sys.last > freshness_ns || now - gm.last > freshness_ns)
         return false;
      uint64_t a = sys.mean(sys.samples), b = gm.mean(gm.samples);
      if (!a || !b) return false;
      uint64_t lo = a < b ? a : b, hi = a < b ? b : a;
      return hi - lo <= lo / 4; // observed sample proxy within 25%
   }
   bool prefer_gmem(uint64_t now) const {
      if (blocked || !comparable(now)) return false;
      uint64_t a = sys.mean(sys.ticks), b = gm.mean(gm.ticks);
      return a >= 19200 && b * 5 <= a * 4; // >=1 ms baseline, >=20% saving
   }
   decision choose(const signature_t &s, uint64_t now) {
      if (!generation || sig != s || now < start || now - start >= window_ns)
         reset(s, now);
      ++seq;
      if (prefer_gmem(now)) {
         // Periodic baseline recheck; learned GMEM otherwise.
         if (seq % 8 == 0) return {false,true,false,true,generation};
         return {true,seq % 8 == 1,false,true,generation};
      }
      // Never explore before baseline observations; at most 1/32 eligible calls.
      if (!blocked && sys.n >= 3 && sys.mean(sys.ticks) >= 19200 &&
          now >= sys.last && now - sys.last <= freshness_ns && seq % 32 == 0)
         return {true,true,true,false,generation};
      return {false,seq % 8 == 0,false,false,generation};
   }
   bool observe(uint64_t gen, bool gmem, uint64_t ticks, uint64_t samples, uint64_t now) {
      if (!gen || gen != generation || now < start || now - start >= window_ns ||
          !ticks || ticks > cap_ticks || !samples || samples > UINT32_MAX)
         return false;
      if (gmem && sys.n >= 3) {
         uint64_t a = sys.mean(sys.ticks);
         // Abort experiments in this window if an alternate is very expensive.
         if (ticks >= 384000 || ticks >= a * 2) blocked = true;
      }
      (gmem ? gm : sys).add(ticks,samples,now);
      return true;
   }
};
'''
registry=r'''
struct m55_b40_registry {
   static constexpr uint64_t ttl = 20'000'000'000ull;
   using signature_t = m55_b38_policy::signature_t;
   struct load_state {
      m55_b38_policy policy;
      uint64_t last = 0, accepted = 0;
      bool negative = false;
   };
   struct slot {
      uint64_t hash=0, score=0, last=0, token=0;
      load_state loads[3]{};
   };
   slot slots[4]{};
   uint64_t serial=0, epoch=0, eligible=0, last_probe=0;
   unsigned n_active=0, n_probe=0, n_denied=0, n_learned=0;
   unsigned n_admitted=0, n_observed=0, n_reused=0;
   unsigned n_new_load=0, n_new_structure=0, n_expired=0, n_evicted=0, n_cold=0;
   unsigned n_negative=0, n_suppressed=0, n_stale=0, n_accepted=0;
   // Four subdivisions per power of two; values <8 remain exact.
   // 0 is a separate class. Integer shifts avoid floating-point overhead.
   static uint64_t band(uint64_t v) {
      const unsigned shift=v>=8?61u-static_cast<unsigned>(__builtin_clzll(v)):0u;
      return (uint64_t(shift)<<3)|(v>>shift);
   }
   static signature_t classify(signature_t s) {
      s[0]=band(s[0]);s[1]=band(s[1]);
      return s;
   }
   static bool same_structure(const signature_t &a,const signature_t &b) {
      for(unsigned i=2;i<a.size();++i) if(a[i]!=b[i])return false;
      return true;
   }
   bool live(const slot &s,uint64_t now) const {
      return s.token && now>=s.last && now-s.last<=ttl;
   }
   slot *find(uint64_t hash,uint64_t now) {
      for(auto &s:slots) if(live(s,now)&&s.hash==hash) return &s;
      return nullptr;
   }
   unsigned active(uint64_t now) const {
      unsigned n=0;
      for(const auto &s:slots) n+=live(s,now);
      return n;
   }
   bool discover(uint64_t hash,uint64_t ticks,uint64_t now) {
      if(!ticks || ticks>m55_b38_policy::cap_ticks) return false;
      ++n_observed;
      if(auto *s=find(hash,now)){
         s->score=(3*s->score+ticks)/4;s->last=now;return false;
      }
      if(ticks<19200)return false;
      slot *candidate=nullptr;
      for(auto &s:slots){
         if(!live(s,now)){candidate=&s;break;}
         if(!candidate||s.score<candidate->score)candidate=&s;
      }
      if(live(*candidate,now)&&ticks<=candidate->score+candidate->score/4)return false;
      *candidate={};
      candidate->hash=hash;candidate->score=ticks;candidate->last=now;candidate->token=++serial;
      ++n_admitted;return true;
   }
   load_state &select(slot &s,const signature_t &raw,uint64_t now) {
      auto sig=classify(raw);
      load_state *target=nullptr;
      bool structural=false;
      for(auto &b:s.loads){
         if(!b.policy.generation)continue;
         if(same_structure(sig,b.policy.sig))structural=true;
         if(b.policy.sig==sig){target=&b;break;}
      }
      if(target){
         auto &p=target->policy;
         if(now>=p.start && now-p.start<m55_b38_policy::window_ns){
            target->last=now;++n_reused;return *target;
         }
         ++n_expired;
      }else{
         if(structural)++n_new_load;
         else ++n_new_structure;
         for(auto &b:s.loads){
            if(!b.policy.generation){target=&b;break;}
            if(!target||b.last<target->last)target=&b;
         }
         if(target->policy.generation)++n_evicted;
         else ++n_cold;
      }
      *target={};
      target->policy.reset(sig,now);
      target->policy.generation=++epoch; // unique across all slots, until device destruction
      target->last=now;
      return *target;
   }
   bool permit_probe(){
      if(eligible-last_probe<32){++n_denied;return false;}
      last_probe=eligible;++n_probe;return true;
   }
   m55_b38_policy::decision choose(load_state &b,uint64_t now){
      auto &p=b.policy;
      if(b.negative){
         ++p.seq;++n_suppressed;
         return {false,p.seq%32==0,false,false,p.generation};
      }
      auto d=p.choose(p.sig,now);
      if(d.probe&&!permit_probe()){d.gmem=false;d.probe=false;}
      n_learned+=d.learned&&d.gmem;
      return d;
   }
   load_state *observe(uint64_t hash,uint64_t gen,bool gm,uint64_t ticks,
                       uint64_t samples,uint64_t now){
      auto *s=find(hash,now);
      if(s){
         for(auto &b:s->loads){
            if(b.policy.generation!=gen || !gen)continue;
            auto &p=b.policy;
            if(!p.observe(gen,gm,ticks,samples,now))break;
            ++b.accepted;++n_accepted;
            // Latch negative evidence for the remainder of this 15s class window.
            if(!b.negative&&p.comparable(now)&&
               p.gm.mean(p.gm.ticks)>=p.sys.mean(p.sys.ticks)){
               b.negative=true;++n_negative;
            }
            return &b;
         }
      }
      ++n_stale;return nullptr;
   }
   void clear_interval(){
      n_active=n_probe=n_denied=n_learned=n_admitted=n_observed=n_reused=0;
      n_new_load=n_new_structure=n_expired=n_evicted=n_cold=0;
      n_negative=n_suppressed=n_stale=n_accepted=0;
   }
};
'''
# Preserve exact B38 comparison body; move it before the new bounded registry.
# Keep the B39 header declaration unchanged by using the same private type name.
old_def=old_registry.strip().replace("struct m55_b39_registry {","struct tu_autotune::m55_b39_registry {",1)
new_def=registry.strip().replace("struct m55_b40_registry {","struct tu_autotune::m55_b39_registry {",1)
replace(old_def+"\n\n"+policy.strip(),policy.strip()+"\n\n"+new_def)
replace("""   // Allocated only after dynamic admission; token changes invalidate old learning.
   std::mutex m55_b38_mutex;
   std::unique_ptr<m55_b38_policy> m55_b38;
   uint64_t m55_b39_token = 0;

""","")
span("""         std::scoped_lock discovery_lock(m55_b39_mutex);
""","""      } else {
         // If the base decision changes, discard old SYSMEM comparison state.""",
"""         // Try-lock avoids stalling command recording for discovery/feedback.
         // A skipped recording remains eligible for ordinary B37 sampling.
         std::unique_lock discovery_lock(m55_b39_mutex,std::try_to_lock);
         if (discovery_lock.owns_lock()) {
            if (!m55_b39) m55_b39=std::make_unique<m55_b39_registry>();
            auto &reg=*m55_b39;
            ++reg.eligible;
            if (auto *candidate=reg.find(key.hash,now)) {
               ++reg.n_active;
               auto &load=reg.select(*candidate,sig,now);
               auto d=reg.choose(load,now);
               m55_b38_mode=d.gmem?render_mode::GMEM:render_mode::SYSMEM;
               if (d.sample) {
                  config.m55_enable_sample_timestamp();
                  m55_b38_generation=d.generation;
                  if(d.probe||d.learned)
                     mesa_logi("[M55 B40 PICK] hash=%016" PRIx64 " generation=%" PRIu64
                               " token=%" PRIu64 " gmem=%u probe=%u learned=%u draws=%u",
                               key.hash,d.generation,candidate->token,unsigned(d.gmem),
                               unsigned(d.probe),unsigned(d.learned),rp_state->drawcall_count);
               }
            }
            if((reg.eligible&2047u)==0) {
               mesa_logi("[M55 B40 STAT] eligible=%" PRIu64 " active_calls=%u slots=%u"
                         " probes=%u denied=%u learned_gmem=%u reuse=%u new_load=%u new_structure=%u"
                         " expired=%u evicted=%u cold=%u negative=%u suppressed=%u stale=%u accepted=%u"
                         " admitted=%u observed=%u",
                         reg.eligible,reg.n_active,reg.active(now),reg.n_probe,reg.n_denied,
                         reg.n_learned,reg.n_reused,reg.n_new_load,reg.n_new_structure,
                         reg.n_expired,reg.n_evicted,reg.n_cold,reg.n_negative,reg.n_suppressed,
                         reg.n_stale,reg.n_accepted,reg.n_admitted,reg.n_observed);
               reg.clear_interval();
            }
         } else {
            static thread_local unsigned skips=0;
            if((++skips&2047u)==1)
               mesa_logi("[M55 B40 LOCK] skipped=%u",skips);
         }
""")
replace("""      } else {
         // If the base decision changes, discard old SYSMEM comparison state.
         std::scoped_lock lock(history.m55_b38_mutex);
         if (history.m55_b38)
            history.m55_b38->reset({},os_time_get_nano());
      }""","""      } // Baseline GMEM is never overridden. Retained classes expire normally.""")
span("""         // Only actual eligible SYSMEM samples, once per entry, discover hot passes.
""","""         struct m55_bucket {
""",
"""         const bool discover = entry.m55_b39_eligible && !entry.m55_b39_discovered;
         const bool learn = entry.m55_b38_generation && !entry.m55_b38_observed;
         if(discover) entry.m55_b39_discovered=true;
         if(learn) entry.m55_b38_observed=true;
         if(valid && ((discover && entry.sysmem) || (learn && entry_config.test(metric_flag::SAMPLES)))) {
            const uint64_t now=os_time_get_nano();
            const uint64_t ticks=rp_ticks+bin_ticks;
            // One lock domain for discovery, class state and feedback.
            std::scoped_lock lock(at.m55_b39_mutex);
            if(at.m55_b39){
               auto &reg=*at.m55_b39;
               if(discover&&entry.sysmem&&reg.discover(hash,ticks,now)){
                  auto *candidate=reg.find(hash,now);
                  mesa_logi("[M55 B40 HOT] hash=%016" PRIx64 " ticks=%" PRIu64
                            " token=%" PRIu64 " slots=%u",hash,ticks,candidate->token,reg.active(now));
               }
               if(learn&&entry_config.test(metric_flag::SAMPLES)){
                  unsigned before=reg.n_negative;
                  if(auto *b=reg.observe(hash,entry.m55_b38_generation,!entry.sysmem,ticks,
                                         entry.get_samples_passed(),now)){
                     const auto &p=b->policy;
                     if(!entry.sysmem||b->accepted==1||(b->accepted&15u)==0||before!=reg.n_negative)
                        mesa_logi("[M55 B40 OBS] hash=%016" PRIx64 " generation=%" PRIu64
                                  " actual_gmem=%u ticks=%" PRIu64 " sys_n=%u gmem_n=%u"
                                  " sys_mean=%" PRIu64 " gmem_mean=%" PRIu64
                                  " sys_z=%" PRIu64 " gmem_z=%" PRIu64
                                  " comparable=%u prefer_gmem=%u blocked=%u negative=%u accepted=%" PRIu64,
                                  hash,p.generation,unsigned(!entry.sysmem),ticks,p.sys.n,p.gm.n,
                                  p.sys.mean(p.sys.ticks),p.gm.mean(p.gm.ticks),
                                  p.sys.mean(p.sys.samples),p.gm.mean(p.gm.samples),
                                  unsigned(p.comparable(now)),unsigned(!b->negative&&p.prefer_gmem(now)),
                                  unsigned(p.blocked),unsigned(b->negative),b->accepted);
                  }
               }
            }
         }
""")
assert "m55_b38_mutex" not in s and "m55_b39_token" not in s
restored=s
for a,b in reversed(changes):
    assert restored.count(b)==1 if b else restored.count(a)==0
    if b: restored=restored.replace(b,a,1)
    else:
        # Removal of exact field block; restore at its unique structural anchor.
        anchor="   /** Bandwidth Estimation Algorithm **/\n"
        assert restored.count(anchor)==1
        restored=restored.replace(anchor,a+anchor,1)
assert restored==old
test=r'''
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
'''+policy+registry+r'''

int main(){
   using R=m55_b40_registry;
   R r;uint64_t now=100;
   assert(R::band(0)!=R::band(1) && R::band(128)==R::band(140));
   assert(R::band(128)!=R::band(160)&&R::band(UINT64_MAX)>R::band(128));
   for(uint64_t k=1;k<=4;++k)assert(r.discover(k,k*20000,now));
   assert(r.active(now)==4&&!r.discover(5,21000,now));
   assert(r.discover(5,30000,now)&&!r.find(1,now)&&r.active(now)==4);
   auto *s=r.find(5,now);assert(s);
   R::signature_t a{},b{},c{},d{};a[0]=128;a[1]=1024;a[2]=1920;
   b=a;b[0]=140;b[1]=1100;c=a;c[0]=256;d=a;d[2]=1280;
   auto &x=r.select(*s,a,now);auto gen=x.policy.generation;
   assert(r.select(*s,b,++now).policy.generation==gen);
   auto gen2=r.select(*s,c,++now).policy.generation;
   auto gen3=r.select(*s,d,++now).policy.generation;
   assert(gen!=gen2&&gen2!=gen3&&gen!=gen3);
   assert(r.select(*s,a,++now).policy.generation==gen);
   assert(r.n_reused==2&&r.n_new_load==1&&r.n_new_structure==2);
   auto e=a;e[2]=640;
   auto gen4=r.select(*s,e,++now).policy.generation;
   assert(gen4!=gen2&&r.n_evicted==1);
   assert(!r.observe(5,gen2,false,100000,1000,now));
   // Delayed sample can still reach its own retained class.
   assert(r.observe(5,gen3,false,100000,1000,now));
   for(int i=0;i<5;i++){
      assert(r.observe(5,gen,false,100000,1000,now));
      assert(r.observe(5,gen,true,120000,1000,now));
   }
   auto &neg=r.select(*s,a,now);assert(neg.negative&&r.n_negative==1);
   for(unsigned i=0;i<128;i++){++r.eligible;assert(!r.choose(neg,now).gmem);}
   assert(r.n_suppressed==128);
   for(int i=0;i<5;i++){
      assert(r.observe(5,gen3,false,100000,1000,now));
      assert(r.observe(5,gen3,true,60000,1000,now));
   }
   auto &positive=r.select(*s,d,now);assert(!positive.negative&&positive.policy.prefer_gmem(now));
   assert(r.choose(positive,now).gmem);
   uint64_t prev=0;unsigned n=0;
   r.last_probe=r.eligible;prev=r.eligible;
   for(unsigned i=0;i<4096;i++){++r.eligible;if(r.permit_probe()){assert(r.eligible-prev>=32);prev=r.eligible;++n;}}
   assert(n==128);
   now+=m55_b38_policy::window_ns;
   r.discover(5,30000,now);s=r.find(5,now);assert(s);
   auto &fresh=r.select(*s,a,now);assert(fresh.policy.generation!=gen&&!fresh.negative&&r.n_expired==1);
   assert(!r.observe(5,gen,false,100000,1000,now));
   const auto previous=fresh.policy.generation;
   now+=R::ttl+1;assert(r.active(now)==0);
   assert(r.discover(5,30000,now));
   auto &fresh2=r.select(*r.find(5,now),a,now);
   assert(fresh2.policy.generation>previous);
   assert(!r.observe(5,previous,false,100000,1000,now));
   assert(!r.observe(5,gen,false,100000,1000,now));
   puts("PASS: B40 bounded per-device load classes, exact structural keys, reuse/LRU, delayed epoch rejection, negative suppression, positive learning, probe budget");
}
'''
with tempfile.TemporaryDirectory() as d:
    src=Path(d)/"test.cc";exe=Path(d)/"test"
    src.write_text(test)
    subprocess.run(["g++","-std=c++17","-O2",str(src),"-o",str(exe)],check=True,stdout=sys.stderr)
    subprocess.run([str(exe)],check=True,stdout=sys.stderr)
p.write_text(s)
patch="".join(difflib.unified_diff(old.splitlines(True),s.splitlines(True),fromfile="a/src/freedreno/vulkan/tu_autotune.cc",tofile="b/src/freedreno/vulkan/tu_autotune.cc"))
assert patch
(recipe.parent/"m55-b40-stability.patch").write_text(patch)
(recipe.parent/"m55-b40-stability-test.cc").write_text(test)
(recipe.parent/"m55-b40-audit.json").write_text(json.dumps({
    "base_cache_build_id":identity,"audited_source":"src/freedreno/vulkan/tu_autotune.cc",
    "before_sha256":hashlib.sha256(old.encode()).hexdigest(),
    "after_sha256":hashlib.sha256(s.encode()).hexdigest(),
    "header_sha256":hashlib.sha256(header.encode()).hexdigest(),
    "patch_sha256":hashlib.sha256(patch.encode()).hexdigest(),
    "scope":"FD644 bounded dynamic load classes, unchanged shader/cache format",
    "host_test":"passed"
},indent=2)+"\n")
print("PASS: B40 exact B39 lineage and bounded stability policy",file=sys.stderr)
print(identity)
