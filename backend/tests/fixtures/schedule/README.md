# Pinned source regression fixture

`source.py.txt` is `schedule/__init__.py` from
[dbader/schedule@82a43db1b938d8fdf60103bd41f329e06c8d3651](https://github.com/dbader/schedule/blob/82a43db1b938d8fdf60103bd41f329e06c8d3651/schedule/__init__.py).

Git blob SHA: `8e12eeb74ed0ccc20991bb96f0f738a1b339228d`.
The original MIT license is preserved in `LICENSE.txt`.

This fixture is parsed/read as text, never imported or executed. It is separate
from the synthetic offline-demo fixtures in `app/fixtures.py`. Keeping the full
source retains competing chunks that exposed the missing-method regression.
