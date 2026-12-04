//! Recover the unique original root fee instruction from the authenticated Rust genesis.
use iroha_data_model::block::consensus::{RootFeePolicy, SumeragiRootScope};
use iroha_data_model::{
    block::decode_framed_signed_block, isi::SetParameter, parameter::Parameter,
    transaction::Executable,
};
use std::{env, fs, path::Path};

/// Re-sign the original instruction stream under a deterministic, disposable fixture issuer.
fn fixtures(source: &Path, output: &Path) -> Option<()> {
    use iroha_crypto::{Algorithm, KeyPair};
    use iroha_data_model::{
        block::{BlockHeader, builder::BlockBuilder},
        prelude::{AccountId, InstructionBox},
        transaction::{FeePaymentIntent, TransactionBuilder},
    };
    let original = decode_framed_signed_block(&fs::read(source).ok()?).ok()?;
    let signer = KeyPair::from_seed(vec![37; 32], Algorithm::Ed25519);
    fs::write(output.join("issuer.raw"), signer.public_key().to_bytes().1).ok()?;
    for name in [
        "copy",
        "missing",
        "duplicate",
        "malformed",
        "rates",
        "exemptions",
        "swapped",
    ] {
        let mut block =
            BlockBuilder::new(BlockHeader::new(1.try_into().ok()?, None, None, 1000, 0));
        let mut seen = 0;
        for (i, tx) in original.external_transactions().enumerate() {
            let Executable::Instructions(instructions) = tx.instructions() else {
                return None;
            };
            let mut ops: Vec<InstructionBox> = Vec::new();
            for instruction in instructions {
                if let Some(set) = instruction.as_any().downcast_ref::<SetParameter>()
                    && let Parameter::Custom(parameter) = set.inner()
                    && parameter.id() == &RootFeePolicy::parameter_id()
                {
                    seen += 1;
                    match name {
                        "missing" => continue,
                        "duplicate" => ops.push(instruction.clone()),
                        "malformed" => {
                            let empty = iroha_data_model::parameter::CustomParameter::new(
                                RootFeePolicy::parameter_id(),
                                "{}".parse::<iroha_data_model::prelude::Json>().ok()?,
                            );
                            ops.push(SetParameter::new(Parameter::Custom(empty)).into());
                            continue;
                        }
                        "rates" | "exemptions" | "swapped" => {
                            let mut fees = RootFeePolicy::from_custom_parameter(parameter).ok()?;
                            if name == "rates" {
                                fees.base_fee = "128".parse().ok()?;
                                fees.per_byte_fee =
                                    "0.1234567890123456789012345678".parse().ok()?;
                                fees.per_instruction_fee = "255".parse().ok()?;
                                fees.per_gas_unit_fee = "1".parse().ok()?;
                            } else if name == "exemptions" {
                                fees.successful_claim_fee_exempt_authorities
                                    .try_insert(fees.fee_sink_account_id.clone())
                                    .ok()?;
                                fees.successful_claim_fee_exempt_authorities
                                    .try_insert(fees.sponsor_vault_custody_account_id.clone())
                                    .ok()?;
                            } else {
                                std::mem::swap(
                                    &mut fees.fee_sink_account_id,
                                    &mut fees.sponsor_vault_custody_account_id,
                                );
                            }
                            ops.push(
                                SetParameter::new(Parameter::Custom(
                                    fees.into_custom_parameter().ok()?,
                                ))
                                .into(),
                            );
                            continue;
                        }
                        _ => {}
                    }
                }
                ops.push(instruction.clone());
            }
            let mut transaction = TransactionBuilder::new_genesis(
                AccountId::new(signer.public_key().clone()),
                FeePaymentIntent::authority(Vec::new(), None),
            )
            .with_instructions(ops);
            transaction.set_creation_time(std::time::Duration::from_millis(400 + i as u64));
            block.push_transaction(transaction.sign(signer.private_key()));
        }
        if seen != 1 {
            return None;
        }
        fs::write(
            output.join(format!("{name}.nrt")),
            block
                .build_with_signature(0, signer.private_key())
                .encode_wire()
                .ok()?,
        )
        .ok()?;
    }
    Some(())
}
fn run() -> Option<()> {
    iroha_genesis::init_instruction_registry();
    let args: Vec<_> = env::args().collect();
    if args.len() == 4 && args[1] == "--fixtures" {
        return fixtures(Path::new(&args[2]), Path::new(&args[3]));
    }
    if args.len() == 4 && args[1] == "--policy" {
        let policy: RootFeePolicy = norito::json::from_slice(&fs::read(&args[2]).ok()?).ok()?;
        policy.validate_for_scope(&SumeragiRootScope::Global).ok()?;
        fs::write(&args[3], norito::encode_canonical(&policy).ok()?).ok()?;
        return Some(());
    }
    if args.len() != 3 {
        return None;
    }
    let data = fs::read(&args[1]).ok()?;
    let block = decode_framed_signed_block(&data).ok()?;
    let issuer = block
        .external_transactions()
        .next()?
        .authority()
        .try_signatory()?;
    fs::write(Path::new(&args[2]).join("issuer.raw"), issuer.to_bytes().1).ok()?;
    let decoded = iroha_genesis::signed_genesis_root_fee_policy(&block).ok()?;
    fs::write(
        Path::new(&args[2]).join("fees.nrt"),
        norito::encode_canonical(&decoded).ok()?,
    )
    .ok()?;
    for tx in block.external_transactions() {
        let Executable::Instructions(ops) = tx.instructions() else {
            return None;
        };
        for op in ops {
            if let Some(s) = op.as_any().downcast_ref::<SetParameter>()
                && let Parameter::Custom(c) = s.inner()
                && c.id() == &iroha_data_model::block::consensus::RootFeePolicy::parameter_id()
            {
                fs::write(Path::new(&args[2]).join("fees.json"), c.payload().get()).ok()?;
            }
        }
    }
    Some(())
}
fn main() {
    if run().is_none() {
        std::process::exit(2);
    }
}
