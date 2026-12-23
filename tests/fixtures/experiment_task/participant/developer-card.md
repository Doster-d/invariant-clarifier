# Synthetic tray planner — developer card

**Applies to:** Operating policy revision 1.

The planner receives the number of usable slots remaining, not a count that includes occupied
slots. Operators stock a tray completely when they have enough items; they do not hold a slot in
reserve. The planner also accepts an empty batch as a valid request, with no placement to carry
out. Its response is a fit decision, not an inventory update.
