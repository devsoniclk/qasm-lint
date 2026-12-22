# qasm-lint

**Catch quantum circuit bugs before you pay for hardware time.**

Quantum jobs are queued, expensive and noisy, so a wrong circuit can waste hours and still return plausible-looking histograms. `qasm-lint` statically checks OpenQASM 2 and 3 circuits the way a linter checks code.

```bash
pip install git+https://github.com/devsoniclk/qasm-lint
qasm-lint examples/bell_bugs.qasm --native ibm --t2-us 100
```

```
examples/bell_bugs.qasm:3: INFO Q003 qubit q[2] is declared but never used
examples/bell_bugs.qasm:5: WARNING Q005 gate 'h' is not in the target native set ['cz', 'ecr', 'id', 'rz', 'sx', 'x']
examples/bell_bugs.qasm:6: WARNING Q005 gate 'cx' is not in the target native set ['cz', 'ecr', 'id', 'rz', 'sx', 'x']
examples/bell_bugs.qasm:6: ERROR Q006 'cx' uses the same qubit twice
examples/bell_bugs.qasm:7: WARNING Q005 gate 'cx' is not in the target native set ['cz', 'ecr', 'id', 'rz', 'sx', 'x']
examples/bell_bugs.qasm:9: WARNING Q004 gate on q[0] after measurement on line 8 without reset
examples/bell_bugs.qasm:10: ERROR Q002 index q[4] out of range (size 3)
```

The `Q005` lines say the circuit still needs transpiling for IBM hardware; the errors are real bugs. The command exits 1 because errors were found.

## Rules

| code | severity | check |
|---|---|---|
| Q001 | error | undeclared register |
| Q002 | error | index out of range |
| Q003 | info | qubit declared but never used |
| Q004 | warning | gate after mid-circuit measurement without `reset` |
| Q005 | warning | gate outside the target's native set (`--native ibm\|ionq\|rigetti` or a list) |
| Q006 | error | multi-qubit gate uses the same qubit twice |
| Q007 | warning | critical-path duration exceeds your T2 coherence budget (`--t2-us`) |
| Q008 | warning | missing `OPENQASM` header |
| Q009 | info | circuit never measures |
| Q010 | error | an operand cannot be parsed, or a slice selects no qubits (`q[3:1]`) |
| Q011 | info | a statement outside the subset qasm-lint understands was not checked |
| Q012 / Q013 | warning / error | unknown gate / wrong number of qubits |
| Q014 | error | `measure` writes a different number of qubits than classical bits |
| Q015 | error | a gate broadcasts over registers of different sizes |
| Q016 | error | a register name is declared twice |

To accept a finding on purpose, add a comment to the line it is reported on: `x q[0]; // qasm-lint: disable=Q004` (several codes are separated by commas or spaces, and any words after the codes are ignored, so `// qasm-lint: disable=Q004 ancilla reuse` records why). Q007 and Q009 are reported on line 1, so put their comment after the `OPENQASM` header.

Timing for Q007 uses simple defaults (35 ns one-qubit gate, 300 ns two-qubit gate, 1 µs measurement); set your device's numbers with `--one-q-ns`, `--two-q-ns` and `--meas-ns`, or the matching `lint()` arguments. OpenQASM 3 `delay[...]` statements with a time unit (`ns`, `us`, `ms`, `s`) add their idle time to the estimate; `dt` delays depend on the device and are not counted. The qubits used in a `box` leave it together, and a box with a duration (`box[2us] { ... }`) lasts at least that long. Native gate presets are approximations: check your provider's current backend list.

Scope: flat, gate-level circuits (what transpilers emit). Custom `gate` definitions, OpenQASM 2 `opaque` declarations, OpenQASM 3 modifiers (`ctrl @`, `negctrl @`, `inv @`, `pow(k) @`), the built in global phase gate (`gphase(pi);`, `ctrl @ gphase(a) q[0];`), the `nop` statement, physical qubits (`$0`, `$1`, as in circuits transpiled for a backend), register slices (`q[0:3]`, `q[0:2:6]`), negative indices that count from the end (`q[-1]`, `q[-2:-1]`), index sets (`q[{0, 2, 5}]`) and `let` aliases (including `a ++ b`) are recognised; OpenQASM 3 classical declarations such as `input float[64] theta;`, `output bit[2] c;` and `bit[2] c = measure q;` are accepted, as are assignments such as `i = i + 1;` and `c[0] = 1;` (a bit index is range checked), and `const int` values and simple expressions of them (`+`, `-`, `*`, parentheses) can size a register or index one, as in `qubit[SIZE] q;` and `z q[SIZE - 2];`. Pragma lines (`pragma ...`, `#pragma braket verbatim`), annotations (`@reversible`), `extern` and `defcalgrammar` declarations and `cal`/`defcal` blocks are skipped. Statements under `if` and `else` are checked too (a gate conditioned on a measurement result is feed-forward, so it is not reported as Q004), and so are the statements in a `box`; loops and subroutine bodies are skipped, not interpreted, though a qubit register named in a loop, or in any statement reported as Q011 (a subroutine call, a `switch`), counts as used and a `measure` there counts for Q009.

`--format json` for tooling, `--format sarif` for GitHub code scanning (see below), `--fail-on error|warning|never` for CI, and `-` in place of a file name reads the circuit from standard input. Exit codes: 0 clean, 1 findings at or above `--fail-on`, 2 a file could not be read (the other files are still checked and reported). Zero dependencies, Python 3.10+. MIT.

## GitHub code scanning

```yaml
- run: pip install git+https://github.com/devsoniclk/qasm-lint
- run: qasm-lint circuits/*.qasm --format sarif --fail-on never > qasm-lint.sarif
- uses: github/codeql-action/upload-sarif@v3
  with:
    sarif_file: qasm-lint.sarif
```

Findings then show up as annotations on the pull request and in the Security tab.
