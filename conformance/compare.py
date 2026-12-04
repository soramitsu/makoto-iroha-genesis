"""Check ordered genesis rosters and original proofs with Iroha's stock block decoder."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
VALID = {"four": 4, "seven": 7, "ten": 10, "thirty-one": 31, "timed-members": 4}
UNAUTHORIZED = {"foreign-header", "wrong-slot", "mixed-issuers", "ordinary-domain", "extra-header-signature"}
INVALID = {"zero", "three", "five", "thirty-two", "duplicate",
           "unrelated-pop", "invalid-key-type", "truncated-pop"}


def rust_reference(root, output):
    events = subprocess.check_output(["cargo", "build", "--locked", "--lib", "-p",
                                      "iroha_genesis", "--message-format=json"], cwd=root)
    required = {"iroha_genesis", "iroha_data_model", "iroha_crypto", "iroha_model_base", "iroha_sumeragi", "norito", "hex"}
    artifacts = {}
    for line in events.splitlines():
        event = json.loads(line)
        name = event.get("target", {}).get("name")
        if event["reason"] == "compiler-artifact" and name in required:
            for path in event["filenames"]:
                if path.endswith(".rlib"):
                    artifacts[name] = Path(path)
    command = ["rustc", "--edition=2024", HERE / "reference.rs", "-o", output,
               "-L", "dependency=" + str(artifacts["iroha_data_model"].parent)]
    for name in sorted(required):
        command += ["--extern", f"{name}={artifacts[name]}"]
    subprocess.run(command, cwd=root, check=True)
    return output


def run(cmd):
    return subprocess.run(cmd, env={**os.environ, "PATH": ""}, capture_output=True)


def compare(rust, peer, path, expect):
    pin = hashlib.sha256(path.read_bytes()).hexdigest()
    reference = run([rust, path])
    native = run([peer, path, pin])
    if native.returncode != reference.returncode or native.stdout != reference.stdout:
        raise ValueError(f"Rust/Makoto difference at {path.name} ({reference.returncode}, {native.returncode})")
    if expect == 0:
        if native.returncode != 2 or native.stdout:
            raise ValueError(f"malformed roster accepted at {path.name}")
        return
    lines = native.stdout.splitlines()
    if native.returncode or len(lines) < 2:
        raise ValueError(f"could not open {path.name}")
    count = int(lines[0])
    if len(lines) != count + 2 or len(bytes.fromhex(lines[1].decode())) != 32 or (expect and count != expect):
        raise ValueError(f"header or seat count differs at {path.name}")
    seats = [bytes.fromhex(row.decode()) for row in lines[2:]]
    if any(len(row) != 144 for row in seats) or seats != sorted(seats):
        raise ValueError(f"original key/PoP shape or order differs at {path.name}")
    wrong = run([peer, path, ("0" if pin[0] != "0" else "1") + pin[1:]])
    if wrong.returncode != 2 or wrong.stdout:
        raise ValueError("foreign content digest accepted")
    print(f"{path.name}: identical header and all {count} key/PoP pairs, foreign digest refused")


def check_issuer(rust, peer, path, key, expected):
    pin = hashlib.sha256(path.read_bytes()).hexdigest()
    ref = run([rust, path, key])
    actual = run([peer, path, pin, key])
    if (actual.returncode, actual.stdout) != (ref.returncode, ref.stdout):
        raise ValueError(f"issuer comparison differs at {path.name}: {actual.returncode}, {ref.returncode}")
    if expected != (actual.returncode == 0) or (not expected and actual.stdout):
        raise ValueError(f"unexpected issuer decision at {path.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iroha", type=Path, required=True)
    parser.add_argument("--kamotsu", type=Path, required=True)
    parser.add_argument("--rust-reference", type=Path)
    parser.add_argument("--real-genesis", type=Path, action="append", default=[])
    args = parser.parse_args()
    subprocess.run([args.kamotsu.resolve(), "--package", HERE, "build"], check=True)
    peer = HERE / "target/debug/genesis_roster_probe"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        rust = args.rust_reference.resolve() if args.rust_reference else rust_reference(args.iroha.resolve(), tmp/"rust")
        cases = tmp / "cases"
        subprocess.run([rust, "--fixtures", cases], check=True)
        assert {f.stem for f in cases.iterdir()} == set(VALID) | INVALID | UNAUTHORIZED
        public = run([rust, "--fixture-issuer", cases/"four.nrt"]).stdout.decode().strip()
        assert len(public) == 64
        for path in sorted(cases.iterdir()):
            compare(rust, peer, path, 4 if path.stem in UNAUTHORIZED else VALID.get(path.stem, 0))
            check_issuer(rust, peer, path, public, path.stem in VALID)
        for path in args.real_genesis:
            compare(rust, peer, path, None)
            issuer = run([rust, "--fixture-issuer", path]).stdout.decode().strip()
            assert len(issuer) == 64
            check_issuer(rust, peer, path, issuer, True)
            check_issuer(rust, peer, path, "00"*32, False)
        for path in args.real_genesis:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            issuer = run([rust, "--fixture-issuer", path]).stdout.decode().strip()
            reference = run([rust, "--original-epoch", path])
            derived = run([peer, path, digest, issuer, "g"])
            assert reference.returncode == derived.returncode == 0 and derived.stdout == reference.stdout, (path, derived, reference)
            framed = run([rust, "--original-epoch-frame", path])
            encoded = run([peer, path, digest, issuer, "f"])
            assert framed.returncode == encoded.returncode == 0 and framed.stdout == encoded.stdout, path
            short = run([peer, path, digest, issuer, "s"])
            assert short.returncode == 2 and not short.stdout, path
            print(f"{path}: stock signed genesis context, last height and canonical frame matched; undersized output refused")
        for name in ("four", "seven", "ten", "thirty-one", "timed-members"):
            path = cases / (name + ".nrt")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            for mode in ("p", "n"):
                ref = run([rust, "--projection", path, mode])
                projection = run([peer, path, digest, public, mode])
                assert ref.returncode == projection.returncode == 0 and ref.stdout == projection.stdout, (name, mode, ref, projection)
        print("Matched 10 stock permissioned and NPoS generation-zero context IDs, up to 31 seats.")
        canonical = (cases / "four.nrt").read_bytes()
        for name, data in (("truncated", canonical[:-1]), ("extra", canonical + b"x"),
                           ("changed-version", bytes([255]) + canonical[1:]),
                           ("changed-crc", canonical[:32] + bytes([canonical[32]^1]) + canonical[33:])):
            path = tmp / (name + ".nrt")
            path.write_bytes(data)
            compare(rust, peer, path, 0)
        original = cases / "four.nrt"
        expected = run([rust, original, public])
        assert expected.returncode == 0
        data = bytearray(original.read_bytes())
        # A new canonical outer CRC makes the changed header signature structurally readable.
        body = len(data) - int.from_bytes(data[24:32], "little")
        assert body >= 41
        field_at = body + 1
        assert int.from_bytes(data[field_at:field_at+8], "little") == 1
        data[field_at+8+1+9+1+8] ^= 1
        data[32:40] = crc64(data[body:]).to_bytes(8, "little")
        resigned = tmp / "altered-header-signature.nrt"
        resigned.write_bytes(data)
        compare(rust, peer, resigned, 4)
        check_issuer(rust, peer, resigned, public, False)
    print(f"{len(VALID)+len(UNAUTHORIZED)} accepted and {len(INVALID)+4} refused stock roster fixtures, plus {len(args.real_genesis)} original genesis files.")
    print("Pinned-issuer verification matched Rust for every roster fixture, five unauthorized signature/domain cases and an altered header signature.")


def crc64(data):
    value = (1 << 64) - 1
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = (value >> 1) ^ (0xc96c5795d7870f42 if value & 1 else 0)
    return value ^ ((1 << 64) - 1)


if __name__ == "__main__":
    main()
