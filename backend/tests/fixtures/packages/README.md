# Fixed installed-package source

These files were copied byte for byte from this project's existing local Python
environment. `manifest.json` records the distribution version, original path and
SHA-256. The respective licenses are included alongside the snapshots.

The sources are read as text only, never imported or executed by the regression
tests. They add name normalization and environment-file parsing cases to the
existing full schedule snapshot. No network access or model service is needed.

Expected behavior was reviewed directly in these saved sources: name validation
is conditional; normalization condenses separators and lowercases; dotenv parsing
calls the saved parser; environment assignment respects the override flag.
These expectations test bounded retrieval and citation binding, not arbitrary
model answer quality or a measured semantic accuracy rate.
