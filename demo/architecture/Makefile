LIB ?= /private/tmp/pex-ihp-flow/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib
.PHONY: test synth
test:
	mkdir -p build
	for b in 0 1; do \
		iverilog -g2012 -s tb -Ptb.PREPARED=$$b -o build/tb$$b reply.sv tb.sv && \
		vvp build/tb$$b || exit 1; \
	done

synth:
	mkdir -p build
	printf 'set_driving_cell sg13cmos5l_buf_1\nset_load 10.0\n' >build/io.constr
	for b in 0 1; do \
		yosys -q -l build/map$$b.log -p "read_verilog -sv reply.sv; chparam -set PREPARED $$b reply; synth -top reply -noabc; dfflibmap -liberty $(LIB); abc -liberty $(LIB) -D 20000 -constr build/io.constr; stat -liberty $(LIB)" || exit 1; \
		grep -E 'Delay =|Chip area| cells$$| sg13cmos5l_dfrbpq_1$$' build/map$$b.log; \
	done
