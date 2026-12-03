Turbo C small-model runtime assets (USER-SUPPLIED, contract §1.2).

Copy these three files from your Turbo C 2.01 distribution into this
directory, then refresh the sha256 hashes in
sdk/toolchains/turbo-c/models/small.toml:

  c0s.obj      C startup code (small model). Entry point; initializes
               DS->DGROUP, sets up the stack, calls main.
  main_s.obj   The C launch stub compiled from main.c (below) with
               "tcc -ms -c main.c" inside DOSBox. Renamed from main.obj.
  cs.lib       Small-model runtime library (printf lives here).

main.c (the contract §8.1 fixed stub — compile once, keep in the kit):

    extern void asm_main(void);
    int main(void) { asm_main(); return 0; }

Refresh hashes after copying:

    <venv-python> -c "from crodev.assets import sha256_file; print(sha256_file(r'sdk\turbo-c\small\lib\c0s.obj'))"

...and replace the PLACEHOLDER hash entries in small.toml [assets].hashes.
Until real files are present, builds fail with CRODEV-ASSET-001 (missing).
