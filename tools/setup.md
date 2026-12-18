# Toolchain setup (macOS arm64)

Use Python 3.11 to match Tiny Tapeout CI. Python 3.14.7 also works for local cocotb simulation. See [versions.txt](versions.txt) for the tool and flow revisions.

```bash
REPO=$PWD   # run this whole block from the repo root
brew install opam python@3.11
opam init -y --bare --disable-sandboxing
opam switch create pex 5.2.1   # on a fresh machine, skip this and use the import below
eval $(opam env --switch=pex)
# pinned: from the committed export (run from repo root). Original resolution was:
#   opam install -y dune hardcaml hardcaml_waveterm ppx_hardcaml ppx_expect ppx_jane ppx_yojson_conv yojson
opam switch import tools/opam-switch.export --switch pex -y

# OSS CAD Suite 2026-10-25 -> ~/tools/oss-cad-suite
mkdir -p ~/tools
curl -fL https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-10-25/oss-cad-suite-darwin-arm64-20261025.tgz | tar xzf - -C ~/tools
source ~/tools/oss-cad-suite/environment

cd "$REPO"
python3.11 -m venv .venv
.venv/bin/pip install -r test/requirements.txt
```

Every new shell: `eval $(opam env --switch=pex); source ~/tools/oss-cad-suite/environment`.

Verify:
```bash
ocaml -version; opam list hardcaml; iverilog -V | head -1; verilator --version; yosys -V; sby --help | head -1; .venv/bin/python -c "import cocotb; print(cocotb.__version__)"
```
Notes: `iverilog -V` also prints "Unable to get version" lines to stderr; compile+run smoke test (iverilog + vvp) works. `--disable-sandboxing` is used because opam macOS sandbox is unavailable non-interactively.

## Running the cocotb tests locally

Use the unwrapped Icarus binaries to prevent the OSS CAD Suite's `vvp` wrapper from selecting its own Python. From the repo root run
```bash
source ~/tools/oss-cad-suite/environment
export PATH="$PWD/.venv/bin:$HOME/tools/oss-cad-suite/libexec:$PATH"
cd test  # the template resolves sources relative to PWD
make
python -m cocotb_tools.check_results results.xml
```
Check that the log reports cocotb 2.1.0 from `.venv`. For CMOS5L mapping and gate tests see the [flow migration log](../docs/log/flow-migration.md).
