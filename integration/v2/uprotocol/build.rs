fn main() {
    println!("cargo:rerun-if-changed=health.proto");
    protobuf_codegen::Codegen::new()
        .pure()
        .cargo_out_dir("bindings")
        .input("health.proto")
        .include(".")
        .run_from_script();
}
