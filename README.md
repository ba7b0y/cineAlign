# cineAlign — Regular 8 branch

> **Branch & version:** You are on **`feature/regular-8-support`**, not `main`. Application version is **`2.5-r8`** (the `-r8` suffix marks this Regular 8 development line; upstream release is **2.5** on `main`).

**cineAlign** aligns scanned reversal-film frames to the sprocket hole and optionally applies colour LUTs. Full documentation for the base program (Super 8 workflow, I/O, colour, installation, licence) is on **`main`** — use that README if you are not testing R8.

![cineAlignQt with real data](images/01-cineAlignQt.png)

## What changed in this branch

| Area | On `main` | Here (`2.5-r8`) |
|---|---|---|
| Film formats | Super 8 (S8) only | S8 **unchanged** + **Regular 8 (R8)** stabilisation |
| S8 compatibility | — | Defaults, detection, and old `cineAlign.json` files without `film_format` behave exactly as before |

**Regular 8 detection** (`sprocketDetectFast.py`):

- The search area (ROI) must contain **two perforation holes**, one above the other.
- **Vertical align:** reference is the centre of the **gap** between the **bottom edge of the upper hole** and the **top edge of the lower hole** (the dark band between the two bright holes in the ROI).
- **Horizontal align (optional):** the **right edge is measured inside the perforated holes**, not in the dark gap. Same optional horizontal switch as S8.
- Hole spacing is derived from what is visible in the ROI, so detection supports a **dynamic ROI height** as you resize the search box on the frame.

**Format selection & persistence:**

- **cineAlignQt:** **film** drop-down — **Super 8** or **Regular 8** (stored when you save alignment with the material).
- **cineAlign.py / `_cineAlign/cineAlign.json`:** field `film_format` — `S8` or `R8`; omitted or unknown values default to S8. Batch runs and `cineAlign_run.json` include the format when alignment is enabled.

## Quick start

Same dependencies as on `main` (Python 3.11+, `numpy`, `opencv-python`, `PyQt5`). From this folder:

```
python cineAlignQt.py
```

## Quick usage (Regular 8)

1. Open your scan folder in **cineAlignQt** as usual.
2. In the alignment panel, set **film** to **Regular 8**.
3. Drag the search area so **two consecutive holes** lie inside it, stacked vertically, with the dark strip between them visible.
4. Press **space** to preview detection frame by frame; check the detection readout.
5. **Start** when satisfied. The chosen format is saved in `_cineAlign/cineAlign.json` with the ROI and alignment switches.

For **Super 8**, leave **film** on **Super 8** and cover a **single** hole — same as on `main`.

## Status

Version **2.5-r8** — branch-specific work in progress. **No support is promised.** Bug reports are welcome.

## Licence

GPL-3.0-or-later. See [LICENSE](LICENSE). Commercial licences: license@pixelcircus.com — Copyright (C) 2026 Dr. R. Henkel.