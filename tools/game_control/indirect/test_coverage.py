"""Verify synthetic lift placement and the Windows collector's bounded JSONL contract."""

import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from stage_coverage import instrument_lift, linked_ctr


def test_placement():
    assert linked_ctr(0x4E800421)  # bctrl
    assert linked_ctr(0x4D820421)  # conditional CTR link
    assert not linked_ctr(0x4E800420)  # bctr
    assert not linked_ctr(0x4E800021)  # bclrl
    assert not linked_ctr(0x48000001)  # bl
    source = b'''#include "ppu_recomp.h"
void func_00000100(ppu_context* ctx) {
    ctx->lr = 0x00000104; if (condition) { ps3_indirect_call(ctx); }
    ctx->lr = 0x00000108; ps3_indirect_call(ctx); DRAIN_TRAMPOLINE(ctx);
    ps3_indirect_call(ctx);
}
'''
    result, found = instrument_lift(source, {0x100: (0x100, 0x4D820421)})
    assert found == [(0x100, 0x100)]
    assert b'ctx->lr = 0x00000104; if (condition) { port_icall_coverage_dispatch(ctx, 0x00000100u); }' in result
    assert result.count(b"ps3_indirect_call(ctx)") == 2
    assert instrument_lift(source, {}) == (source, [])


def test_collector(binary, scratch):
    with tempfile.TemporaryDirectory(dir=scratch) as temporary:
        trace = Path(temporary) / "trace.jsonl"
        subprocess.run([binary, "online", trace], check=True)
        assert not trace.exists()
        subprocess.run([binary, "offline", trace], check=True)
        original = trace.read_bytes()
        subprocess.run([binary, "existing", trace], check=True)
        assert trace.read_bytes() == original
        rows = [json.loads(row) for row in original.splitlines()]
    events, footer = rows[:-1], rows[-1]
    assert all(row["schema"] == 1 for row in rows)
    assert len(events) == 5 and all(row["kind"] == "indirect_coverage" for row in events)
    assert [row["seq"] for row in events] == list(range(1, 6))
    assert [row["attempt_id"] for row in events] == [1, 1, 1, 1, 3]
    assert [row["thread_id"] for row in events] == [7, 7, 7, 7, 9]
    assert [row["raw_target"] for row in events] == [0x200, 0x200, 0x200, 0x200, 0]
    assert [row["resolved_target"] for row in events] == [None, 0x300, 0x300, 0x300, None]
    assert [row["phase"] for row in events] == ["attempted", "resolved", "invoked", "returned", "attempted"]
    assert all(row["site"] == 0x100 for row in events)
    assert footer["kind"] == "indirect_coverage_summary" and footer["capacity"] == footer["retained"] == 5
    for phase, stats in footer["phases"].items():
        attempted = phase == "attempted"
        assert stats == dict(seen=5 if attempted else 3, written=2 if attempted else 1,
                             duplicate=2 if attempted else 1, dropped_capacity=1, dropped_sink=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--scratch", type=Path)
    args = parser.parse_args()
    test_placement()
    print("PASS synthetic linked CTR placement and non-linked controls")
    if args.binary:
        test_collector(args.binary, args.scratch)
        print("PASS collector phase semantics, duplicates, capacity, online reject and no overwrite")
