"""Compare every fixed singleton generated in Makoto against a stock original World."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "runtime_catalog"))
from compare import fields, value


def originals(probe):
    with tempfile.TemporaryDirectory(prefix="genesis-defaults-") as tmp:
        output = Path(tmp) / "originals"
        subprocess.run([probe, output], check=True, env={**os.environ, "PATH": ""})
        data = output.read_bytes()
    pos = 0
    originals = {}
    while pos < len(data):
        key_len = data[pos]
        size = int.from_bytes(data[pos + 1:pos + 3], "little")
        pos += 3
        key = data[pos:pos + key_len].decode()
        pos += key_len
        assert key not in originals and pos + size <= len(data)
        originals[key] = data[pos:pos + size]
        pos += size
    assert len(originals) == 29
    return originals


def compare(originals, wire):
    assert wire[:4] == b"NRT0" and len(wire) == 40 + int.from_bytes(wire[23:31], "little")
    _, table = fields(wire[40:])
    actual = {}
    for row in fields(table[8:]):
        field_id, kind, key, digest = fields(row)
        name = next(fields(field_id)).decode()
        if name in originals:
            assert name not in actual and kind == (1).to_bytes(4, "little") and key == bytes(1)
            actual[name] = digest
    assert actual.keys() == originals.keys()
    for name, data in originals.items():
        assert actual[name] == value(data), name


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--kamotsu", type=Path, required=True)
    p.add_argument("--typed", type=Path, required=True,
                   help="genesis-originals directory from the stock CertifiedTestChain exporter")
    p.add_argument("worlds", type=Path, nargs="+")
    args = p.parse_args()
    subprocess.run([args.kamotsu.resolve(), "--package", HERE, "build"], check=True)
    built = originals(HERE / "target/debug/check_genesis_defaults")
    typed = list(args.typed.glob("*/cell.bare"))
    assert len(typed) >= 12
    for path in typed:
        assert built["world." + path.parent.name] == path.read_bytes(), path
    for path in args.worlds:
        compare(built, path.read_bytes())
    print(f"{len(built)} singleton commitments in {len(args.worlds)} complete Worlds and "
          f"{len(typed)} typed originals matched Rust.")


if __name__ == "__main__":
    main()
