# SPDX-License-Identifier: Apache-2.0
# Time between the last address edge and the first enable edge at the row gates.
read_liberty $::env(ROMGEN_LIB)
read_liberty core.lib
read_verilog out_nopg.v
link_design $::env(ROMGEN_TOP)
read_spef wires.spef
create_clock -name clk -period 100 [get_ports A_CLK]
set_propagated_clock [all_clocks]
report_parasitic_annotation
set_input_transition 0.1 [all_inputs]

proc last {pin} {
  set r [get_property $pin arrival_max_rise]
  set f [get_property $pin arrival_max_fall]
  return [expr {$r > $f ? $r : $f}]
}

set address 0
set margin 1e9
foreach {cells enable} {u_row* {} u_pre* B u_spare B} {
  foreach cell [get_cells -quiet $cells] {
    set name [get_full_name $cell]
    set en $enable
    if {$en == ""} { set en [expr {[llength [get_pins -quiet $name/C]] ? "C" : "B"}] }
    # The enable is an AND of busy and its delayed copy, so the later input counts.
    set on [get_property [get_pins $name/$en] arrival_max_rise]
    foreach pin {A B C} {
      if {$pin == $en} { break }
      set at [last [get_pins $name/$pin]]
      if {$at > $address} { set address $at }
      if {$on - $at < $margin} { set margin [expr {$on - $at}] }
    }
  }
}
puts "SETTLE $margin $address"
exit
