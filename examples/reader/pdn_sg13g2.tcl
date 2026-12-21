# SPDX-License-Identifier: Apache-2.0
# The default grid of LibreLane plus the connection of the ROM. Its straps are
# vertical on Metal4 and the vertical straps of the chip are on TopMetal1, so
# horizontal Metal5 stripes over the ROM join the two.
source $::env(SCRIPTS_DIR)/openroad/common/pdn_cfg.tcl

define_pdn_grid -macro -name rom -cells example_rom -starts_with POWER \
    -halo "$::env(PDN_HORIZONTAL_HALO) $::env(PDN_VERTICAL_HALO)"
add_pdn_stripe -grid rom -layer Metal5 -width 2.0 -pitch 20.0 -spacing 2.0 -offset 6.0 -starts_with POWER
add_pdn_connect -grid rom -layers "Metal4 Metal5"
add_pdn_connect -grid rom -layers "Metal5 $::env(PDN_VERTICAL_LAYER)"
