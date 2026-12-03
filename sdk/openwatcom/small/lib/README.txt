Open Watcom runtime assets (USER-SUPPLIED, contract §1.2).

Copy from your Open Watcom v2 distribution into this directory:

  c0s.obj      DOS small-model C startup (watcom\lib16\?c0s.obj wildcard)
  main_s.obj   C launch stub compiled from the §8.1 main.c via wcc -ms -c
  cs.lib       small-model C runtime (watcom\lib16\cs.lib)

Then add a hashes table to sdk/toolchains/openwatcom/models/small.toml:

  hashes = { start_obj = "sha256:...", main_obj = "sha256:...", runtime_lib = "sha256:..." }

via: <venv-python> -c "from crodev.assets import sha256_file; print(sha256_file(r'sdk\openwatcom\small\lib\c0s.obj'))"

NOTE on the main stub: Watcom's register calling convention means the C
stub calling asm_main must be compiled by wcc (not tcc) so the ABI matches.
