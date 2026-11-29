import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from . import ghidra_coverage as coverage


def write(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body if isinstance(body, bytes) else body.encode())
    return path


def put(path, data):
    return write(path, json.dumps(data))


class CoverageTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.ev = coverage.Evidence()

    def test_bank_call_rechecks_native_argument_definitions_and_the_link_destination(self):
        segment_base = 0x1000
        payload_offset = 0x100
        payload_size = 0x400
        image = bytearray(payload_offset + payload_size)
        image[:6] = b"\x7fELF\x02\x02"
        descriptor, entry, site, acquisition = 0x1200, 0x1040, 0x1080, 0x1100
        toc, table, slot_origin, name_address = 0x1300, 0x12E0, 0x1440, 0x1320
        slot, bank = slot_origin + 40, "test-bank"
        struct.pack_into(">QQ", image, 24, descriptor, 64)
        struct.pack_into(">HH", image, 54, 56, 1)
        struct.pack_into(
            ">II6Q", image, 64, 1, 5, payload_offset, segment_base, 0, payload_size, payload_size, 1
        )

        def offset(address):
            return payload_offset + address - segment_base

        def write_word(address, value, target=image):
            struct.pack_into(">I", target, offset(address), value)

        def register_form(opcode, dest, source, displacement):
            return (opcode << 26) | (dest << 21) | (source << 16) | (displacement & 0xFFFF)

        def branch(to):
            return (18 << 26) | ((to - site) & 0x03FFFFFC) | 1

        for loc in range(entry + 12, site, 4):
            write_word(loc, register_form(24, 0, 0, 0))
        write_word(descriptor + 4, toc)
        write_word(toc - 8, table)
        write_word(table - 12, slot_origin)
        write_word(table + 4, name_address)
        image[offset(name_address) : offset(name_address) + len(bank)] = bank.encode()
        write_word(entry + 12, register_form(32, 20, 2, -8))
        write_word(site - 20, register_form(32, 24, 20, -12))
        write_word(site - 16, register_form(32, 5, 20, 4))
        write_word(site - 12, register_form(14, 26, 24, 8))
        write_word(site - 4, register_form(14, 4, 26, 32))
        write_word(site, branch(acquisition))
        caller = f"0x{entry:08X}"
        binding = f"{caller}: fixture_{slot:08x} <- {bank}"
        calls = [{"caller": caller, "callee": f"{acquisition:#x}", "kind": "direct", "site": f"{site:#x}"}]
        strings = {(caller, f"0x{name_address:08X}", bank)}
        coverage._verify_global_bank_binding(image, binding, acquisition, calls, strings)

        for label, address, replacement in (
            ("changed argument", site - 4, register_form(14, 4, 26, 36)),
            ("overwritten argument", site - 8, register_form(14, 5, 26, 32)),
            ("different target", site, branch(acquisition + 4)),
        ):
            with self.subTest(label=label):
                corrupt = bytearray(image)
                write_word(address, replacement, corrupt)
                with self.assertRaisesRegex(ValueError, "sound bank"):
                    coverage._verify_global_bank_binding(corrupt, binding, acquisition, calls, strings)
        with self.assertRaisesRegex(ValueError, "sound bank"):
            coverage._verify_global_bank_binding(image, binding, acquisition, calls, set())

    def test_missing_inputs_leave_unknown_counts_with_a_stable_known_map_denominator(
        self,
    ):
        report = coverage.audit(
            self.root,
            decode=self.root / "decode",
            firmware=self.root / "fw",
            fresh=self.root / "fresh",
            spu_dir=self.root / "spu",
        )
        domains = report["domains"]
        self.assertIsNone(domains["ppu"]["fresh_pseudocode"]["numerator"])
        self.assertIsNone(domains["scripts"]["listing_coverage"]["denominator"])
        self.assertEqual(
            (
                domains["maps"]["geometry"]["numerator"],
                domains["maps"]["geometry"]["denominator"],
            ),
            (None, 8),
        )
        self.assertIsNone(domains["prx"]["firmware_files"])
        self.assertTrue(report["missing_files"])

    def test_ghidra_fresh_files_match_nonempty_entry_addresses(self):
        f = self.root / "work/re/full-pass/decomp"
        snapshot = {"functions_in_program": 2, "c_files": 2, "failed_files": 0}
        put(f / "stats.json", snapshot)
        write(
            f / "ghidra-vs-table.tsv",
            "address\tstatus\n0x1000\tsame\n0x2000\tsame\n0x3000\tmissing-in-ghidra\n",
        )
        fresh = self.root / "fresh"
        put(fresh / "stats.json", snapshot)
        for addr, text in (("1000", "code"), ("2000", ""), ("9999", "extra")):
            write(fresh / "c" / f"0x{addr}.c", text)
        ppu, _ = coverage._native(self.root, fresh, self.ev)
        self.assertEqual(ppu["fresh_pseudocode"]["numerator"], 1)
        self.assertEqual(ppu["fresh_export_check"]["extra_addresses"], 1)

    def test_spu_digest_and_range_counts_bind_each_result_to_a_distinct_embedded_image(
        self,
    ):
        binary = b"12345"
        write(self.root / "work/team/target-0150/EBOOT-0150.elf", binary)
        digest = hashlib.sha256(binary[1:4]).hexdigest()
        path = self.root / "tools/regenerate_spu_manifest.json"
        put(
            path,
            {
                "elf_sha256": hashlib.sha256(binary).hexdigest(),
                "images": [
                    dict(
                        image="job",
                        sha256=digest,
                        file_offset="1",
                        bytes="3",
                        functions=[[0, 4], [4, 8]],
                    )
                ],
            },
        )
        run = self.root / "spu"
        receipt = write(
            run / "batch0/export/job/summary.tsv",
            f"job\t{digest}\t0\t3\t2\t1\t1\t0\t2\t0\t1\t0\t0\n",
        )
        report = coverage._spu_exports(self.root, run, self.ev)
        self.assertEqual(report["elf_image_sha256_verified"], 1)
        self.assertEqual(report["pseudocode"]["numerator"], 1)
        self.assertEqual(report["pseudocode"]["denominator"], 2)
        receipt.write_text(receipt.read_text().replace(digest, "0" * 64))
        with self.assertRaisesRegex(ValueError, "unmatched"):
            coverage._spu_exports(self.root, run, self.ev)

    def test_asset_file_identity_and_tvm3_nonempty_path_match(self):
        body = "source\tpath\tbytes\tsha256\text\n"
        digest = "a" * 64
        first = f"a\ta/scripts/q.tvm3\t10\t{digest}\ttvm3\n"
        second = f"b\tb/scripts/q.tvm3\t10\t{digest}\ttvm3\n"
        path = write(self.root / "all/sha256.tsv", body + first + second)
        rows, assets = coverage._archives(self.root, self.root, self.ev)
        self.assertEqual((assets["path_count"], assets["unique_sha256"]), (2, 1))
        write(self.root / "tvm3/listings/a/scripts/q.txt", "assembly")
        write(self.root / "tvm3/listings/other/scripts/q.txt", "unrelated")
        counts = coverage._scripts(self.root, self.root, rows, self.ev)["listing_coverage"]
        self.assertEqual((counts["numerator"], counts["denominator"]), (1, 2))
        path.write_text(body + first + first)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            coverage._archives(self.root, self.root, coverage.Evidence())

    def test_firmware_requests_and_logged_success_have_distinct_denominators(self):
        fw = self.root / "fw"
        p = write(fw / "sys/external/a.sprx", b"one")
        write(fw / "sys/external/b.sprx", b"two")
        write(
            self.root / "work/team/target-0150/boot-RPCS3.log",
            'sys_prx: Loaded module: "/dev_flash/sys/external/a.sprx"\n'
            'sys_prx: _sys_prx_load_module(path="/dev_flash/sys/external/b.sprx")\n',
        )
        report = coverage._modules(self.root, fw, self.ev)
        self.assertEqual(report["boot_loaded_external"], ["a.sprx"])
        self.assertEqual(len(report["firmware_files"]), 2)
        self.assertEqual(self.ev.files[str(p)]["sha256"], hashlib.sha256(b"one").hexdigest())

    def test_atlas_counts_member_sources_and_distinct_payloads_separately(self):
        lane = self.root / "work/team/resume-20261129/model-atlas"
        base = {
            "archive": "data00",
            "member": "levels/multi/multi02/multi02.ngp",
            "sha256": "a" * 64,
        }
        extra = {
            "archive": "booster01",
            "member": "levels/multi/multi06/multi06.ngp",
            "sha256": "a" * 64,
        }
        for name, asset, kind in [
            ("atlas.json", base, "named_asset_unavailable"),
            ("dlc/dlc-model-atlas.json", extra, "linked"),
        ]:
            put(
                lane / name,
                {"assets": [asset], "model_classes": [dict(model_id=66, status=kind)]},
            )
        models, worlds = coverage._models(self.root, self.ev)
        self.assertEqual((models["members"], models["distinct_payloads"]), (2, 1))
        self.assertEqual(models["linked_model_ids"]["numerator"], 1)
        self.assertEqual(worlds["multi06"]["geometry_sha256"], extra["sha256"])
        self.assertIsNone(worlds["multi09"]["geometry_sha256"])

    def test_foreign_script_or_duplicate_stage_payload_receipt_fails_closed(self):
        lane = self.root / "work/team/resume-20261129"
        target = write(self.root / "eboot.elf", b"primary")
        domains = {"ppu": {"input": self.ev.file(target)}, "rsx": {}}
        dispatch = put(lane / "ghidra-scripts/dispatch.json", {"elf_sha256": "0" * 64})
        with self.assertRaisesRegex(ValueError, "different PPU"):
            coverage._workstreams(self.root, domains, self.ev)
        dispatch.unlink()
        item = {"stage": "FP", "sha256_payload": "f" * 64}
        put(
            lane / "ghidra-rsx/program-index.json",
            {"payloads": [item, item], "captured": []},
        )
        fresh_evidence = coverage.Evidence()
        fresh_evidence.file(target)
        with self.assertRaisesRegex(ValueError, "duplicate stage"):
            coverage._workstreams(self.root, domains, fresh_evidence)

    def test_retail_receipt_requires_present_matching_outputs(self):
        disc = write(self.root / "work/bin/EBOOT.elf", b"disc")
        export = self.root / "disc-run"
        body = write(export / "output/decompiled.json", b"real")
        receipt = {
            "root": str(export),
            "input_sha256": hashlib.sha256(disc.read_bytes()).hexdigest(),
            "functions": 1,
            "thunks": 0,
            "matched_opd": 1,
            "expected_opd": 1,
            "decompile_nonempty": 1,
            "decompile_attempts": 1,
            "decompile_empty": [],
            "files": {
                "decompiled.json": {
                    "bytes": 4,
                    "sha256": hashlib.sha256(body.read_bytes()).hexdigest(),
                }
            },
        }
        put(
            self.root / "work/team/resume-20261129/ghidra-images/disc-export-receipt.json",
            receipt,
        )
        for expected, content in [(1, b"real"), (None, b"fake"), (None, None)]:
            if content is not None:
                body.write_bytes(content)
            else:
                body.unlink()
            domains = {"ppu": {}, "spu": {"embedded_hashes": []}}
            coverage._workstreams(self.root, domains, coverage.Evidence())
            self.assertEqual(domains["ppu"]["retail_disc"]["pseudocode"]["numerator"], expected)

    def test_raw_world_digest_must_match_source(self):
        source = write(self.root / "decode/maps/world.ngp", b"world")
        asset = {
            "archive": "data00",
            "member": "levels/multi/multi02/multi02.ngp",
            "extracted_ngp": "maps/world.ngp",
            "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        }
        put(
            self.root / "work/team/resume-20261129/model-atlas/atlas.json",
            {"assets": [asset], "model_classes": []},
        )
        _, maps = coverage._models(self.root, self.ev, self.root / "decode", self.root / "dlc")
        self.assertEqual(maps["multi02"]["verified_sha256"], asset["sha256"])
        source.write_bytes(b"wrong")
        with self.assertRaisesRegex(ValueError, "world geometry"):
            coverage._models(self.root, coverage.Evidence(), self.root / "decode", self.root / "dlc")

    def test_ancillary_format_paths_and_census_only_executable_have_separate_counts(
        self,
    ):
        install = self.root / "installed"
        trp = write(install / "TROPDIR/NPWR00163_00/TROPHY.TRP", b"trophy")
        sfo = write(install / "PARAM.SFO", b"sfo")
        digest = hashlib.sha256(sfo.read_bytes()).hexdigest()
        put(
            self.root / "decode/loose/check-results.json",
            {
                "results": {
                    digest: {
                        "in_census": False,
                        "kind": "sfo",
                        "paths": [["loose-update", "../PARAM.SFO"]],
                        "bytes": 3,
                    }
                }
            },
        )
        put(
            self.root / "work/re/data-pass/coverage/trophy.json",
            {
                "census_note": {
                    "path": str(trp),
                    "bytes": 6,
                    "sha256": hashlib.sha256(b"trophy").hexdigest(),
                }
            },
        )
        rows = [
            {
                "source": "loose-update",
                "path": "a.cfg",
                "ext": "cfg",
                "bytes": "1",
                "sha256": "a" * 64,
            },
            {
                "source": "loose-update",
                "path": "EBOOT.elf",
                "ext": "elf",
                "bytes": "1",
                "sha256": "b" * 64,
            },
        ]
        formats = {k: {"denominator": 1} for k in ("sfo", "trophy", "cfg")}
        out = coverage._format_scope(self.root, self.root / "decode", rows, formats, self.ev)
        self.assertEqual((out["census_count"], out["common_count"], out["format_count"]), (2, 1, 3))
        self.assertEqual([r["path"] for r in out["census_only"]], ["EBOOT.elf"])
        self.assertTrue(out["fully_hash_verified_extras"])
        sfo.write_bytes(b"new")
        with self.assertRaisesRegex(ValueError, "format-only"):
            coverage._format_scope(self.root, self.root / "decode", rows, formats, coverage.Evidence())

    def test_indirect_lineage_requires_same_caller_and_site(self):
        lane = self.root / "work/team/resume-20261129/ghidra-indirect"
        put(
            lane / "count-summary.json",
            dict(
                scope_functions={"0x10": 1},
                before={"unresolved": 1},
                after={"exact": 1},
            ),
        )
        write(
            lane / "site-ledger.tsv",
            "caller\tsite\tbefore\tafter\n0x10\t0x14\tunresolved CALLIND\texact\n",
        )
        source = write(
            self.root / "work/re/full-pass/decomp/calls.tsv",
            "caller\tsite\tkind\tcallee\n0x10\t0x14\tindirect\t\n0x20\t0x24\tindirect\t\n",
        )
        domains = {"ppu": {}}
        coverage._workstreams(self.root, domains, self.ev)
        result = domains["ppu"]["indirect_site_sample"]["nested_in_targetless_table"]
        self.assertEqual((result["numerator"], result["denominator"]), (1, 2))
        source.write_text(source.read_text().replace("0x10", "0x08"))
        with self.assertRaisesRegex(ValueError, "caller/site lineage"):
            coverage._workstreams(self.root, domains, coverage.Evidence())

    def test_dma_partition_rejects_cross_group_overlap(self):
        source = self.root / "work/team/resume-20261129/ghidra-spu-dma/corpus/coverage.json"
        write(
            self.root / "work/re/full-pass/spu/spu-programs.tsv",
            "id\tclass\n1\tjob\n2\tjob\n9\tfirmware\n",
        )
        receipt = dict(
            complete_field_audit_images=[1],
            partial_field_audit_images=[],
            open_field_audit_images=[2],
            job_images=2,
            raw_command_words=5,
            ghidra_verified_command_words=4,
            explicit_helper_call_sites=2,
            ppu_policy_descriptor_anchors=1,
            verified_against_live_execution=False,
        )
        put(source, receipt)
        self.assertEqual(coverage._dma_corpus(self.root, self.ev)["open_job_ids"], [2])
        put(source, receipt | {"partial_field_audit_images": [2]})
        with self.assertRaisesRegex(ValueError, "partition"):
            coverage._dma_corpus(self.root, coverage.Evidence())

    def test_static_dma_upgrade_pins_baseline_identity_and_has_no_runtime_credit(self):
        lane = self.root / "work/team/resume-20261129"
        corpus = lane / "ghidra-spu-dma/corpus/jobs.tsv"
        write(
            corpus,
            "image_id\timage_sha256\tfield_audit\n1\tfirst\tcomplete\n2\tsecond\topen\n",
        )
        initial = {"complete_job_ids": [1], "partial_job_ids": [], "open_job_ids": [2]}
        self.assertIsNone(coverage._dma_pass2(self.root, initial, coverage.Evidence()))
        directory = lane / "pass2-spu-open"
        source = write(directory / "transfer.tsv", "typed transfer evidence\n")
        row = {
            "image_id": 2,
            "image_sha256": "second",
            "baseline_status": "open",
            "status": "complete",
            "evidence": ["decoded SPU transfer and PPU input"],
            "scope": "static fields",
        }
        receipt = {
            "schema_version": 1,
            "jobs": [row],
            "source_files": [
                {
                    "path": source.name,
                    "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                }
            ],
        }
        path = put(directory / "coverage.json", receipt)
        result = coverage._dma_pass2(self.root, initial, coverage.Evidence())
        self.assertEqual(result["complete_job_ids"], [1, 2])
        self.assertEqual(initial["open_job_ids"], [2])
        self.assertIsNone(result["verified_live"])
        put(path, {**receipt, "jobs": [{**row, "image_sha256": "foreign"}]})
        with self.assertRaisesRegex(ValueError, "frozen image/status"):
            coverage._dma_pass2(self.root, initial, coverage.Evidence())
        put(path, receipt)
        source.write_text("changed after verification")
        with self.assertRaisesRegex(ValueError, "declared SHA-256"):
            coverage._dma_pass2(self.root, initial, coverage.Evidence())

    def test_second_dma_promotion_requires_an_earlier_receipt_for_same_image(self):
        lane = self.root / "work/team/resume-20261129"
        write(
            lane / "ghidra-spu-dma/corpus/jobs.tsv", "image_id\timage_sha256\tfield_audit\n2\timage\topen\n"
        )
        initial = {"complete_job_ids": [], "partial_job_ids": [], "open_job_ids": [2]}

        def receipt(directory, name, before, after):
            base = lane / directory
            evidence = write(base / "source.tsv", "static field trace\n")
            put(
                base / name,
                {
                    "schema_version": 1,
                    "source_files": [
                        {"path": evidence.name, "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest()}
                    ],
                    "jobs": [
                        {
                            "image_id": 2,
                            "image_sha256": "image",
                            "prior_status": before,
                            "status": after,
                            "evidence": ["matching field trace"],
                        }
                    ],
                },
            )

        receipt("pass2-spu-followup", "receipts.json", "partial", "complete")
        with self.assertRaisesRegex(ValueError, "frozen image/status"):
            coverage._dma_pass2(self.root, initial, coverage.Evidence())
        receipt("pass2-spu-open", "coverage.json", "open", "partial")
        result = coverage._dma_pass2(self.root, initial, coverage.Evidence())
        self.assertEqual(result["complete_job_ids"], [2])
        transitions = result["reconciled_image_receipts"][0]["transitions"]
        self.assertEqual(
            [(r["prior_status"], r["status"]) for r in transitions],
            [("open", "partial"), ("partial", "complete")],
        )

    def test_final_dma_requires_independent_full_scope_and_original_command_set(self):
        lane = self.root / "work/team/resume-20261129"
        gs = self.root / "work/team/target-0150/EBOOT-0150.elf"
        payloads = {2: bytes.fromhex("21a001ff21a002ff"), 3: bytes.fromhex("21a003ff")}
        guest = b"stub" + payloads[2] + payloads[3]

        def sha(data):
            return hashlib.sha256(data).hexdigest()

        write(gs, guest)
        records = [(2, 4), (3, 12)]
        write(
            self.root / "work/re/full-pass/spu/spu-programs.tsv",
            "id\tclass\tstored_in\tsize_bytes\tls_base\tsha256\n"
            + "".join(
                f"{job}\tjob\tEBOOT-0150.elf file {off:#x}\t{len(payloads[job])}\t0x4000\t{sha(payloads[job])}\n"
                for job, off in records
            ),
        )
        write(
            lane / "ghidra-spu-dma/corpus/mfc-command-sites.tsv",
            "image_id\tpc_ls\tword\n2\t0x4000\t21a001ff\n2\t0x4004\t21a002ff\n3\t0x4000\t21a003ff\n",
        )
        intermediate = {
            "partial_job_ids": [2, 3],
            "complete_job_ids": [1],
            "completed": {"numerator": 1, "denominator": 3},
        }
        dispatch = {"225_226_union": {"returned": 3}, "225_226_227_union": {"returned": 4}}
        snapshot = put(
            lane / "ghidra-coverage/pass2-dma-22-baseline.json",
            {
                "domains": {
                    "ppu": {"dispatch_evidence": dispatch},
                    "spu": {"pass2_corpus_dma_roles": intermediate},
                }
            },
        )
        folder = lane / "pass2-spu-final"
        evidence = write(folder / "source.tsv", "audit-reviewed evidence")
        proof = {
            "all_transfer_families": True,
            "direction_ea_lsa_size": True,
            "producer_consumer_chain": True,
        }
        rows = [
            dict(
                job=job,
                status="qualified" if job == 2 else "partial",
                image=dict(
                    path=gs.relative_to(self.root).as_posix(),
                    image_offset=off,
                    file_sha256=sha(guest),
                    file_bytes=len(guest),
                    extent_bytes=len(payloads[job]),
                    extent_sha256=sha(payloads[job]),
                ),
                verified_mfc_sites=[0x4000, "0x4004"] if job == 2 else [0x4000],
                field_proof=proof | {"producer_consumer_chain": job == 2},
                source_anchors=["original SPU word"],
                consumer_anchors=["bound output"] if job == 2 else [],
                receipts=[dict(path=evidence.name, sha256=sha(evidence.read_bytes()))],
            )
            for job, off in records
        ]
        f = put(folder / "audit-qualification.json", {"schema_version": 1, "jobs": rows})
        with patch.object(coverage, "FROZEN_DMA_INTERMEDIATE_SHA256", sha(snapshot.read_bytes())):
            result = coverage._dma_final(self.root, intermediate, dispatch, coverage.Evidence())
            self.assertEqual(result["qualified_new_job_ids"], [2])
            self.assertEqual(result["partial_job_ids"], [3])
            self.assertEqual(result["completed"]["numerator"], 2)
            self.assertEqual(result["intermediate_completed"], 1)
            self.assertIsNone(result["verified_live"])
            pending = {**rows[1], "receipts": [], "field_proof": dict.fromkeys(proof, False)}
            put(f, {"schema_version": 1, "jobs": [rows[0], pending]})
            result = coverage._dma_final(self.root, intermediate, dispatch, coverage.Evidence())
            self.assertEqual(result["awaiting_audit_job_ids"], [3])
            self.assertEqual([row["job"] for row in result["auditor_reviewed_jobs"]], [2])
            put(f, {"schema_version": 1, "jobs": [{**rows[0], "verified_mfc_sites": [0x4000]}]})
            with self.assertRaisesRegex(ValueError, "full field and command evidence"):
                coverage._dma_final(self.root, intermediate, dispatch, coverage.Evidence())
            with self.assertRaisesRegex(
                ValueError, "exact intermediate count and authenticated dispatch unions"
            ):
                coverage._dma_final(
                    self.root, intermediate, {**dispatch, "225_226_227_union": {}}, coverage.Evidence()
                )

    def test_aircraft_bracket_identity_requires_two_distinct_live_pilot_seats(self):
        players = [
            dict(
                slot=i,
                pad_port=i,
                network_slot=i,
                pawn_id=i + 10,
                health=150,
                alive=True,
                mounted=True,
                state="present",
                vehicle={"role": 0, "model_id": i + 64, "seat_id": i + 20, "vehicle_id": i + 30},
            )
            for i in (0, 1)
        ]
        sample = {"round_phase": 11, "round_live": True, "players": players}
        self.assertEqual(
            coverage._aircraft_identity(sample), ((0, 0, 0, 10, 30, 20, 64), (1, 1, 1, 11, 31, 21, 65))
        )
        players[1]["vehicle"]["vehicle_id"] = 30
        self.assertIsNone(coverage._aircraft_identity(sample))
        players[1]["vehicle"]["vehicle_id"] = 31
        players[1]["vehicle"]["role"] = 1
        self.assertIsNone(coverage._aircraft_identity(sample))

    def test_frozen_snapshot_comparison_preserves_prior_scopes(self):
        path = self.root / "work/team/resume-20261129/ghidra-coverage/pass2-baseline.json"
        ppu = {
            "mechanical_role_overlays": {"first_pass": 2},
            "dispatch_evidence": {"225_226_union": {"pairs": 4}},
        }
        spu = {"corpus_dma_roles": {"complete_job_ids": [1]}}
        frozen = put(
            path,
            {
                "domains": {"ppu": ppu, "spu": spu},
                "source_files": {"f": {}},
                "missing_files": [],
            },
        )
        digest = hashlib.sha256(frozen.read_bytes()).hexdigest()
        with patch.object(coverage, "FROZEN_PASS2_SHA256", digest):
            current = {"ppu": {**ppu, "pass2_roles": {"new": 3}}, "spu": spu}
            verified = coverage._check_pass2_baseline(self.root, current, coverage.Evidence())
            self.assertIn("historical_dispatch_union", verified["equal_sections"])
            self.assertIn("historical_bookmark_readback", verified["unavailable_sections"])
            current["ppu"]["mechanical_role_overlays"] = {"first_pass": 3}
            with self.assertRaisesRegex(ValueError, "frozen baseline section: historical_roles"):
                coverage._check_pass2_baseline(self.root, current, coverage.Evidence())

    def test_partial_dispatch_receipts_leave_live_outcomes_unknown(self):
        path = self.root / "run-225-manifest.json"
        put(path, {"version": 1})
        report = coverage._edge_captures(self.root, None, path, self.ev)
        self.assertEqual(report["225"]["status"], "awaiting_closed_capture")
        self.assertIsNone(report["225"]["stage_counts"])

    def test_two_closed_runs_union_only_matching_build_and_targetless_sites(self):
        path = self.root / "work/re/full-pass/decomp/calls.tsv"
        write(path, "kind\tsite\tcallee\nindirect\t0x10\t\nindirect\t0x20\t\n")
        captured_hosts = {"225": "same", "226": "same"}

        def observed(root, run, receipt, guest, calls, baseline, static_sites, out, evidence):
            if run not in captured_hosts:
                return None
            out.update(
                guest_sha256="guest",
                exe_sha256=captured_hosts[run],
                prepared_sha256="prep",
                site_map_sha256="map",
                link_map_sha256="link",
                trace_sha256=run,
            )
            sites = {0x10, 0x30} if run == "225" else {0x10, 0x20, 0x30}
            pairs = {(site, 0x100) for site in sites}
            phases = ("attempted", "resolved", "invoked", "returned")
            return {p: sites for p in phases}, {p: pairs for p in phases}, pairs

        with patch.object(coverage, "_authenticated_capture", side_effect=observed):
            initial = coverage._edge_captures(self.root, None, None, self.ev)
            result = initial["225_226_union"]["phases"]["returned"]
            self.assertIsNone(initial["225_226_227_union"])
            self.assertEqual(result["targetless_sites"]["numerator"], 2)
            self.assertEqual(
                (
                    result["unique_pairs"],
                    result["extra_pairs_in_226"],
                    result["shared_pairs"],
                ),
                (3, 1, 2),
            )
            captured_hosts["226"] = "foreign"
            with self.assertRaisesRegex(ValueError, "same executable"):
                coverage._edge_captures(self.root, None, None, coverage.Evidence())

    def test_run_227_adds_only_distinct_sites_and_preserves_two_run_union(self):
        calls = self.root / "work/re/full-pass/decomp/calls.tsv"
        write(
            calls,
            "kind\tsite\tcallee\nindirect\t0x10\t\nindirect\t0x20\t\nindirect\t0x40\t\n",
        )
        pairs = {
            "225": {(0x10, 0x100), (0x30, 0x100)},
            "226": {(0x10, 0x100), (0x20, 0x100)},
        }
        phases = ("attempted", "resolved", "invoked", "returned")
        trace = {"225": "one", "226": "two", "227": "three"}

        def observed(root, run, receipt, guest, calls, baseline, static_sites, out, evidence):
            if run not in pairs:
                return None
            out.update(
                guest_sha256="guest",
                exe_sha256="host",
                prepared_sha256="prepare",
                site_map_sha256="sites",
                link_map_sha256="link",
                trace_sha256=trace[run],
            )
            sites = {site for site, _ in pairs[run]}
            return (
                {p: sites for p in phases},
                {p: pairs[run] for p in phases},
                pairs[run],
            )

        with patch.object(coverage, "_authenticated_capture", side_effect=observed):
            historic = coverage._edge_captures(self.root, None, None, coverage.Evidence())["225_226_union"]
            pairs["227"] = {(0x10, 0x100), (0x10, 0x200), (0x40, 0x100), (0x30, 0x200)}
            outcome = coverage._edge_captures(self.root, None, None, coverage.Evidence())
            self.assertEqual(outcome["225_226_union"], historic)
            returned = outcome["225_226_227_union"]["phases"]["returned"]
            self.assertEqual(returned["targetless_sites"]["numerator"], 3)
            self.assertEqual(returned["new_targetless_sites_in_227"], 1)
            self.assertEqual(returned["shared_targetless_sites_with_227"], 1)
            self.assertEqual(returned["new_site_target_pairs_in_227"], 3)
            self.assertEqual(returned["unique_site_target_pairs"], 6)
            self.assertIsNone(outcome["225_226_227_union"]["memory_access_coverage"])
            trace["227"] = trace["226"]
            with self.assertRaisesRegex(ValueError, "distinct captures"):
                coverage._edge_captures(self.root, None, None, coverage.Evidence())

    def test_authenticated_capture_compares_native_rows_and_the_correct_build(self):
        lane = self.root / "work/team/resume-20261129/ghidra-runtime-edges"
        guest = write(self.root / "work/team/target-0150/EBOOT-0150.elf", b"guest")
        exe = write(self.root / "host", b"host")
        link_map = write(self.root / "map", b"link symbols")
        calls = write(
            self.root / "work/re/full-pass/decomp/calls.tsv",
            "kind\tsite\tcallee\nindirect\t0x14\t\n",
        )
        sites = write(self.root / "sites.tsv", "site\tghidra_caller\n0x14\t0x10\n0x24\t0x20\n")

        def sha(file):
            return hashlib.sha256(file.read_bytes()).hexdigest()

        prepared = put(
            self.root / "prepared.json",
            dict(
                elf_sha256=sha(guest),
                site_map_sha256=sha(sites),
                calls_sha256=sha(calls),
                descriptor_control_site="0x24",
                instrumented_sites=2,
                placements=2,
            ),
        )
        stages = ("attempted", "resolved", "invoked", "returned")
        records = [
            dict(
                schema=1,
                kind="indirect_coverage",
                seq=i,
                attempt_id=5,
                thread_id=2,
                site=0x14,
                raw_target=0x40,
                resolved_target=None if phase == "attempted" else 0x40,
                phase=phase,
            )
            for i, phase in enumerate(stages, 1)
        ]
        footer = dict(
            schema=1,
            kind="indirect_coverage_summary",
            retained=4,
            phases={p: {"written": 1} for p in stages},
        )
        trace = write(
            self.root / "trace.jsonl",
            "\n".join(json.dumps(v) for v in [*records, footer]) + "\n",
        )
        receipt = dict(
            version=1,
            image_sha256=sha(guest),
            artifact=str(trace),
            trace_sha256=sha(trace),
        )
        for key, file in (
            ("exe", exe),
            ("map", link_map),
            ("prepared", prepared),
            ("site_map", sites),
        ):
            receipt.update({key: str(file), key + "_sha256": sha(file)})
        manifest = put(lane / "run-225-manifest.json", receipt)
        put(
            lane / "run-225-summary.json",
            dict(
                verified_trace_sha256=sha(trace),
                source_summary=footer,
                persisted_phase_rows={p: 1 for p in stages},
                unique_returned_edges=1,
                observed_ghidra_raw_sites=1,
                returned_ghidra_raw_sites=1,
            ),
        )
        write(
            lane / "run-225-linked-sites.tsv",
            "site\tcaller\thost_call_va\tguest_opcode\n0x14\t0x10\t0xff10\t0x4E800421\n",
        )
        cols = "image_sha256 exe_sha256 trace_sha256 site raw_target resolved_target phase line seq attempt_id thread_id".split()
        lines = ["\t".join(cols)]
        for item in records:
            vals = [
                sha(guest),
                sha(exe),
                sha(trace),
                "0x14",
                "0x40",
                "0x40" if item["resolved_target"] else "",
                item["phase"],
                str(item["seq"]),
                str(item["seq"]),
                "5",
                "2",
            ]
            lines.append("\t".join(vals))
        verified = write(lane / "run-225-authenticated-phases.tsv", "\n".join(lines) + "\n")
        result = coverage._edge_captures(self.root, None, manifest, self.ev)["225"]
        self.assertEqual(
            (
                result["denominator_targetless_sites"],
                result["stage_counts"]["returned"],
            ),
            (1, 1),
        )
        self.assertIsNone(result["stage_counts"]["accessed"])
        verified.write_text(verified.read_text().replace("0x40\t0x40\treturned", "0x40\t0x80\treturned"))
        with self.assertRaisesRegex(ValueError, "native trace"):
            coverage._edge_captures(self.root, None, manifest, coverage.Evidence())

    def test_two_player_phase_window_requires_every_flip_and_both_native_slots(self):
        players = [dict(slot=i, state="present", alive=True, health=150) for i in (0, 1)]
        samples = [
            dict(kind="sample", flip=i, round_phase=11, round_live=True, players=players) for i in range(3)
        ]
        checkpoints = [
            dict(
                utc=str(i),
                trace_seq=i,
                actor_before={"flip": i},
                actor_after={"flip": i},
            )
            for i in (0, 2)
        ]
        events = [
            dict(
                kind="indirect_coverage",
                phase="returned",
                seq=i,
                site=12,
                resolved_target=16,
            )
            for i in (1, 2)
        ]

        def source(name, items):
            p = write(self.root / name, "".join(json.dumps(r) + "\n" for r in items))
            return {
                "path": str(p),
                "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
            }

        record = dict(
            phase_checkpoints=source("markers", checkpoints),
            observer_file=source("samples", samples),
            trace=source("events", events),
            two_player_brackets=[
                dict(
                    from_utc="0",
                    to_utc="2",
                    from_flip=0,
                    to_flip=2,
                    seq_exclusive=0,
                    seq_inclusive=2,
                    all_flips_two_live=3,
                    rows=2,
                    targetless_per_phase={
                        "returned": {
                            "sites": 1,
                            "pairs": 1,
                            "new_sites_vs225": 1,
                            "new_pairs_vs225": 1,
                        }
                    },
                )
            ],
        )
        path = put(self.root / "receipt.json", record)
        run = {"trace_sha256": record["trace"]["sha256"]}
        prior = ({"returned": set()}, {"returned": set()})
        self.assertEqual(
            len(coverage._two_player_brackets(path, run, prior, {12}, coverage.Evidence())["windows"]),
            1,
        )
        record["observer_file"] = source("samples", [samples[0], samples[2]])
        put(path, record)
        with self.assertRaisesRegex(ValueError, "uninterrupted"):
            coverage._two_player_brackets(path, run, prior, {12}, coverage.Evidence())

    def test_spu_missing_snapshot_and_overlapping_ranges(self):
        path = self.root / "tools/regenerate_spu_manifest.json"
        unit = dict(image="job", sha256="a" * 64, functions=[[0, 8], [8, 12]])
        put(path, {"images": [unit]})
        result = coverage._spu_exports(self.root, self.root / "absent", self.ev)
        self.assertIsNone(result["undecoded_words"])
        unit["functions"][1][0] = 4
        put(path, {"images": [unit]})
        with self.assertRaisesRegex(ValueError, "overlapping"):
            coverage._spu_exports(self.root, self.root / "absent", coverage.Evidence())


if __name__ == "__main__":
    unittest.main()
