from __future__ import annotations
import argparse, json, sys
from . import __version__
from .linter import MEAS_NS_DEFAULT, ONE_Q_NS_DEFAULT, TWO_Q_NS_DEFAULT, lint
from .sarif import to_sarif

NATIVE = {"ibm": ["rz", "sx", "x", "ecr", "cz", "id"], "ionq": ["rx", "ry", "rz", "rxx", "u"], "rigetti": ["rx", "rz", "cz", "iswap"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="qasm-lint", description="Static checks for OpenQASM 2/3 circuits.")
    ap.add_argument("files", nargs="+", help="OpenQASM files to check; '-' reads standard input")
    ap.add_argument("--native", help="comma gate list or preset: " + ",".join(NATIVE))
    ap.add_argument("--t2-us", type=float, help="coherence budget in microseconds")
    ap.add_argument("--one-q-ns", type=float, default=ONE_Q_NS_DEFAULT, help="one-qubit gate time for Q007 (default %(default)s)")
    ap.add_argument("--two-q-ns", type=float, default=TWO_Q_NS_DEFAULT, help="two-qubit gate time for Q007 (default %(default)s)")
    ap.add_argument("--meas-ns", type=float, default=MEAS_NS_DEFAULT, help="measurement time for Q007 (default %(default)s)")
    ap.add_argument("--format", choices=["text", "json", "sarif"], default="text")
    ap.add_argument("--fail-on", choices=["error", "warning", "never"], default="error")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    native = NATIVE.get(a.native, [g.strip() for g in a.native.split(",") if g.strip()]) if a.native else None
    allf, out, by_path, unreadable = [], {}, {}, False
    for path in a.files:
        try:
            if path == "-":
                text = sys.stdin.read()
            else:
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
        except OSError as e:  # report it, but still check the other files and write the report
            print(f"qasm-lint: cannot read {path}: {e.strerror or e}", file=sys.stderr)
            unreadable = True; continue
        except UnicodeDecodeError as e:
            print(f"qasm-lint: cannot read {path}: not valid UTF-8 (byte {e.start})", file=sys.stderr)
            unreadable = True; continue
        res = lint(text, native=native, t2_us=a.t2_us, one_q_ns=a.one_q_ns, two_q_ns=a.two_q_ns, meas_ns=a.meas_ns)
        allf += res; out[path] = [x.__dict__ for x in res]; by_path[path] = res
        if a.format == "text":
            for x in res:
                print(f"{path}:{x}")
    if a.format == "json":
        print(json.dumps(out, indent=2))
    elif a.format == "sarif":
        print(json.dumps(to_sarif(by_path), indent=2))
    elif not allf and not unreadable:
        print("no findings")
    if unreadable:
        return 2
    levels = {"error": {"error"}, "warning": {"error", "warning"}, "never": set()}[a.fail_on]
    return 1 if any(x.severity in levels for x in allf) else 0


if __name__ == "__main__":
    sys.exit(main())
