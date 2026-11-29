# NGP shader descriptor inspection

The offline reader inspects vertex and fragment descriptors from a local 01.50
NGP. It does not need a game launch. To discover the observed program records
from the NGP header and summarize every valid pair:

```powershell
python -B -m tools.game_control.shader_descriptors C:/local/example.ngp --all
```

Discovery follows signed self-relative pointers in the header and program
table; it does not scan for guessed patterns. A record with both shader links
null is counted as empty; a one-sided null or malformed link is an error. It
checks the record's name/input links against the parsed fragment descriptor.
Fragment extents in discovery mode are bounded by the input buffer, not by a
separately known adjacent-structure boundary.

To inspect one caller-located pair, supply the **absolute file offsets** of the vertex program (`--vp`) and fragment
descriptor (`--fp`), and the input-pair count from byte `+0x00` of their owning
program record. Decimal and `0x`-prefixed numbers are accepted. These example
values illustrate syntax; they are not addresses for a particular file:

```powershell
python -B -m tools.game_control.shader_descriptors C:/local/example.ngp --vp 0x100 --fp 0x200 --inputs 2 --fp-limit 0x280
```

`--fp-limit` is an optional **exclusive absolute file offset** for the end of
the descriptor, obtained from a trusted enclosing parser. Without it, parsing
is bounded only by the file and malformed metadata may consume adjacent bytes.
The command prints aggregate counts, half-open byte claims and extent; it does
not print the shader name, instruction words or the input file's contents.
Invalid structure or unreadable files return a nonzero exit code.

For application code, import `parse_vertex_program` from
`tools.game_control.vertex_program` and `parse_fragment_descriptor` from
`tools.game_control.fragment_descriptor`. They accept a bytes-like buffer and
return immutable records. The vertex reader requires the adjacent fragment
offset as its exclusive boundary; the fragment reader accepts an optional
exclusive `limit`. Both raise `ValueError` for malformed structure.

The fragment input count and tail metadata are documented as observations,
not proof that the game reads them. The vertex tail matches scalar BRI
instruction offsets in the surveyed corpus; the reader reports this comparison
without treating it as proof of runtime use. Validation does not demonstrate
shader execution, fragment constant-slot identity in VRAM, or compatibility
with every variant outside the surveyed corpus. Keep local game files and
derived shader contents private.
