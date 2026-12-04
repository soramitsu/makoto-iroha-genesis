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
INVALID = {"zero", "three", "five", "thirty-two", "duplicate",
           "unrelated-pop", "invalid-key-type", "truncated-pop"}


def rust_reference(root, output):
    events = subprocess.check_output(["cargo", "build", "--locked", "--lib", "-p",
                                      "iroha_genesis", "--message-format=json"], cwd=root)
    required = {"iroha_genesis", "iroha_data_model", "iroha_crypto", "iroha_model_base", "hex"}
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
        assert {f.stem for f in cases.iterdir()} == set(VALID) | INVALID
        for path in sorted(cases.iterdir()):
            compare(rust, peer, path, VALID.get(path.stem, 0))
        for path in args.real_genesis:
            compare(rust, peer, path, None)
        canonical = (cases / "four.nrt").read_bytes()
        for name, data in (("truncated", canonical[:-1]), ("extra", canonical + b"x"),
                           ("changed-version", bytes([255]) + canonical[1:]),
                           ("changed-crc", canonical[:32] + bytes([canonical[32]^1]) + canonical[33:])):
            path = tmp / (name + ".nrt")
            path.write_bytes(data)
            compare(rust, peer, path, 0)
    print(f"{len(VALID)} accepted and {len(INVALID)+4} refused stock fixtures, plus {len(args.real_genesis)} original genesis files.")


if __name__ == "__main__":
    main()
