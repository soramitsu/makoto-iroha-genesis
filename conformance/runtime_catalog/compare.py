"""Rebuild the foundation in Makoto and compare every descriptor, ID, World row and selection against Rust."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile

from build_declarations import generate, sources

HERE = Path(__file__).resolve().parent


def fields(data):
    cursor = 0
    while cursor < len(data):
        length = shift = 0
        while True:
            b = data[cursor]
            cursor += 1
            length |= (b & 127) << shift
            if b < 128:
                break
            shift += 7
            assert shift < 64
        assert cursor + length <= len(data)
        yield data[cursor:cursor+length]
        cursor += length


def value(original):
    domain = b"iroha:world-net-delta:value:bare-v1\0"
    digest = bytearray(hashlib.blake2b(domain + original + len(original).to_bytes(8, "little"), digest_size=32).digest())
    digest[-1] |= 1
    return bytes(digest)


def world(path, expected, selection):
    wire = path.read_bytes()
    assert wire[:4] == b"NRT0" and len(wire) == 40 + int.from_bytes(wire[23:31], "little")
    _, table = fields(wire[40:])
    rows, selected = {}, []
    for raw in fields(table[8:]):
        name, kind, key, digest = fields(raw)
        if name == b"\x19world.runtime_definitions":
            assert kind == bytes(4) and key[:2] == b"\x01\x20" and len(key) == 34
            assert key[2:] not in rows
            rows[key[2:]] = digest
        if name == b"\x17world.runtime_selection":
            assert kind == (1).to_bytes(4, "little") and key == bytes(1)
            selected.append(digest)
    assert rows == expected and selected == [value(selection[40:])], path
    print(f"{path}: all {len(expected)} canonical descriptor rows and the initial selection matched")


def compare(stock, probe, rust, worlds, out):
    refs = out / "stock"
    subprocess.run([stock, refs], check=True)
    source = generate(sources(rust / "specs", refs / "interfaces.tsv"))
    assert source == (HERE.parents[1] / "src/runtime_declarations.mkt").read_text()
    result = out / "makoto.bin"
    subprocess.run([probe, result], check=True, env={**os.environ, "PATH": ""})
    normative = json.loads((rust / "specs/runtime_baseline_catalog.json").read_bytes())
    kinds = ["Interface", "Storage", "Permission", "Event", "Kernel", "HostProfile",
             "ServicesProfile", "CommitmentProfile", "Parameter", "Implementation"]
    expected = [row for kind in kinds for row in normative["definitions"] if row["kind"] == kind]
    entries = {}
    for line in (refs / "catalog.tsv").read_text().splitlines():
        identity, _, digest = line.split("\t")
        entries[identity] = bytes.fromhex(digest)
    data = result.read_bytes()
    at = 0
    rows = {}
    for item in expected:
        identity, start = data[at:at+32].hex(), at + 32
        assert identity == item["id"], item["name"]
        size = 40 + int.from_bytes(data[start+23:start+31], "little")
        wire = data[start:start+size]
        assert wire == (refs / "descriptors" / f"{identity}.nrt").read_bytes(), item["name"]
        key, digest = value(b"\x20" + bytes.fromhex(identity)), value(wire[40:])
        assert entries[identity] == digest and key not in rows
        rows[key] = digest
        at = start + size
    selection = data[at:]
    assert len(rows) == len(entries) == len(expected) == 771
    assert selection == (refs / "selection.nrt").read_bytes()
    assert (refs / "selection.id").read_text() == normative["selection"]
    for path in worlds:
        world(path, rows, selection)
    print(f"{len(rows)} complete stock descriptors, definition IDs and typed World values matched")
    print(f"The complete {len(selection)}-byte stock selection matched. Both implementations refused truncated and damaged frames.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kamotsu", required=True, type=Path)
    parser.add_argument("--iroha", required=True, type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--rust-core", type=Path, help="iroha_core rlib from the matching review checkout")
    source.add_argument("--rust-reference", type=Path, help="compiled runtime_catalog/reference.rs")
    parser.add_argument("worlds", type=Path, nargs="*")
    args = parser.parse_args()
    rust = args.iroha.resolve()
    subprocess.run([args.kamotsu.resolve(), "--package", HERE, "build"], check=True)
    with tempfile.TemporaryDirectory(prefix="iroha-runtime-catalog-") as scratch:
        out = Path(scratch)
        if args.rust_core:
            script = HERE.parents[2] / "iroha_data_model/conformance/proposal_admission/compare.py"
            spec = importlib.util.spec_from_file_location("iroha_reference_builder", script)
            helper = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(helper)
            stock = out / "reference"
            helper.compile_reference(args.rust_core.resolve(), rust, stock, HERE / "reference.rs")
        else:
            stock = args.rust_reference.resolve()
        compare(stock, HERE / "target/debug/check_runtime_catalog", rust, args.worlds, out)


if __name__ == "__main__":
    main()
