SyncForge diagnostic package — 3 files, please try them IN THIS ORDER
=====================================================================

My full export failed with:
  "Cannot open the project file.
   The supplied user buffer is not valid for the requested operation. (0x800706f8)"

That error means EDIUS read a length/count from the file and it did not match
the data. To find exactly which change causes it, these three files cut the
possibilities in half at each step. Please open them in this order and tell me
which ones open.

1) repack_only.ezp
   -----------------
   Absolutely nothing changed inside. The 45 entries are byte-for-byte the
   same as your original wedding.ezp; only the ZIP container was rewritten and
   recompressed.

   OPENS  -> the container/repacking is fine, and the bug is in one of my edits.
   FAILS  -> my ZIP writer is the problem, and I fix that first.

2) selftest_conservative.ezp
   ---------------------------
   Minimal edit: only the clip list of the tracks I write is replaced. The
   other 42 sequences, the media database, the bin and MaterialInfo.xml are all
   left completely untouched. Your original project is still inside it.

   OPENS  -> my clip-writing is fine; the bug is in the pruning/media rebuild.
   FAILS  -> my clip records are the problem (positions, SourceId, Track ref).

3) selftest_full.ezp
   -------------------
   The real export: template content stripped, media database rebuilt,
   only one sequence.

   OPENS  -> everything works and the earlier failure was a stale file.

If (1) fails, I need nothing else from you — that isolates it completely.
If (1) opens and (2) fails, the problem is in the clip record itself and I
will ask you for one extra sample made in EDIUS.
