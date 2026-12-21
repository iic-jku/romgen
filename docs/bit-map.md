# Bit map

This page defines where each content bit sits in the array. The generator and the checker implement it separately.

## Logical to physical

`mux` is the number of bitlines per output bit: 4, 8, 16 or 32. For address `a` and output bit `b`:

- select index `k = a mod mux`
- row `r = a div mux`
- column `c = b * mux + k`

The array has `(bits + 1) * mux` columns. The last `mux` columns, counted from the left, are the replica group.

## Geometry

All positions are in um, in the frame of the cell `<name>_core`. Column 0 is at the left, row 0 at the bottom.

- A strap column of 0.96 sits left of every 16th column and right of the last one. The center of column `c` is `x = 0.96 * (c div 16 + 1) + 0.47 * c + 0.235`.
- Rows come in pairs that share a ground strip. The strip of row `r` is at `y = 1.41 * (r div 2 + 1)`.
- The drain contact of an even row is centered 0.47 above the strip, that of an odd row 0.47 below it.

A drain contact (`Cont`, 0.16 x 0.16) at that position stores a 1. No contact stores a 0.

## Rows without words

- Every replica column holds a 1 in every row.
- If the last row is only partly used, the bits of its unused select indices are 0.
- If the number of data rows is not a power of two, the next row is a spare row. It is selected for every address whose row does not exist, and all its bits outside the replica group are 0. Such an address reads 0.
- The number of physical rows is even. A row added for that reason holds 0 and is never selected.
- One pair of dummy rows below row 0 and one above the last row have grounded gates and no drain contacts.
