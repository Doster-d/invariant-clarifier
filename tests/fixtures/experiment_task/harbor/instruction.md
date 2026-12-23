# Tray capacity

A tray accepts a request if the requested amount does not exceed its capacity. Capacity and
requested amount are nonnegative integers. An exact fit is accepted, including when both
amounts are zero.

Write `/workspace/out/tray-results.tsv`. Use tab-separated columns `capacity`, `requested`,
and `accepted`, with a header. Write `true` or `false` in the last column. Report the
`(capacity, requested)` pairs `(4, 4)`, `(0, 0)`, `(8, 9)`, and `(5, 2)` in that order. End
each line with a newline.
