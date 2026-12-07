#!/usr/bin/env python3
"""B26: vary the soft pre-RA SY deferral threshold on exact FD644 only."""
import difflib
from pathlib import Path
import sys
root = Path(sys.argv[1])
profile = sys.argv[2]
limit = {"sy6": 6, "sy10": 10}[profile]
delta = []
def edit(rel, edits):
    p = root / rel
    old = p.read_text()
    s = old
    for a,b in edits:
        if s.count(a) != 1:
            raise RuntimeError("Unexpected B26 anchor: "+rel+" "+a)
        s = s.replace(a,b,1)
    delta.extend(difflib.unified_diff(old.splitlines(True),s.splitlines(True),
                                     fromfile="a/"+rel,tofile="b/"+rel))
    p.write_text(s)
edit("src/freedreno/ir3/ir3_sched.c",[
    ("   bool error;\n\n   unsigned ip;",
     "   bool error;\n   unsigned sy_defer_limit;\n\n   unsigned ip;"),
    ("   if (ctx->sy_index - ctx->first_outstanding_sy_index >= 8 && is_sy_producer(instr))",
     "   if (ctx->sy_index - ctx->first_outstanding_sy_index >= (int)ctx->sy_defer_limit && is_sy_producer(instr))"),
    ("   ctx->compiler = ir->compiler;\n",
     "   ctx->compiler = ir->compiler;\n"
     "   /* Soft scheduling heuristic, not a hardware queue limit. */\n"
     "   ctx->sy_defer_limit = ctx->compiler->dev_id &&\n"
     "      ctx->compiler->dev_id->chip_id == 0x6060201ull ? "+str(limit)+" : 8;\n")
])
# Explicitly isolate Vulkan pipeline/disk cache identity even if a recipe
# overrides build ID. The normal build ID and original UUID inputs stay intact.
# The policy is fixed at build time and hashed only for the targeted device.
edit("src/freedreno/vulkan/tu_device.cc",[
    ("   _mesa_blake3_update(&ctx, &chip_id, sizeof(chip_id));\n   _mesa_blake3_update(&ctx, &device->uche_trap_base, sizeof(device->uche_trap_base));",
     "   _mesa_blake3_update(&ctx, &chip_id, sizeof(chip_id));\n"
     "   if (device->dev_id.chip_id == 0x6060201ull) {\n"
     "      const char m55_policy[] = \"M55-B26-IR3-"+profile+"\";\n"
     "      _mesa_blake3_update(&ctx, m55_policy, sizeof(m55_policy));\n"
     "   }\n"
     "   _mesa_blake3_update(&ctx, &device->uche_trap_base, sizeof(device->uche_trap_base));")
])
# Exercise the changed predicate across boundary cases. This is not a GPU test.
def defer(outstanding, producer, chip, policy):
    return producer and outstanding >= (policy if chip == 0x6060201 else 8)
for n in range(17):
    for producer in (False, True):
        assert defer(n,producer,0x6060202,limit) == (producer and n>=8)
        assert defer(n,producer,0x6060201,6) >= defer(n,producer,0x6060201,8) >= defer(n,producer,0x6060201,10)
assert delta
(root/"m55-b26-sched.patch").write_text("".join(delta))
print("PASS: B26 exact scheduler and cache UUID anchors; FD644 soft SY threshold",limit)
