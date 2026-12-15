# Contributing

For a bug report, describe the hardware, OS version, observed behavior and reproduction steps. Remove passwords, Wi-Fi profiles, tokens, location coordinates, personal content and full unreviewed logs before sharing them.

For software changes, use a branch and pull request. Explain the problem, resulting behavior and checks performed. Keep runtime data outside the repository. Test hardware-dependent changes on separate media with a recovery path; do not assume the original kit's storage layout or GPIO wiring.

For hardware changes, include editable sources, the affected exported diagrams/parts, and any fit or electrical validation limits. Wire colors in the diagrams represent function, not insulation specifications.

Original contributions follow the applicable scope in [LICENSING.txt](LICENSING.txt). Retain third-party notices and document changes where their terms require it. Changes to checksummed files require updating `SHA256SUMS`; installer changes also require updating the bootstrap manifest and appropriate testing. Do not relabel earlier hardware results as validating new behavior.
