"""Instruction decoder driven entirely by spec/isa.json."""
import json
from pathlib import Path

DEFAULT_SPEC = Path(__file__).resolve().parents[2] / "spec" / "isa.json"


class Isa:
    def __init__(self, path=DEFAULT_SPEC):
        spec = json.loads(Path(path).read_text())
        self.entries = spec["instructions"]
        # {"alu": {0: "mov", ...}, ...}
        self.tables = {name: {row["value"]: row["name"] for row in rows}
                       for name, rows in spec["tables"].items()}

    def decode(self, word):
        """(id, mnemonic, fields) or None if the word is ILLEGAL.

        Enum fields decode to their table name, every other field to its integer value.
        """
        hits = [hit for entry in self.entries if (hit := self._match(entry, word))]
        # decode_rule: "legal iff exactly one instruction entry matches"
        return hits[0] if len(hits) == 1 else None

    def _match(self, entry, word):
        if word & entry["match_mask"] != entry["match_value"]:
            return None
        if word & entry["must_be_zero_mask"]:
            return None
        fields = {}
        for f in entry["fields"]:
            value = word >> f["lo"] & (1 << f["hi"] - f["lo"] + 1) - 1
            if not f["min"] <= value <= f["max"]:
                return None
            if f["kind"] == "enum":
                if value not in f["values"]:
                    return None
                value = self.tables[f["table"]][value]
            fields[f["name"]] = value
        mnemonic = entry["mnemonic"] or fields[entry["mnemonic_from"]]
        return entry["id"], mnemonic, fields
