//! Print the production reader's exact genesis header and sorted BLS keys and proofs.
use iroha_data_model::block::decode_framed_signed_block;
use iroha_genesis::{init_instruction_registry, signed_genesis_validator_pops};
use std::{env, fs, process::ExitCode};

fn run(path: std::ffi::OsString) -> Option<()> {
    let bytes = fs::read(path).ok()?;
    let block = decode_framed_signed_block(&bytes).ok()?;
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
        for group in records.rchunks(2) {
            let mut tx = TransactionBuilder::new_genesis(
                AccountId::new(signer.public_key().clone()),
                FeePaymentIntent::authority(Vec::new(), None),
            )
            .with_instructions(group.iter().rev().cloned().map(RegisterBox::Peer));
            tx.set_creation_time(std::time::Duration::from_millis(500));
            block.push_transaction(tx.sign(signer.private_key()));
        }
        let block = block.build_with_signature(0, signer.private_key());
        std::fs::write(
            dir.join(format!("{name}.nrt")),
            block.encode_wire().unwrap(),
        )
        .unwrap();
    }
}

fn main() -> ExitCode {
    init_instruction_registry();
    if env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("--fixtures")) {
        fixtures(std::path::Path::new(&env::args_os().nth(2).unwrap()));
        return ExitCode::SUCCESS;
    }
    env::args_os()
        .nth(1)
        .and_then(run)
        .map_or(ExitCode::from(2), |_| ExitCode::SUCCESS)
}
