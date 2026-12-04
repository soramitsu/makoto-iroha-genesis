# Iroha genesis for Makoto

The `genesis_roster` module reads the original first-release SignedBlockWire, bounded to 8 MiB, and returns the height-one header hash, validator public keys and BLS proofs of possession. The caller supplies an independently obtained SHA-256 digest of the entire signed file. The reader checks the digest, versioned Norito frame, header height and absent parent before traversing external instruction transactions and typed peer registrations.

Every registered peer must have a distinct BLS-normal key and a valid Iroha proof of possession. Rosters contain exactly 4, 7, 10, 13, 16, 19, 22, 25, 28 or 31 validators. Results are sorted by public key in the order used by the Rust genesis reader. Activation and expiry fields in a peer registration are decoded. The `read_issued` entry point additionally takes the independently trusted 32-byte Ed25519 genesis signer. It verifies the sole index-zero block signature, the authority and genesis-domain signature on every external transaction, and their ordered Merkle commitment. The epoch reader combines those verified registrations with the signed consensus metadata and election policy. It reconstructs the Global generation-zero authorization, original committee, leader seed and signed RS16 geometry, then hashes their canonical framed encoding. For permissioned genesis it derives the network-specific leader seed and uses the full height interval. For NPoS it uses the original signed epoch length and seed. The result supplies the initial context ID carried in certificates. `genesis_epoch::encode_global` writes the same canonical epoch frame into a caller-owned buffer and returns the exact bare payload span for other signed records. Independent genesis execution is a separate step.

## Global root fee policy

`genesis_fees::global` authenticates the complete signed genesis with the operator's SHA-256 and Ed25519 issuer pins. It verifies the initial Global committee and epoch, then requires exactly one `SetParameter` for `root_fees_v1`. It decodes the fee asset, fee sink, sponsor custody account, ordered claim exemptions and all four monetary rates. Its output is a complete compact Norito `RootFeePolicy` frame. The returned spans identify the original canonical JSON in the signed input and the typed payload in the output buffer.

The typed reader supports single-key Ed25519 fee accounts in the selected I105 network and preserves the strict order of the exemption list. Private data space roots, other account controllers and invalid or repeated policies are refused. A caller that only needs the signed JSON can use `genesis_fees::original`. To encode canonical policy JSON on its own, use `genesis_fees::policy`. State changes after genesis require the subsequent authenticated parameter values.

## Verification

Run the checked tests and compare the native reader with the Rust decoder in a sibling Iroha checkout.

```sh
kamotsu --package . test --native
python3 conformance/compare.py --iroha /path/to/iroha --kamotsu "$(command -v kamotsu)" \
    --real-genesis /path/to/genesis.signed.nrt
```

The comparison builds Rust-signed block and transaction fixtures, including unsorted registrations in several transactions, timed registrations, wrong key algorithms, repeated keys, exchanged or truncated proofs, malformed framing and invalid committee sizes. It compares every output byte, checks that a different whole-file digest is refused and compares context IDs in both consensus modes. Each original passed with `--real-genesis` is also checked against Rust’s complete authenticated genesis reader. A prebuilt executable for `conformance/reference.rs` can be supplied with `--rust-reference`.

For monetary policies, provide original signed Global genesis files to the Rust differential. It compares the original JSON and complete typed frame, re-signs copies with substituted sink and custody accounts, monetary rates and exemptions, and checks trust, framing, duplicate and missing policy refusals.

```sh
python3 conformance/root_fees/compare.py --iroha /path/to/iroha --kamotsu "$(command -v kamotsu)" \
    --real-genesis /path/to/genesis.signed.nrt
```

## License

[Apache License 2.0](LICENSE)
