//! Emit original descriptors, their World values and the entry-point schemas from the stock foundation.
use iroha_core::runtime::release_catalog;
use iroha_data_model::{
    isi::registry::built_in_instruction_schemas, sumeragi_finality::world_state_value_hash_v1,
};
use std::{env, error::Error, fs, io::Write, path::PathBuf};

fn main() -> Result<(), Box<dyn Error>> {
    let out = PathBuf::from(env::args_os().nth(1).ok_or("expected output directory")?);
    let descriptors = out.join("descriptors");
    fs::create_dir_all(&descriptors)?;
    let catalog = release_catalog()?;
    let mut rows = fs::File::create(out.join("catalog.tsv"))?;
    for id in &catalog.baseline_definitions {
        let descriptor = &catalog.definitions[id];
        assert_eq!(descriptor.id()?, *id);
        let stem = id.to_string().to_lowercase();
        let wire = descriptor.canonical_bytes()?;
        if descriptor.kind().tag() == 3 {
            let mut changed = wire.clone();
            *changed.last_mut().ok_or("empty canonical descriptor")? ^= 1;
            assert!(
                norito::decode_from_bytes::<
                    iroha_data_model::runtime::definition::DefinitionDescriptorV1,
                >(&changed)
                .is_err()
            );
            assert!(
                norito::decode_from_bytes::<
                    iroha_data_model::runtime::definition::DefinitionDescriptorV1,
                >(&wire[..wire.len() - 1])
                .is_err()
            );
        }
        fs::write(descriptors.join(format!("{stem}.nrt")), wire)?;
        fs::write(
            descriptors.join(format!("{stem}.json")),
            norito::json::to_json(descriptor)?,
        )?;
        writeln!(
            rows,
            "{stem}\t{}\t{}",
            descriptor.kind().tag(),
            world_state_value_hash_v1(descriptor)?
        )?;
    }
    let mut interfaces = fs::File::create(out.join("interfaces.tsv"))?;
    for entry in built_in_instruction_schemas() {
        writeln!(interfaces, "{}\t{}", entry.wire_id, (entry.payload)())?;
    }
    fs::write(
        out.join("selection.nrt"),
        norito::encode_canonical(&catalog.baseline)?,
    )?;
    fs::write(
        out.join("parameters.nrt"),
        norito::encode_canonical(&iroha_data_model::parameter::system::Parameters::default())?,
    )?;
    fs::write(
        out.join("selection.id"),
        catalog.baseline.id()?.to_string().to_lowercase(),
    )?;
    Ok(())
}
