"""SARIF 2.1.0 output, the format GitHub code scanning and most CI dashboards read."""
from __future__ import annotations
from pathlib import PurePath
from typing import Dict, List
from urllib.parse import quote

from . import __version__
from .linter import Finding

RULES = {
    "Q001": "undeclared register",
    "Q002": "register index out of range",
    "Q003": "qubit declared but never used",
    "Q004": "gate after mid-circuit measurement without reset",
    "Q005": "gate outside the target's native set",
    "Q006": "multi-qubit gate uses the same qubit twice",
    "Q007": "estimated duration exceeds the T2 coherence budget",
    "Q008": "missing OPENQASM header",
    "Q009": "circuit never measures",
    "Q010": "operand cannot be parsed",
    "Q011": "statement not checked",
    "Q012": "unknown gate",
    "Q013": "wrong number of qubits for the gate",
    "Q014": "measure writes a different number of qubits than classical bits",
    "Q015": "gate broadcasts over registers of different sizes",
    "Q016": "register declared twice",
}
LEVEL = {"error": "error", "warning": "warning", "info": "note"}


def _uri(path: str) -> str:
    """SARIF locations are URI references: use forward slashes and escape spaces, '#' and '%'."""
    return "stdin" if path == "-" else quote(PurePath(path).as_posix())


def to_sarif(results: Dict[str, List[Finding]]) -> dict:
    """Build a SARIF log from ``{path: findings}``."""
    rule_ids = sorted({f.code for fs in results.values() for f in fs} | set(RULES))
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {
                "name": "qasm-lint",
                "version": __version__,
                "informationUri": "https://github.com/devsoniclk/qasm-lint",
                "rules": [{"id": r, "shortDescription": {"text": RULES.get(r, r)}} for r in rule_ids],
            }},
            "results": [{
                "ruleId": f.code,
                "level": LEVEL.get(f.severity, "note"),
                "message": {"text": f.message},
                "locations": [{"physicalLocation": {
                    "artifactLocation": {"uri": _uri(path)},
                    "region": {"startLine": max(f.line, 1)},
                }}],
            } for path, fs in results.items() for f in fs],
        }],
    }
