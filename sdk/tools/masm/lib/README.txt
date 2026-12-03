MASM runtime assets (USER-SUPPLIED, contract §1.2).

Two supported setups:

1. C-library interop (printf via Turbo C runtime): copy c0s.obj + cs.lib
   from your Turbo C distribution, and compile the §8.1 main.c stub with
   "tcc -ms -c main.c" as main_s.obj. printf symbols get the _ prefix
   automatically through INVOKE's C type.

2. Pure MASM (no C runtime): replace c0s.obj/main_s.obj with your own
   entry stub that calls _asm_main, and point runtime_lib at an empty
   object or drop the library from the link args in
   sdk/toolchains/masm/models/small.toml [phase_overrides.link].

Add hashes to small.toml [assets].hashes after copying real files:

   hashes = { start_obj = "sha256:...", main_obj = "sha256:...", runtime_lib = "sha256:..." }

via: <venv-python> -c "from crodev.assets import sha256_file; print(sha256_file(r'sdk\tools\masm\lib\c0s.obj'))"
