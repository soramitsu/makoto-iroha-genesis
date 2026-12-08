# Frozen runtime foundation

The Makoto implementation builds each canonical V1 runtime descriptor from its declaration and computes its content-addressed identity. It sorts those identifiers to construct the native implementation’s dependency lists and the root selection. The frozen interface, storage and permission names and their nominal codecs are release data. The executable does its own Norito encoding, hashing and dependency ordering.

Run the comparison with an offline stock `iroha_core` library from the corresponding Rust checkout. Supply the paths of original factory or height-one World snapshots to check the published key/value commitments as well.

```sh
python3 conformance/runtime_catalog/compare.py --kamotsu "$KAMOTSU" --iroha "$IROHA" \
    --rust-core "$RUST_CORE_RLIB" "$FACTORY_WORLD" "$GENESIS_WORLD"
```

The reference emits the current built-in instruction schema names, all canonical descriptors and the selected root. The comparison first checks that the checked-in Makoto declarations reproduce the instruction registry and the two specification inventories. It then compares every descriptor byte and identifier, every derived World value, the complete selected root original and refusal of damaged or truncated frames.
