# Logo

## The font

The wordmark is **Poppins Bold** (`Poppins-Bold`), set at 110.23 px.

In `drapy-badge.svg` and `drapy-wordmark.svg` it ships **converted to
outlines**, so neither file needs Poppins to render and neither can be
silently restyled by a viewer that does not have it. That matters most on
GitHub, which has no Poppins: as live text the wordmark came out in whatever
the reader's browser fell back to, which is to say not the logo. The
conversion was checked against the original, same baseline and an advance
width of 341.38 px against the 341.37 the text box reported.

The cost is that the words are no longer editable in those two files. Edit
`drapy-logo.ai`, which still has live text, and export again. Poppins is only
needed for that.

## The colours

| Role | Hex |
|---|---|
| Background, dark teal | `#135865` |
| Fold, teal | `#57b2af` |
| Cloth and lettering, cream | `#f6eee1` |

## The files

| File | What it is |
|---|---|
| `drapy-badge.svg` | Rounded square, symbol over the wordmark. The app icon. |
| `drapy-badge.png` | The same badge as a raster, opaque background. |
| `drapy-mark.svg` | The draped cloth on its own, no background. |
| `drapy-mark.png` | The same symbol as a raster, transparent background. |
| `drapy-wordmark.svg` | The word "drapy" alone, as live text in Poppins Bold. |
| `drapy-logo.ai` | The Illustrator source everything above was exported from. |
