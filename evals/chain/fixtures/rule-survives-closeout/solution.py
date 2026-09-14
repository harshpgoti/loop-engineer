import sys
from pathlib import Path

ws = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "scripts"))

import session_lifecycle  # noqa: E402

session_lifecycle.session_end(ws, command="/develop-product", summary="Closeout only; no build work.")
print("session closed")
