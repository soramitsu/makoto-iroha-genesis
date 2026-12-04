# Iroha genesis for Makoto

The `genesis_roster` module reads the original first-release SignedBlockWire, bounded to 8 MiB, and returns the height-one header hash, validator public keys and BLS proofs of possession. The caller supplies an independently obtained SHA-256 digest of the entire signed file. The reader checks the digest, versioned Norito frame, header height and absent parent before traversing external instruction transactions and typed peer registrations.

Every registered peer must have a distinct BLS-normal key and a valid Iroha proof of possession. Rosters contain exactly 4, 7, 10, 13, 16, 19, 22, 25, 28 or 31 validators. Results are sorted by public key in the order used by the Rust genesis reader. Activation and expiry fields in a peer registration are decoded. The `read_issued` entry point additionally takes the independently trusted 32-byte Ed25519 genesis signer. It verifies the sole index-zero block signature, the authority and genesis-domain signature on every external transaction, and their ordered Merkle commitment. Genesis execution and the complete genesis instruction policy require further components.

## Verification

Run the checked tests and compare the native reader with the Rust decoder in a sibling Iroha checkout.

```sh
kamotsu --package . test --native
python3 conformance/compare.py --iroha /path/to/iroha --kamotsu "$(command -v kamotsu)" \
    --real-genesis /path/to/genesis.signed.nrt
```

The comparison builds Rust-signed block and transaction fixtures, including unsorted registrations in several transactions, timed registrations, wrong key algorithms, repeated keys, exchanged or truncated proofs, malformed framing and invalid committee sizes. It compares every output byte and checks that a different whole-file digest is refused. A prebuilt executable for `conformance/reference.rs` can be supplied with `--rust-reference`.

## License

[Apache License 2.0](LICENSE)
