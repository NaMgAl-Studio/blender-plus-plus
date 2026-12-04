fn main() {
    cxx_build::bridge("src/lib.rs")
        .include("../../include")
        .flag_if_supported("-std=c++20")
        .compile("bpp_ffi_cxx");
    println!("cargo:rerun-if-changed=src/lib.rs");
}
