# SPDX-License-Identifier: Apache-2.0
# Setup and hold of the inputs. The data arrives exactly at the clock edge, so
# the negative slack is the constraint. Values come from sta_setup.tcl.
source sta_$::env(ROMGEN_CORNER).tcl
read_liberty $lib
read_liberty core.lib
read_verilog out_nopg.v
link_design $top
read_spef wires.spef
create_clock -name clk -period 10 [get_ports A_CLK]
set_propagated_clock [all_clocks]
report_parasitic_annotation
set_clock_gating_check -setup 0 -hold 0

proc worst {kind ports edge} {
  set worst -1e9
  foreach port $ports {
    if {$edge == "rise"} {
      set paths [find_timing_paths -rise_from [get_ports $port] -path_delay $kind -group_path_count 200]
    } else {
      set paths [find_timing_paths -fall_from [get_ports $port] -path_delay $kind -group_path_count 200]
    }
    foreach path $paths {
      set need [expr {-[get_property $path slack]}]
      if {$need > $worst} { set worst $need }
    }
  }
  return $worst
}

set f [open sta_$corner.txt w]
foreach clk_slew $slews {
  set_input_transition $clk_slew [get_ports A_CLK]
  foreach slew $slews {
    set_input_transition $slew [get_ports {A_MEN A_ADDR*}]
    foreach {name ports} [list A_MEN A_MEN A_ADDR $addr_ports] {
      foreach kind {max min} delay {10 0} {
        set_input_delay $delay -clock clk [get_ports $ports]
        foreach edge {rise fall} {
          puts $f "$name $kind $edge $clk_slew $slew [worst $kind $ports $edge]"
        }
      }
    }
  }
}
close $f
exit
