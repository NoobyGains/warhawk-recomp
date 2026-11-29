"""Link Warhawk NGP skin and scene-matrix readers to object-local animation outputs.

Usage: python -m tools.game_control.model_links path/to/member.ngp [-o links.json]
All offsets are byte offsets in the supplied file. No game assets are included.
"""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import struct


# SceneGraphWalker::Traverse, retail 01.50 at 0x00017FA8. LOD and switch
# alternatives are all enumerated; this lookup describes encoded possibilities.
CHILDREN = {
    3: (0x20, 12), 4: (0x18, 4), 7: (12, 4), 9: (16, 4), 14: (8, 4),
    17: (12, 4), 19: (12, 4), 20: (20, 4), 23: (0x38, 4), 27: (0x28, 4),
}
SINGLE = {12: 8, 24: 12, 25: 12}
MAX_BYTES = 128 << 20
MAX_WORK = 8_000_000


class FormatError(ValueError):
    """Malformed, unsupported, or unreasonably large input."""


class Reader:
    def __init__(self, data):
        self.data = data
        self.remaining = MAX_WORK

    def spend(self, count):
        self.remaining -= count
        if self.remaining < 0:
            raise FormatError("NGP traversal budget exceeded")

    def span(self, offset, size):
        if offset < 0 or size < 0 or offset + size > len(self.data):
            raise FormatError(f"out-of-bounds read at {offset:#x}, size {size:#x}")
        return offset

    def u8(self, at):
        return self.data[self.span(at, 1)]

    def u16(self, at):
        return struct.unpack_from(">H", self.data, self.span(at, 2))[0]

    def u32(self, at):
        return struct.unpack_from(">I", self.data, self.span(at, 4))[0]

    def s32(self, at):
        return struct.unpack_from(">i", self.data, self.span(at, 4))[0]

    def rel(self, at, nullable=False):
        delta = self.s32(at)
        if not delta:
            if nullable:
                return None
            raise FormatError(f"missing relative pointer at {at:#x}")
        return self.span(at + delta, 1)

    def halfwords(self, at, count):
        self.spend(count)
        return list(struct.unpack_from(f">{count}H", self.data, self.span(at, count * 2)))


def read_clip(r, index, ptr, joint_count, angle_base, pose_bytes):
    """Map sampled channel destinations to the local pose values read by the builder."""
    channel = r.rel(ptr + 20)
    constant_f, constant_s, sampled_f, sampled_s = r.halfwords(channel, 4)
    start = channel + 8 + 2 * (constant_f + constant_s)
    offsets = r.halfwords(start, sampled_f + sampled_s)
    stride = r.u16(ptr + 6)
    frame_bytes = 4 * sampled_f + 2 * sampled_s
    if stride != ((frame_bytes + 15) & ~15):
        raise FormatError(f"invalid sampled frame stride at {ptr:#x}")
    frames = r.u16(ptr + 2)
    if stride:
        r.span(r.rel(ptr + 28), stride * frames)
    affected = set()
    unmapped = 0
    for i, offset in enumerate(offsets):
        is_float = i < sampled_f
        width = 4 if is_float else 2
        if offset + width > pose_bytes:
            raise FormatError(f"sampled channel exceeds pose buffer at {ptr:#x}")
        if is_float and offset % 16 in (0, 4, 8) and offset < joint_count * 16:
            affected.add(1 + offset // 16)
        elif (not is_float and angle_base <= offset < angle_base + joint_count * 6
              and (offset - angle_base) % 2 == 0):
            affected.add(1 + (offset - angle_base) // 6)
        else:
            unmapped += 1
    return dict(index=index, id=r.u16(ptr), offset=ptr, channel_offset=channel, frames=frames,
                sampled_channels=len(offsets), other_sampled_channels=unmapped,
                sampled_local_transforms=sorted(affected))


def read_bank(r, record):
    bank = r.rel(record + 12)
    count = r.u16(bank)
    r.spend(count)
    r.span(bank, 36 + 4 * count)
    transform = r.rel(bank + 24)
    gather = r.rel(bank + 28)
    joints, nm, ns = r.u16(transform), r.u16(gather), r.u16(gather + 2)
    if 4 + 2 * joints > r.u16(bank + 6) or 4 + 2 * (nm + ns) > r.u16(bank + 8):
        raise FormatError(f"truncated transform/gather lists in bank at {bank:#x}")
    parents = r.halfwords(transform + 4, joints)
    indices = r.halfwords(gather + 4, nm)
    if any(p > i for i, p in enumerate(parents)) or any(i > joints for i in indices):
        raise FormatError(f"invalid transform hierarchy or gather index at {bank:#x}")
    if r.u16(bank + 12) != (joints + 1) * 64:
        raise FormatError(f"transform workspace size disagrees at {bank:#x}")
    pose_bytes, angle_base = r.u16(bank + 2), 4 * r.u16(transform + 2)
    clips = [read_clip(r, k, r.rel(bank + 36 + 4 * k), joints, angle_base, pose_bytes)
             for k in range(count)]
    # CPU gather destination and SPU job destination both follow the record+8
    # self-relative offset. Matrix copies precede the gathered short pairs.
    output = r.rel(record + 8)
    r.span(output, nm * 64 + ns * 4)
    return dict(record_offset=record, bank_offset=bank, output_offset=output,
                transform_list=transform, gather_list=gather,
                parents=[None] + parents, gather_transforms=indices, clips=clips)


def object_banks(r, obj, instance):
    banks = []
    writers = defaultdict(list)
    assets = r.rel(obj + 40, nullable=True)
    if assets is None:
        return banks, writers
    count = r.u16(assets)
    r.spend(count)
    r.span(assets, 4 + count * 8)
    for i in range(count):
        entry = assets + 4 + 8 * i
        record = instance + r.s32(entry + 4)
        if (r.u16(entry), r.u16(entry + 2)) != (r.u16(record + 4), r.u16(record + 6)):
            raise FormatError(f"asset list and instance record disagree at {entry:#x}")
        bank = read_bank(r, record)
        bank.update(asset_id=r.u16(entry), asset_type=r.u16(entry + 2), entry_offset=entry)
        banks.append(bank)
        for slot, transform in enumerate(bank["gather_transforms"]):
            writers[bank["output_offset"] + slot * 64].append(
                dict(bank_record=record, gather_slot=slot, transform=transform,
                     parent=bank["parents"][transform]))
    return banks, writers


def read_skin(r, item):
    """Count referenced palette entries independently of the animation tables."""
    r.span(item, 0x48)
    count = r.u16(item + 0x32)
    bones = r.u16(item + 0x30)
    if r.rel(item + 0x18) != item + 0x38 or r.u16(item + 0x40) != count:
        raise FormatError(f"skinned draw block disagrees with item at {item:#x}")
    bind = r.rel(item + 0x1c)
    r.span(bind, 64 * bones)
    pos = r.rel(item + 0x20)
    size = r.u32(item + 0x2c)
    end = r.span(pos, size) + size
    used = Counter()
    r.spend(count)
    for _ in range(count):
        n = r.u8(pos)
        if n == 0 or pos + 2 * n > end:
            raise FormatError(f"invalid vertex influence record at {pos:#x}")
        r.spend(n)
        if sum(r.data[pos + 1:pos + n]) > 255:
            raise FormatError(f"vertex weights exceed unit sum at {pos:#x}")
        slots = r.data[pos + n:pos + 2 * n]
        if any(j >= bones for j in slots):
            raise FormatError(f"influence outside bind palette at {pos:#x}")
        used.update(slots)
        pos += 2 * n
    if pos != end:
        raise FormatError(f"unconsumed influence bytes at {pos:#x}")
    return bones, bind, count, used


def matrix_link(r, addr, writers):
    r.span(addr, 64)
    hits = writers.get(addr, [])
    status = "unresolved"
    if len(hits) == 1:
        status = "resolved"
    elif len(hits) > 1:
        status = "ambiguous"
    return dict(matrix_offset=addr, status=status, writers=hits)


def object_readers(r, obj, instance, writers, skins, stats):
    start = r.rel(obj + 12, nullable=True)
    stack = [(start, instance, instance)] if start is not None else []
    seen = set()
    meshes, transforms = [], []
    while stack:
        state = stack.pop()
        if state in seen:
            continue
        seen.add(state)
        r.spend(1)
        node, base, bone = state
        op = r.u8(node)
        if op == 8:
            continue  # Nested objects own their own bank records and mutable instance.
        if op == 24:
            base += r.s32(node + 8)
        if op == 7:
            bone = base + r.u16(node + 8)
        if op == 9:
            off = r.u16(node + 8)
            if off != 0xffff:
                transforms.append(dict(node_offset=node, **matrix_link(r, bone + off, writers)))
        if op == 10:
            for k in range(r.u8(node + 9)):
                item = r.rel(node + 36 + 4*k, nullable=True)
                if item is None or r.u8(item + 3) != 2:
                    continue
                if item not in skins:
                    skins[item] = read_skin(r, item)
                bones, bind, vertices, used = skins[item]
                palette = bone + r.s32(item + 40)
                r.span(palette, 64 * bones)
                r.spend(bones)
                slots = [dict(slot=j, influence_count=used[j], **matrix_link(r, palette + 64*j, writers))
                         for j in range(bones)]
                meshes.append(dict(node_offset=node, item_offset=item, vertices=vertices,
                                   bind_offset=bind, slots=slots))
        if op in CHILDREN:
            first, stride = CHILDREN[op]
            fields = (node + first + stride*k for k in range(r.u8(node + 1)))
        elif op in SINGLE:
            fields = [node + SINGLE[op]]
        elif op == 16:
            fields = [node + 8, node + 12]
        else:
            if op not in (0, 6, 10, 13):
                stats[f"unsupported_op_{op:02x}"] += 1
            fields = []
        for field in fields:
            r.spend(1)
            child = r.rel(field, nullable=True)
            if child is not None:
                stack.append((child, base, bone))
    return meshes, transforms


def model_links(data):
    """Return same-object address matches and their evidence; ambiguous matches remain explicit."""
    if len(data) > MAX_BYTES or data[:4] != b"iep3":
        raise FormatError("expected a supported-size iep3 member")
    r = Reader(data)
    table = r.rel(12)
    count = r.u32(table)
    r.spend(count)
    r.span(table, 4 + count * 4)
    objects, stats, skins = [], Counter(), {}
    for i in range(count):
        obj = r.rel(table + 4 + 4*i)
        if r.u8(obj) != 8:
            raise FormatError(f"invalid object root at {obj:#x}")
        instance = r.rel(obj + 44, nullable=True)
        if instance is None:
            stats["objects_without_instance"] += 1
            continue
        banks, writers = object_banks(r, obj, instance)
        meshes, transforms = object_readers(r, obj, instance, writers, skins, stats)
        for row in transforms:
            stats["transform_nodes_" + row["status"]] += 1
        for mesh in meshes:
            for row in mesh["slots"]:
                stats["skin_slots_" + row["status"]] += 1
                if row["influence_count"]:
                    stats["used_skin_slots_" + row["status"]] += 1
        if banks or meshes or transforms:
            objects.append(dict(index=i, object_offset=obj, instance_offset=instance,
                                banks=banks, skinned_meshes=meshes, transform_nodes=transforms))
        stats["animation_records"] += len(banks)
        for bank in banks:
            stats["bank_clips"] += len(bank["clips"])
            stats["sampled_clip_joint_pairs"] += sum(len(c["sampled_local_transforms"]) for c in bank["clips"])
        stats["skinned_mesh_readers"] += len(meshes)
    stats.update(dict(objects=count, unique_skin_items=len(skins),
                      unique_skin_vertices=sum(n for _, _, n, _ in skins.values())))
    return dict(schema=1, sha256=sha256(data).hexdigest(), format_stamp=r.u32(4), object_id=r.u32(8),
                counts=dict(sorted(stats.items())), objects=objects)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("member", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args(argv)
    try:
        with args.member.open("rb") as f:
            report = model_links(f.read(MAX_BYTES + 1))
        report["member"] = args.member.name
        result = json.dumps(report, separators=(",", ":"))
        if args.output is None:
            print(result)
        else:
            if args.output.exists() and args.output.samefile(args.member):
                raise ValueError("output must differ from the source member")
            args.output.write_text(result + "\n", encoding="utf8")
    except (OSError, ValueError) as exc:
        parser.exit(2, f"model_links: {exc}\n")


if __name__ == "__main__":
    main()
