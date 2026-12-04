use std::path::PathBuf;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let command = std::env::args().nth(1).unwrap_or_default();
    match command.as_str() {
        "headers" => generate_header(),
        _ => Err("usage: cargo run -p bpp-xtask -- headers".into()),
    }
}

fn generate_header() -> Result<(), Box<dyn std::error::Error>> {
    let workspace = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("xtask is inside the workspace")
        .to_path_buf();
    let output = workspace.join("include/bpp_rust.h");
    std::fs::create_dir_all(output.parent().expect("header has a parent directory"))?;

    let header = cbindgen::Builder::new()
        .with_crate(workspace.join("crates/bpp-ffi"))
        .with_config(cbindgen::Config::from_file(
            workspace.join("cbindgen.toml"),
        )?)
        .generate()?;
    header.write_to_file(&output);
    println!("generated {}", output.display());
    Ok(())
}
