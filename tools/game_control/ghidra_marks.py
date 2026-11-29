"""Create traceable Ghidra bookmarks for the project's reviewed game behavior mappings."""

import argparse
import csv
import hashlib
import json
from pathlib import Path

from .behaviors import behavior_catalog


COLUMNS = ("exe_sha256", "entry", "address", "category", "description")


def marks(catalog):
    digest = catalog["target"]["elf_sha256"]
    if catalog["index"]["status"] != "available":
        raise ValueError("the local function index is required")
    rows = []
    for item in catalog["behaviors"]:
        for site in item["symbols"]:
            if site["index_status"] != "function":
                raise ValueError(f"invalid function mapping for {item['id']} at {site['address']}")
            text = (f"{site['role']} | {item['status']} static mapping | "
                    f"Evidence: {', '.join(item['evidence'])}")
            if item["limits"]:
                text += " | Limits: " + item["limits"]
            rows.append((digest, site["address"], site["anchor"] or site["address"],
                         "Warhawk/" + item["id"], " ".join(text.split())))
    keys = {(address, category) for _, _, address, category, _ in rows}
    if len(keys) != len(rows):
        raise ValueError("duplicate bookmark address and category in catalog")
    return sorted(rows, key=lambda row: (row[2], row[3]))


def script_marks(dispatch, digest):
    if dispatch["elf_sha256"] != digest:
        raise ValueError("script handlers come from a different game executable")
    rows = []
    for identifier, row in dispatch["natives"].items():
        if int(identifier) != row["id"]:
            raise ValueError(f"script native ID mismatch: {identifier}")
        text = (f"{row['name']} | TVM3 native {identifier}. Registered by {row['registrar']}, "
                f"decompilation line {row['registration_line']}. Statically reachable call sites in "
                f"audited scripts: {row['reachable_callsites']}. | {row['canonical_c']}")
        rows.append((digest, row["target"], row["target"], f"Warhawk/TVM3/native/{identifier}", text))
    for opcode, row in dispatch["opcode_cases"].items():
        text = (f"{row['name']} | TVM3 opcode {opcode}, signed jump table entry {row['table_entry']}. "
                f"Statically reachable uses in audited scripts: {row['reachable']}.")
        rows.append((digest, dispatch["interpreter"], row["ppu_case"], f"Warhawk/TVM3/opcode/{opcode}", text))
    return rows


def role_marks(directory, digest):
    path = directory / "roles.jsonl"
    manifest = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != manifest["sha256"]["roles.jsonl"]:
        raise ValueError("role overlay differs from its verification receipt")
    rows = []
    for line in data.splitlines():
        record = json.loads(line)
        if record["status"] != "supported" or not record["claims"]:
            raise ValueError("role overlay contains an unsupported record")
        entry = record["address"]
        text = " | ".join(claim["role"] + " (" + claim["rule"] + ")" for claim in record["claims"])
        rows.append((digest, entry, entry, "Warhawk/reviewed-function-role",
                     text + " | Static derived role; see ghidra-roles/output/roles.jsonl at " + entry))
    return rows


def gameplay_role_marks(directory, digest):
    data = (directory / "roles.jsonl").read_bytes()
    manifest = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    if manifest["elf_sha256"] != digest:
        raise ValueError("gameplay role overlay comes from a different game executable")
    if hashlib.sha256(data).hexdigest() != manifest["outputs_sha256"]["roles.jsonl"]:
        raise ValueError("gameplay role overlay differs from its verification receipt")

    rows = []
    for line in data.splitlines():
        record = json.loads(line)
        proof = record.get("proof") or {}
        if (record["status"] != "matched" or record["basis"] != "supplemental"
                or not all(proof.get(key) for key in ("role", "rule", "source"))):
            raise ValueError("gameplay overlay contains an unsupported record")
        entry = record["address"]
        if entry != f"0x{int(entry, 16):08X}":
            raise ValueError(f"noncanonical gameplay role address {entry}")
        text = (f"{proof['role']} ({proof['rule']}) | Evidence: {', '.join(proof['source'][:2])} | "
                f"Static gameplay role. Full proof in ghidra-roles/gameplay/roles.jsonl at {entry}.")
        rows.append((digest, entry, entry, "Warhawk/reviewed-function-role", " ".join(text.split())))
    if len(rows) != manifest["scope_basis"]["supplemental"]:
        raise ValueError("gameplay role count differs from its verification receipt")
    return rows


def media_role_marks(directory, digest):
    data = (directory / "roles.jsonl").read_bytes()
    receipt = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    if receipt["elf_sha256"] != digest:
        raise ValueError("media role overlay comes from a different game executable")
    if hashlib.sha256(data).hexdigest() != receipt["roles_sha256"]:
        raise ValueError("media role overlay differs from its verification receipt")

    rows = []
    for line in data.splitlines():
        role = json.loads(line)
        if role["status"] != "supported" or not role["body"] or not (role["calls"] or role["slots"]):
            raise ValueError("media overlay contains an unsupported role")
        address = role["address"]
        if address != f"0x{int(address, 16):08X}":
            raise ValueError(f"noncanonical media role address {address}")
        refs = ", ".join(witness["line"] for witness in role["body"][:2])
        comment = (f"{role['role']} | Evidence: {refs} | Static role. "
                   f"Full proof in ghidra-roles/pass2-roles/roles.jsonl at {address}.")
        rows.append((digest, address, address, "Warhawk/reviewed-function-role", " ".join(comment.split())))
    if len(rows) != receipt["supplemental_roles"]:
        raise ValueError("media role count differs from its verification receipt")
    return rows


def require_unique_keys(rows):
    seen = set()
    for _, _, address, category, _ in rows:
        key = int(address, 16), category
        if key in seen:
            raise ValueError(f"duplicate bookmark address and category at {address} for {category}")
        seen.add(key)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new UTF-8 TSV for the Ghidra import script")
    parser.add_argument("--scripts", type=Path, help="include entries from the locally verified TVM3 dispatch.json")
    parser.add_argument("--roles", type=Path, help="verified local role-overlay directory")
    parser.add_argument("--gameplay-roles", type=Path, help="verified supplemental gameplay role directory")
    parser.add_argument("--media-roles", type=Path, help="verified supplemental rendering and sound role directory")
    args = parser.parse_args(argv)
    catalog = behavior_catalog()
    rows = marks(catalog)
    if args.scripts:
        dispatch = json.loads(args.scripts.read_text(encoding="utf-8-sig"))
        rows.extend(script_marks(dispatch, catalog["target"]["elf_sha256"]))
    if args.roles:
        rows.extend(role_marks(args.roles, catalog["target"]["elf_sha256"]))
    if args.gameplay_roles:
        rows.extend(gameplay_role_marks(args.gameplay_roles, catalog["target"]["elf_sha256"]))
    if args.media_roles:
        rows.extend(media_role_marks(args.media_roles, catalog["target"]["elf_sha256"]))
    require_unique_keys(rows)
    with args.output.open("x", encoding="utf-8", newline="") as out:
        writer = csv.writer(out, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_NONE,
                            quotechar=None)
        writer.writerow(COLUMNS)
        writer.writerows(rows)
    print(json.dumps({"bookmarks": len(rows), "file": str(args.output)}))


if __name__ == "__main__":
    main()
