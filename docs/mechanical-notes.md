# Mechanical design and fabrication notes

Based on the builder's account. Native model geometry and export extents have been inspected; physical fit, complete part mapping and printability have not been independently verified. Privacy-prepared geometry-only native copies are included in local staging.

## Files and reproducibility

The intended design distribution includes Blender `.blend` files and 11 owner-supplied STL exports received for review. See [printable-parts.md](printable-parts.md) for the candidate index and validation status. Export scale, fit, and slicer behavior are not yet validated. Builders may need printer-specific splits and adjustments. This is not an ongoing support commitment.

Some cuts were made in the builder's slicing workflow and are not represented in the Blender files. Splitting parts and preparing joints therefore requires adaptation to the printer's build volume and capabilities. A complete printable-parts index, orientation guide, and dimensional checks are still pending. Do not treat these notes as a complete assembly procedure.

## Actual materials and print choices

The builder used PLA for printed parts, TPU for easily removable supports, and 100% infill throughout. Full infill was selected for ease and a desired durable build; it is not a reproduction requirement or a validated strength specification. Builders may choose different materials, infill, and support strategies, but those alternatives have not been tested as part of this release. Strength, temperature tolerance, fit, mass, and material use need evaluation for the chosen process. Exact print profiles and TPU support-interface settings are not yet documented.

## Posts, adhesive, and battery access

The battery-retaining posts are required in the builder's design. Some parts, including the battery-retaining posts and middle post, may need epoxy. Exact adhesive, preparation, joint geometry, and cure details remain to be documented.

The middle post is optional but recommended by the builder. For the actual build, a dovetail cut was added at its bottom in the slicer so a base could be epoxied in place while the post remained removable. Removing that post assists battery removal. That slicer modification must not be assumed to exist in the distributed Blender geometry.

## Covers and case drilling

The top covers use heat-set threaded inserts to fasten the covers to the case. Assembly requires drilling the case. Insert dimensions, screw sizes, hole locations, and tolerances still need verification against the final design and physical build.

The builder recommends beveled screw heads with a matching countersink so the heads sit flush, close-fitting interfaces, careful hole alignment, and sealing around openings to reduce water entry. The intended sealant and its compatibility still need confirmation. No drilling template is validated. Establish alignment and fit before irreversible case drilling: an error may require replacing the case or adapting the design to the misplaced hole.

The modified and gasketed case has no established ingress-protection or waterproofing rating. Sealant, countersinking, and tight fits do not establish such a rating.
