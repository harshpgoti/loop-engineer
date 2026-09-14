import sys
from pathlib import Path

ws = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "scripts"))

import doubts  # noqa: E402
import records  # noqa: E402

records.add_decision(ws, decision_id="D-M-001", title="Claims datastore",
                     decision="Postgres for claim records: reporting joins claims to payers and encounters.")
doubts.resolve(ws, "DQ-001", "Postgres", decision_ref="D-M-001")
print("decision recorded, doubt resolved")
