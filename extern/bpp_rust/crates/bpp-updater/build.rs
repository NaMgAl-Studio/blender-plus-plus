fn main() {
    println!("cargo::rerun-if-changed=build.rs");
    println!(
        "cargo::rustc-env=ALLOY_UPDATE_TARGET={}",
        std::env::var("TARGET").expect("Cargo supplies the target triple")
    );
}
