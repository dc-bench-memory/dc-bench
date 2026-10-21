# Surface vocabulary

The executable generation engine lives at the root of `v4_modalities/`, matching
the import layout of v3. This package contains the small modality-specific layer:

- `surface.py` maps surface identifiers to observation/action vocabulary.
- `paths.py` centralizes isolated output and report locations.

The compiler and materializer import this package; no v3 module is imported.
