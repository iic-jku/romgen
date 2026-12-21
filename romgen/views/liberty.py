# SPDX-License-Identifier: Apache-2.0
"""Liberty view of one corner."""

from ..char.characterize import LOADS, SLEWS
from ..char.deck import CORNERS


def _values(rows, indent):
    lines = ['"' + ", ".join(f"{v:.5f}" for v in row) + '"' for row in rows]
    return "values ( \\\n" + ", \\\n".join(" " * indent + l for l in lines) + " \\\n" + " " * (indent - 2) + ");"


def write(name, plan, tech, result, area, digest) -> str:
    _, vdd, temp = CORNERS[result.corner]
    r, high = result, plan.address_bits - 1
    index = lambda v: '"' + ", ".join(map(str, v)) + '"'
    address = max(c for n, c in r.cap.items() if n.startswith("A_ADDR"))
    out = [f"""/* SPDX-License-Identifier: Apache-2.0
   romgen, content sha256 {digest} */
library ({name}_{r.corner}) {{
  technology (cmos);
  delay_model : table_lookup;
  time_unit : "1ns";
  voltage_unit : "1V";
  current_unit : "1mA";
  capacitive_load_unit (1, pf);
  pulling_resistance_unit : "1kohm";
  leakage_power_unit : "1nW";
  bus_naming_style : "%s[%d]";
  nom_process : 1;
  nom_voltage : {vdd};
  nom_temperature : {temp};
  input_threshold_pct_rise : 50;
  input_threshold_pct_fall : 50;
  output_threshold_pct_rise : 50;
  output_threshold_pct_fall : 50;
  slew_lower_threshold_pct_rise : 20;
  slew_upper_threshold_pct_rise : 80;
  slew_lower_threshold_pct_fall : 20;
  slew_upper_threshold_pct_fall : 80;
  slew_derate_from_library : 1;
  default_max_transition : {SLEWS[-1]};
  default_fanout_load : 1;
  default_inout_pin_cap : 0;
  default_input_pin_cap : 0;
  default_output_pin_cap : 0;
  default_cell_leakage_power : 0;
  voltage_map (VDD, {vdd});
  voltage_map (VSS, 0);
  operating_conditions ({r.corner}) {{
    process : 1;
    voltage : {vdd};
    temperature : {temp};
  }}
  default_operating_conditions : {r.corner};
  lu_table_template (delay) {{
    variable_1 : input_net_transition;
    variable_2 : total_output_net_capacitance;
    index_1 ({index(SLEWS)});
    index_2 ({index(LOADS)});
  }}
  lu_table_template (constraint) {{
    variable_1 : related_pin_transition;
    variable_2 : constrained_pin_transition;
    index_1 ({index(SLEWS)});
    index_2 ({index(SLEWS)});
  }}"""]
    a = out.append
    for bus, top in (("A_ADDR", high), ("A_DOUT", plan.bits - 1)):
        a(f"""  type (t_{bus}) {{
    base_type : array;
    data_type : bit;
    bit_width : {top + 1};
    bit_from : {top};
    bit_to : 0;
    downto : true;
  }}""")
    a(f"""  cell ({name}) {{
    area : {area:.3f};
    interface_timing : true;
    dont_use : true;
    dont_touch : true;
    is_macro_cell : true;
    cell_leakage_power : {r.leakage:.4f};
    memory () {{
      type : rom;
      address_width : {plan.address_bits};
      word_width : {plan.bits};
    }}
    pg_pin (VDD) {{
      pg_type : primary_power;
      voltage_name : VDD;
    }}
    pg_pin (VSS) {{
      pg_type : primary_ground;
      voltage_name : VSS;
    }}""")
    supply = "related_power_pin : VDD;\n      related_ground_pin : VSS;"
    energy = r.energy  # pJ equals the internal power unit mA V ns
    a(f"""    pin (A_CLK) {{
      direction : input;
      clock : true;
      capacitance : {r.cap['A_CLK']:.6f};
      {supply}
      min_pulse_width_high : {r.min_high:.4f};
      min_pulse_width_low : {r.min_low:.4f};
      min_period : {r.min_period:.4f};
      internal_power () {{
        when : "A_MEN";
        rise_power (scalar) {{ values ("{energy:.5f}"); }}
        fall_power (scalar) {{ values ("0.0"); }}
      }}
    }}""")

    def constraint(pin, indent):
        pad = " " * indent
        text = []
        for kind in ("setup", "hold"):
            text.append(f"{pad}timing () {{\n{pad}  related_pin : \"A_CLK\";\n{pad}  timing_type : {kind}_rising;")
            for edge in ("rise", "fall"):
                table = r.constraint[(pin, kind, edge)]
                text.append(f"{pad}  {edge}_constraint (constraint) {{\n{pad}    {_values(table, indent + 6)}\n{pad}  }}")
            text.append(f"{pad}}}")
        return "\n".join(text)

    a(f"""    pin (A_MEN) {{
      direction : input;
      capacitance : {r.cap['A_MEN']:.6f};
      {supply}
{constraint('A_MEN', 6)}
    }}
    bus (A_ADDR) {{
      bus_type : t_A_ADDR;
      direction : input;
      capacitance : {address:.6f};
      {supply}
      memory_read () {{
        address : A_ADDR;
      }}
{constraint('A_ADDR', 6)}
    }}""".replace("""      memory_read () {
        address : A_ADDR;
      }
""", ""))
    a(f"""    bus (A_DOUT) {{
      bus_type : t_A_DOUT;
      direction : output;
      max_capacitance : {LOADS[-1]};
      {supply}
      memory_read () {{
        address : A_ADDR;
      }}
      timing () {{
        related_pin : "A_CLK";
        timing_type : rising_edge;
        timing_sense : non_unate;""")
    for edge in ("rise", "fall"):
        a(f"        cell_{edge} (delay) {{\n          {_values(r.delay[edge], 12)}\n        }}")
        a(f"        {edge}_transition (delay) {{\n          {_values([r.transition[edge]] * len(SLEWS), 12)}\n        }}")
    a("      }\n    }\n  }\n}")
    return "\n".join(out) + "\n"
