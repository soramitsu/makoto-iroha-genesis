//! Print the production reader's exact genesis header and sorted BLS keys and proofs.
use iroha_data_model::block::decode_framed_signed_block;
use iroha_genesis::{init_instruction_registry, signed_genesis_validator_pops};
use std::{env, fs, process::ExitCode};

fn run(path: std::ffi::OsString, issuer: Option<std::ffi::OsString>) -> Option<()> {
    let bytes = fs::read(path).ok()?;
    let block = decode_framed_signed_block(&bytes).ok()?;
    if let Some(issuer) = issuer {
        use iroha_crypto::{Algorithm, PublicKey};
        use iroha_data_model::transaction::{TransactionDomain, TransactionEntrypoint};
        let signer =
            PublicKey::from_bytes(Algorithm::Ed25519, &hex::decode(issuer.to_str()?).ok()?).ok()?;
        let mut signatures = block.signatures();
        let one = signatures.next()?;
        if !block.header().is_genesis()
            || block.commit_certificate().is_some()
            || one.index() != 0
            || signatures.next().is_some()
            || one.signature().verify_hash(&signer, block.hash()).is_err()
            || block.external_entrypoint_count() == 0
        {
            return None;
        }
        let mut tree = iroha_crypto::MerkleTree::default();
        for e in block.network_entrypoints() {
            let TransactionEntrypoint::External(tx) = e else {
                return None;
            };
            tree.add(tx.hash_as_entrypoint());
            if tx.authority().try_signatory() != Some(&signer)
                || tx.domain() != &TransactionDomain::Genesis
                || tx.verify_signature().is_err()
            {
                return None;
            }
        }
        if tree.root() != block.header().merkle_root() {
            return None;
        }
    }
    let roster = signed_genesis_validator_pops(&block).ok()?;
    println!("{}", roster.len());
    println!("{}", hex::encode(block.hash().as_ref()));
    for (key, proof) in roster {
        println!("{}{}", hex::encode(key.to_bytes().1), hex::encode(proof));
    }
    Some(())
}

/// Build original Rust-signed block and transaction fixtures to exercise the extraction boundary.
fn fixtures(dir: &std::path::Path) {
    use iroha_crypto::{Algorithm, KeyPair, bls_normal_pop_prove};
    use iroha_data_model::{
        block::{BlockHeader, builder::BlockBuilder},
        isi::register::{RegisterBox, RegisterPeerWithPop},
        prelude::AccountId,
        transaction::{FeePaymentIntent, TransactionBuilder},
    };
    use iroha_model_base::peer::PeerId;
    std::fs::create_dir(dir).unwrap();
    let signer = KeyPair::from_seed(vec![195; 32], Algorithm::Ed25519);
    let other = KeyPair::from_seed(vec![196; 32], Algorithm::Ed25519);
    let members: Vec<_> = (0..32u8)
        .map(|i| {
            let key = KeyPair::from_seed(vec![i + 1; 32], Algorithm::BlsNormal);
            RegisterPeerWithPop::new(
                PeerId::new(key.public_key().clone()),
                bls_normal_pop_prove(key.private_key()).unwrap(),
            )
        })
        .collect();
    for (name, size) in [
        ("zero", 0),
        ("three", 3),
        ("four", 4),
        ("foreign-header", 4),
        ("wrong-slot", 4),
        ("mixed-issuers", 4),
        ("ordinary-domain", 4),
        ("extra-header-signature", 4),
        ("five", 5),
        ("seven", 7),
        ("ten", 10),
        ("thirty-one", 31),
        ("thirty-two", 32),
        ("duplicate", 4),
        ("unrelated-pop", 4),
        ("invalid-key-type", 4),
        ("truncated-pop", 4),
        ("timed-members", 4),
    ] {
        let mut records = members[..size].to_vec();
        match name {
            "duplicate" => records[3] = records[0].clone(),
            "unrelated-pop" => records[3].pop = records[0].pop.clone(),
            "invalid-key-type" => records[1].peer = PeerId::new(signer.public_key().clone()),
            "truncated-pop" => {
                records[2].pop.pop();
            }
            "timed-members" => {
                records[0] = records[0].clone().with_activation_at(21);
                records[1] = records[1].clone().with_expiry_at(91);
                records[2] = records[2].clone().with_activation_at(30).with_expiry_at(99);
            }
            _ => {}
        }
        let header = BlockHeader::new(1.try_into().unwrap(), None, None, 1000, 0);
        let mut block = BlockBuilder::new(header);
        for (index, group) in records.rchunks(2).enumerate() {
            let user = if name == "mixed-issuers" && index == 1 {
                &other
            } else {
                &signer
            };
            let account = AccountId::new(user.public_key().clone());
            let fee = FeePaymentIntent::authority(Vec::new(), None);
            let builder = if name == "ordinary-domain" {
                use iroha_crypto::{Hash, HashOf};
                let h = HashOf::<BlockHeader>::from_untyped_unchecked(Hash::prehashed([7; 32]));
                TransactionBuilder::new(
                    iroha_data_model::NetworkId::from_genesis_hash(h),
                    account,
                    fee,
                )
            } else {
                TransactionBuilder::new_genesis(account, fee)
            };
            let mut tx =
                builder.with_instructions(group.iter().rev().cloned().map(RegisterBox::Peer));
            tx.set_creation_time(std::time::Duration::from_millis(500));
            block.push_transaction(tx.sign(user.private_key()));
        }
        let block_key = if name == "foreign-header" {
            &other
        } else {
            &signer
        };
        let mut block =
            block.build_with_signature(u64::from(name == "wrong-slot"), block_key.private_key());
        if name == "extra-header-signature" {
            block.sign(other.private_key(), 1);
        }
        std::fs::write(
            dir.join(format!("{name}.nrt")),
            block.encode_wire().unwrap(),
        )
        .unwrap();
    }
}

/// Use the stock validated context encoder for the supplied genesis roster in both modes.
fn context_projection(path: std::ffi::OsString, mode: &str) -> Option<()> {
    use iroha_crypto::Hash;
    use iroha_data_model::{
        NetworkId,
        parameter::system::ConsensusMode,
        sumeragi::epoch::{
            ValidatorCommitteeMemberV1, ValidatorEpochAuthorizationV1, ValidatorEpochContextV1,
            ValidatorGenerationV1,
        },
    };
    use iroha_model_base::peer::PeerId;
    let block = decode_framed_signed_block(&fs::read(path).ok()?).ok()?;
    let network_id = NetworkId::from_genesis_hash(block.hash());
    let members = signed_genesis_validator_pops(&block)
        .ok()?
        .into_iter()
        .map(|(key, proof)| ValidatorCommitteeMemberV1 {
            validator: PeerId::new(key),
            proof_of_possession: proof,
        })
        .collect::<Vec<_>>();
    let generation = ValidatorGenerationV1::from_committee(network_id, 0, &members);
    let (mode, last, leader_seed) = match mode {
        "n" => (ConsensusMode::Npos, 128, [17u8; 32]),
        "p" => (
            ConsensusMode::Permissioned,
            u64::MAX,
            Hash::new_from_chunks(&[
                b"iroha:native-permissioned-leader:v1",
                &[0],
                network_id.as_bytes(),
            ])
            .into(),
        ),
        _ => return None,
    };
    let epoch = ValidatorEpochContextV1 {
        version: 1,
        da_layout: iroha_sumeragi::availability::recommended_data_availability_layout(),
        network_id,
        mode,
        authorization: ValidatorEpochAuthorizationV1::genesis(&generation, last).ok()?,
        committee: members,
        leader_seed,
    };
    println!("{}", hex::encode(epoch.context_id().ok()?));
    Some(())
}

fn main() -> ExitCode {
    init_instruction_registry();
    let command = env::args().nth(1);
    if matches!(
        command.as_deref(),
        Some("--original-epoch" | "--original-epoch-frame")
    ) {
        let projected = env::args_os().nth(2).and_then(|path| {
            let block = decode_framed_signed_block(&fs::read(path).ok()?).ok()?;
            let (epoch, scope) = iroha_data_model::sumeragi_finality::authenticated_genesis(&block)
                .ok()?
                .into_parts();
            if scope != iroha_data_model::block::consensus::SumeragiRootScope::Global {
                return None;
            }
            if command.as_deref() == Some("--original-epoch-frame") {
                let mut bytes = Vec::new();
                norito::core::write_canonical_to_writer(&epoch, &mut bytes).ok()?;
                println!("{}", hex::encode(bytes));
                return Some(());
            }
            println!(
                "{} {}",
                epoch.authorization.last_height,
                hex::encode(epoch.context_id().ok()?)
            );
            Some(())
        });
        return projected.map_or(ExitCode::from(2), |_| ExitCode::SUCCESS);
    }
    if env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("--projection")) {
        let projected = env::args_os()
            .nth(2)
            .and_then(|p| context_projection(p, &env::args().nth(3)?));
        return projected.map_or(ExitCode::from(2), |_| ExitCode::SUCCESS);
    }
    if env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("--fixture-issuer")) {
        let bytes = fs::read(env::args_os().nth(2).unwrap()).unwrap();
        let block = decode_framed_signed_block(&bytes).unwrap();
        let txn = block
            .external_transactions()
            .next()
            .expect("fixture contains a transaction");
        println!(
            "{}",
            hex::encode(txn.authority().try_signatory().unwrap().to_bytes().1)
        );
        return ExitCode::SUCCESS;
    }
    if env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("--fixtures")) {
        fixtures(std::path::Path::new(&env::args_os().nth(2).unwrap()));
        return ExitCode::SUCCESS;
    }
    env::args_os()
        .nth(1)
        .and_then(|path| run(path, env::args_os().nth(2)))
        .map_or(ExitCode::from(2), |_| ExitCode::SUCCESS)
}
