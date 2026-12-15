# Candidate printable-parts index

Inventory of 11 owner-supplied STL exports, with two additional fuse-holder exports listed below. Reviewed copies are included in the local release tree. Names are preserved exactly, including original spelling. The builder confirms that the designs were made in millimeters and the STLs are intended to import at 1 unit = 1 mm. Listed extents are X × Y × Z coordinate spans interpreted in millimeters, rounded to two decimals; physical dimensions and fit have not been independently verified. Quantity installed, remaining model-to-export correspondence, orientation, supports, and print validation remain pending.

| Supplied filename | Export extent (mm, intended scale) | Initial mesh check |
| --- | --- | --- |
| Battery Anchor Post.stl | 50 × 14 × 78 | No flagged incidence/zero-area issues |
| Battery Anchor Side Post.stl | 80 × 4 × 14 | No flagged incidence/zero-area issues; 12 triangles |
| Battery Anchor.stl | 180 × 201.50 × 29 | 1 edge used by more than two triangles |
| Battery-Compartment Case Cover (Left).stl | 240.46 × 208.21 × 17.75 | 22 zero-area triangles; 1 single-use edge; 15 edges used more than twice |
| Battery-Compartment Case Cover (Right).stl | 240.46 × 127.09 × 45 | 2 edges used more than twice |
| High Amperage Compartment.stl | 56 × 198 × 85 | No flagged incidence/zero-area issues |
| Low Aperage Compartment.stl | 180 × 122 × 86 | 4 single-use edges |
| Pi 5 Platform_Low Aperage Compartment Insert.stl | 170.50 × 113 × 55.50 | 5 zero-area triangles; 4 edges used more than twice |
| Screen Panel GPS Cover.stl | 34 × 5.44 × 13.09 | No flagged incidence/zero-area issues |
| Screen Panel.stl | 309.20 × 232.50 × 21.99 | No flagged incidence/zero-area issues |
| Storge Cover_Left Cover (Snap Fit).stl | 81 × 174 × 9 | 71 zero-area triangles; 3 single-use edges; 86 edges used more than twice |

Checks used exact matching of vertex coordinates and counted triangle use of each undirected edge. All files have consistent binary STL structure and finite coordinates. A clean result in this limited check does not establish a printable or watertight solid. Flagged edges can result from coincident geometry or other mesh problems and require review in a slicer or modeling tool. No automatic repairs have been applied. Self-intersections, normals, wall thickness, tolerances, and physical performance have not been tested.

## Printing guidance status

The builder identifies Battery Anchor Side Post.stl as the export of the new Battery Anchor Side Post object added to the revised Covers and Supports.blend. The builder expects the STLs to be usable; no explicit slicer-warning, repair, or exact-export print-test results have been supplied. The initial mesh findings above remain open pending validation.

See [mechanical-notes.md](mechanical-notes.md) for the actual build's PLA, TPU supports, and 100% infill choices. Import the exports using millimeters as intended by the builder. Exact orientations and support placement cannot yet be recommended from validated printing evidence. The full screen-panel span may require splitting for a particular printer depending on orientation and build volume. Do not assume earlier slicer-only dovetail or split operations are present in these exports.

Two additional exports were generated from the supplied native fuse-holder design using Blender 4.1.1: `Fuse Holder - Cylinder.stl` (approximately 37 × 9.75 × 24 mm native object spans) and `Fuse Holder - Cylinder.002.stl` (approximately 11 × 27.20 × 39 mm native object spans). These retain original object names and are newly exported, not owner-supplied print-tested parts. Installed quantities, roles, placement, slicer behavior and fit remain unverified.

## Local release preparation

The local staging tree now includes the eleven supplied exports plus the two fuse-holder exports under `hardware/stl/`. Supplied STL headers were replaced with a generic project attribution; all bytes containing triangles are unchanged. No geometry repairs were applied.

Five editable native designs are staged under `hardware/cad/`. Geometry-only copies omit original scene/editor state, material setups, images and hidden file-browser paths. Vertex coordinates and face topology were checked against the source; object transform coefficients were checked within 0.0001. These privacy-prepared copies preserve modeling geometry, not the original presentation setup. The unchanged originals remain private.
