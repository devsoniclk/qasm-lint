# Changelog

## Unreleased

### New features
- A `// qasm-lint: disable=Q004,Q003` comment silences those codes on the line it is written on. Codes may be separated by commas or spaces and followed by a reason.

### Better parsing
- Statements inside an OpenQASM 3 `box` are checked instead of skipped, and a box's stated duration counts toward the Q007 estimate; a qubit used only in a box used to be reported as unused.
- The OpenQASM 3.2 `nop` statement is understood: its operands are checked and count as used, and it is no longer an unknown gate.
- OpenQASM 2 `opaque` gate declarations are accepted, and calls to the declared gate are arity checked.
- Statements under `if` and `else`, including the OpenQASM 2 form `if(c==1) x q[1];`, are checked; a gate conditioned on a measurement is not reported as Q004.
- OpenQASM 3 `bit` declarations marked `input` or `output` or given a value, including `bit[2] c = measure q;`, are understood; the measurement in the initializer is checked like any other.
- OpenQASM 3 pragma lines such as `#pragma braket verbatim` and annotations such as `@reversible` end at the line break, so they no longer swallow the statement after them.
- OpenQASM 3 `extern` and `defcalgrammar` declarations are accepted instead of being reported as unknown gates with unparseable operands.
- Names may contain non ASCII letters, as OpenQASM 3 allows, so a parameter written `input float[64] θ;` and used as `rz(θ) q[0];` is no longer an unknown gate with an unparseable operand.
- The OpenQASM 3 built in `gphase` is a known gate that takes no qubits, so `gphase(pi/2);` is no longer an unchecked statement and `ctrl @ gphase(a) q[0];` is no longer an unknown gate.
- Negative OpenQASM 3 indices such as `q[-1]` count from the end of the register, and slices accept negative bounds and steps (`q[3:-1:0]`), instead of being reported as Q010.
- OpenQASM 3 index sets such as `q[{0, 2}]` select those qubits; the braces used to be read as a block, so the statement was split in two and left unchecked.
- OpenQASM 3 register slices such as `q[0:1]` and `q[0:2:6]` and `let` aliases (including `a ++ b`) are understood and take part in every check.

### Fixes
- When one input file cannot be read, the other files are still checked and the JSON or SARIF report is still written, and the exit code is 2; the run used to stop at that file, so a SARIF upload got an empty file.
- Classical assignments such as `i = i + 1;` and `a += pi;` are accepted; they used to be read as a call to an unknown gate with an unparseable operand, a Q010 error. An index written by `c[2] = 0;` is range checked.
- Qubits used only inside a `for` or `while` loop, a `switch` or a subroutine call are no longer reported as Q003 unused, and a `measure` there keeps Q009 quiet; those statements are still not interpreted.
- A slice with a mistyped bound, such as `q[0:10000000000]`, is reported as Q002 at once; the linter used to build the whole range first, which took seconds or ran out of memory.
- Integer `const` expressions such as `q[SIZE - 2]`, `qubit[n + 1] q;` and `const int m = n + 1;` are evaluated, as OpenQASM 3 requires; an index written with a const used to be a Q010 error and a size written as an expression left the register undeclared.
- The register an `if` tests is checked, so `if(cc==1) x q[0];` with no register `cc` is Q001 and `if (c[2])` on a two bit register is Q002; a branch on a misspelt register used to pass silently.
- `//`, `/*` and `;` inside a quoted string, as in `include "lib//gates.inc";`, no longer start a comment or end the statement, which used to hide the declarations that followed.
- A `delay` with no operands also idles physical qubits such as `$0`, so the Q007 estimate for transpiled circuits includes it.

## 0.2.0 (2026-12-21)

### New checks
- Q014: `measure` writes a different number of qubits than classical bits.
- Q015: a gate broadcasts over registers of different sizes.
- Q016: a register name is declared twice; the first declaration is kept.

### Better parsing
- Bare OpenQASM 3 `measure q;` statements count as measurements.
- Gate parameters with nested parentheses, such as `rz(2*(pi/4)) q[0];`, are parsed.
- Every gate in `qelib1.inc` and `stdgates.inc` is known and arity checked.
- OpenQASM 3 modifiers (`ctrl @`, `negctrl(n) @`, `inv @`, `pow(k) @`) are understood, including the control qubits they add.
- Calls to gates defined in the file are checked against the definition's qubit count.

### Fixes
- Q009 no longer fires for circuits that measure a qubit and then reset it.
- Q006 catches broadcast operands that pair a qubit with itself, such as `cx q, q;`.
- Q003 points at the line that declares the register instead of line 1.
- A bare `barrier;` synchronises every declared qubit, so the Q007 estimate is no longer too short.

### Command line
- `-` reads a circuit from standard input; an unreadable file exits 2 with a short message instead of a traceback.
- `--native "h, cx"` ignores spaces around gate names.
- `--one-q-ns`, `--two-q-ns` and `--meas-ns` set the Q007 timing model.
- `--format sarif` writes SARIF 2.1.0 for GitHub code scanning.

### Project
- Requires Python 3.10 or newer; CI tests 3.10 to 3.14 and runs the installed console script.
- The README example shows the command's real output.

## 0.1.0

- Initial release.
