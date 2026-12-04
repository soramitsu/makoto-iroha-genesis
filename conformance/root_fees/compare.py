"""Compare signed Global genesis monetary policies and their complete Norito frames."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def reference(iroha, output):
    """Link the small fixture generator to Cargo's selected Rust owners."""
    events = subprocess.check_output(
        ["cargo", "build", "--locked", "--lib", "-p", "iroha_genesis", "--message-format=json"],
        cwd=iroha,
    )
    required = {"iroha_genesis", "iroha_crypto", "iroha_data_model", "norito"}
    libraries = {}
    for line in events.splitlines():
        entry = json.loads(line)
        name = entry.get("target", {}).get("name")
        if entry["reason"] == "compiler-artifact" and name in required:
            for filename in entry["filenames"]:
                if filename.endswith(".rlib"):
                    libraries[name] = Path(filename)
    assert libraries.keys() == required
    flags = [flag for name, path in sorted(libraries.items()) for flag in ("--extern", f"{name}={path}")]
    subprocess.run(
        ["rustc", "--edition=2024", HERE / "reference.rs", *flags, "-L",
         f"dependency={libraries['norito'].parent}", "-o", output], check=True,
    )
    return output


def invoke(args):
    return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=180)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def compare(args, work):
    rust = args.rust_reference or reference(args.iroha, work / "reference")
    if args.native_probe:
        peer = args.native_probe
    else:
        package = work / "probe"
        (package / "src").mkdir(parents=True)
        (package / "src/main.mkt").write_bytes((HERE / "driver.mkt").read_bytes())
        libs = HERE.parents[2]
        (package / "Kamotsu.toml").write_text(
            '[package]\nname="fee_probe"\nversion="0.1.0"\nedition="2027"\n'
            '[toolchain]\nmakoto="0.1.0"\n[capabilities]\nio=true\n[dependencies]\n'
            + "".join(f'{n}={{path={json.dumps(os.path.relpath(libs/n, package))}}}\n'
                      for n in ("iroha_genesis", "norito"))
        )
        subprocess.run([args.kamotsu, "--package", package, "build"], check=True)
        peer = package / "target/debug/fee_probe"
    trust = work / "trust"
    cases = 0

    def native(file, mode, expected=None):
        nonlocal cases
        result = invoke([peer, file, trust, str(mode)])
        if expected is None:
            assert result.returncode == 2 and not result.stdout, (file.name, mode, result)
        else:
            assert result.returncode == 0, (file.name, mode, result)
            assert bytes(map(int, result.stdout.splitlines())) == expected, (file.name, mode)
        cases += 1

    def signed(file, issuer, accepted, label):
        out = work / label
        out.mkdir()
        data = file.read_bytes()
        pin = hashlib.sha256(data).digest()
        trust.write_bytes(pin + issuer)
        result = invoke([rust, file, out])
        assert result.returncode == (0 if accepted else 2), (label, result)
        original = (out / "fees.json").read_bytes() if accepted else (b"{}" if label == "malformed" else None)
        frame = (out / "fees.nrt").read_bytes() if accepted else None
        native(file, 0, original)
        native(file, 1, frame)
        if not accepted:
            return
        native(out / "fees.json", 2, frame)
        native(file, 3)  # The driver supplies an undersized frame buffer.
        native(file, 4)  # Use a different I105 network discriminant.
        for foreign in (bytes([pin[0] ^ 1]) + pin[1:] + issuer, pin + bytes(32)):
            trust.write_bytes(foreign)
            native(file, 0)
            native(file, 1)
        damaged = out / "damaged.nrt"
        damaged.write_bytes(data[:-1])
        trust.write_bytes(hashlib.sha256(damaged.read_bytes()).digest() + issuer)
        native(damaged, 1)

    for i, original in enumerate(args.real_genesis):
        staged = work / f"reference-{i}"
        staged.mkdir()
        subprocess.run([rust, original, staged], check=True)
        signed(original, (staged / "issuer.raw").read_bytes(), True, f"original-{i}")

    fixtures = work / "fixtures"
    fixtures.mkdir()
    subprocess.run([rust, "--fixtures", args.real_genesis[0], fixtures], check=True)
    issuer = (fixtures / "issuer.raw").read_bytes()
    for name in ("copy", "missing", "duplicate", "malformed", "rates", "exemptions", "swapped"):
        signed(fixtures / (name + ".nrt"), issuer, name not in ("missing", "duplicate", "malformed"), name)

    raw = json.loads((work / "exemptions/fees.json").read_bytes())
    exemptions = raw["successful_claim_fee_exempt_authorities"]
    assert len(exemptions) == 2
    alt = work / "alternate.json"
    encoded = work / "alternate.nrt"

    def policy(data, valid):
        alt.write_bytes(data)
        result = invoke([rust, "--policy", alt, encoded])
        assert result.returncode == (0 if valid else 2), (data, result)
        native(alt, 2, encoded.read_bytes() if valid else None)

    for value in ("0", "1", "127", "128", "255", "256", str(2**511 - 1), "0." + "0"*27 + "1"):
        policy(canonical({**raw, "base_fee": value}), True)
    for key in raw:
        policy(canonical({k: v for k, v in raw.items() if k != key}), False)
    for patch in ({"unknown": 0}, {"fee_asset_id": "invalid"}, {"fee_sink_account_id": "invalid"},
                  {"sponsor_vault_custody_account_id": "invalid"}, {"base_fee": "-1"},
                  {"base_fee": str(2**511)}, {"base_fee": "0." + "0"*28 + "1"},
                  {"successful_claim_fee_exempt_authorities": list(reversed(exemptions))},
                  {"successful_claim_fee_exempt_authorities": [exemptions[0], exemptions[0]]}):
        policy(canonical({**raw, **patch}), False)
    for length in (0, 1, len(canonical(raw)) - 1):
        policy(canonical(raw)[:length], False)
    print(f"{cases} native comparisons passed using {len(args.real_genesis)} original signed Global genesis blocks, seven independently re-signed fixtures and stock typed policies.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("iroha", "kamotsu", "rust-reference", "native-probe"):
        parser.add_argument("--" + name, type=lambda value: Path(value).resolve(), required=name in ("iroha", "kamotsu"))
    parser.add_argument("--real-genesis", type=lambda value: Path(value).resolve(), action="append", required=True)
    with tempfile.TemporaryDirectory() as temporary:
        compare(parser.parse_args(), Path(temporary))
