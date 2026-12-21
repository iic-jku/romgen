# SPDX-License-Identifier: Apache-2.0
# Place and route the periphery around the finished core. Values come from
# setup.tcl, written by flow.py.
source setup.tcl

read_lef $tech_lef
read_lef $cell_lef
read_lef core.lef
read_liberty $lib_slow
read_liberty core.lib
read_verilog netlist.v
link_design $top

# Setup and hold inside the macro come from simulation, the constraints here
# only give the placer and the buffering a target.
create_clock -name clk -period 10 [get_ports A_CLK]
set_load 0.05 [all_outputs]
set_input_transition 0.1 [all_inputs]
set_max_transition 0.5 [current_design]

initialize_floorplan -die_area "0 $die_y0 $die_w $die_y1" -core_area "$row_x0 $row_y0 $row_x1 $row_y1" -site $site
source $tracks
set block [ord::get_db_block]
set dbu [$block getDbUnitsPerMicron]

# Keep the rows out of the core, the die is L-shaped.
set cut_x [expr {round($cut_x * $dbu)}]
set cut_y [expr {round($cut_y * $dbu)}]
foreach row [$block getRows] {
  set box [$row getBBox]
  if {[$box yMax] <= $cut_y} { continue }
  set step [$row getSpacing]
  set count [expr {int(($cut_x - [$box xMin]) / $step)}]
  set args [list $block [$row getName]_l [$row getSite] [$box xMin] [$box yMin] [$row getOrient] \
    [$row getDirection] $count $step]
  odb::dbRow_destroy $row
  odb::dbRow_create {*}$args
}

set core [$block findInst u_core]
$core setOrient R0
$core setLocation [expr {round($core_x * $dbu)}] [expr {round($core_y * $dbu)}]
$core setPlacementStatus FIRM

add_global_connection -net VDD -pin_pattern {^VDD$} -power
add_global_connection -net VSS -pin_pattern {^VSS$} -ground
global_connect
set_voltage_domain -name CORE -power VDD -ground VSS

# The core is not placed yet, so the Metal4 straps run across it. Their vias
# to the core stripes are drawn in assemble.py.
define_pdn_grid -name grid -starts_with POWER -voltage_domain CORE -pins Metal4
add_pdn_stripe -grid grid -layer Metal1 -width 0.44 -followpins
add_pdn_stripe -grid grid -layer Metal4 -width $strap_w -pitch $strap_pitch -offset $strap_offset \
  -spacing $strap_space -starts_with POWER -extend_to_boundary
add_pdn_connect -grid grid -layers "Metal1 Metal4"
pdngen

foreach {pin x} $pin_x {
  place_pin -pin_name $pin -layer Metal2 -location "$x $pin_y" -pin_size "0.26 0.52" -force_to_die_boundary
}

set_wire_rc -signal -layer Metal3
set_wire_rc -clock -layer Metal3
set_routing_layers -signal Metal2-Metal4 -clock Metal2-Metal4
set_placement_padding -global -left 0 -right 0
global_placement -density $density -skip_io
estimate_parasitics -placement
repair_design -max_utilization 95 -slew_margin 10 -cap_margin 10
repair_tie_fanout -separation 0 $tielo
repair_tie_fanout -separation 0 $tiehi
global_connect
detailed_placement
optimize_mirroring
check_placement -verbose
filler_placement $fillers
global_connect

pin_access
global_route -allow_congestion -congestion_iterations 60 -verbose
# Routable periphery is clean after a few iterations. The rest gets a looser
# floorplan, a time limit would make the layout depend on the machine.
detailed_route -output_drc drc.rpt -output_maze maze.log -droute_end_iter 8 -or_seed 42 -verbose 1
check_antennas -report_file antenna.rpt

# Routed length per net, for the wire load in the simulation.
report_wire_length -net * -detailed_route -file wires.csv

write_def out.def
write_verilog -include_pwr_gnd out.v
write_verilog out_nopg.v
write_db out.odb
exit
