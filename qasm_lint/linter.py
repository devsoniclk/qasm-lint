"""Line/statement level OpenQASM 2/3 linter. Covers the flat gate-level subset
that compilers emit (declarations, gate calls, measure, reset, barrier), including
statements guarded by if/else. Loops, subroutines and custom gate bodies are
skipped, not interpreted."""
from __future__ import annotations
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Set, Tuple

GATE_ARITY = {"id": 1, "x": 1, "y": 1, "z": 1, "h": 1, "s": 1, "sdg": 1, "t": 1, "tdg": 1, "sx": 1, "sxdg": 1,
              "rx": 1, "ry": 1, "rz": 1, "u": 1, "u1": 1, "u2": 1, "u3": 1, "p": 1, "U": 1,
              "cx": 2, "CX": 2, "cy": 2, "cz": 2, "ch": 2, "swap": 2, "crx": 2, "cry": 2, "crz": 2, "cp": 2,
              "cu1": 2, "cu3": 2, "ecr": 2, "rzz": 2, "rxx": 2, "iswap": 2, "ccx": 3, "cswap": 3,
              # remaining gates defined in qelib1.inc (OpenQASM 2) and stdgates.inc (OpenQASM 3)
              "u0": 1, "phase": 1, "csx": 2, "cu": 2, "cphase": 2, "rccx": 3,
              "rc3x": 4, "c3x": 4, "c3sqrtx": 4, "c4x": 5,
              # OpenQASM 3 built in global phase: 'gphase(pi);', or 'ctrl @ gphase(a) q[0];' for a relative phase
              "gphase": 0}
# OpenQASM 3 identifiers may start with any Unicode letter (exporters write parameters such as 'θ'),
# so every name below is matched as [^\W\d]\w*: a letter or '_' followed by word characters
TWO_Q_NS_DEFAULT = 300.0
ONE_Q_NS_DEFAULT = 35.0
MEAS_NS_DEFAULT = 1000.0
SKIP_BLOCK = re.compile(r"^\s*(gate|def|if|for|while|cal|defcal)\b")
# OpenQASM 3 'box[100ns] { ... }' or 'box { ... }': its body always runs once, inside a timing scope
BOX = re.compile(r"box\s*(?:\[([^\]]*)\])?\s*\{(.*)\}", re.S)
BOX_END = "\0box end"  # work item that closes the innermost open box
# OpenQASM 3 classical declaration, e.g. 'input float[64] theta;' or 'const int n = 3;'
CLASSICAL = re.compile(r"(?:(const|input|output)\s+)?(bool|int|uint|float|angle|complex|duration|stretch|array)\b"
                       r"\s*(?:\[[^;]*?\])?\s*([^\W\d]\w*)\s*(?:=\s*(.+?))?\s*;")


@dataclass
class Finding:
    code: str
    severity: str  # error | warning | info
    line: int
    message: str

    def __str__(self):
        return f"{self.line}: {self.severity.upper()} {self.code} {self.message}"


# a quoted string (as in 'include "lib//gates.inc";') is text, so comment markers in it start no comment
STRING_OR_COMMENT = re.compile(r"\"[^\"\n]*\"|'[^'\n]*'|/\*.*?\*/|//[^\n]*", re.S)


def _strip_comments(src: str) -> str:
    def drop(m: re.Match) -> str:
        t = m.group(0)
        return t if t[0] in "\"'" else "\n" * t.count("\n")
    return STRING_OR_COMMENT.sub(drop, src)


# codes are separated by commas or spaces; anything after the last code is a free form reason
SUPPRESS = re.compile(r"//\s*qasm-lint\s*:\s*disable\s*=\s*([A-Za-z]+\d+(?:[\s,]+[A-Za-z]+\d+)*)")


def _suppressions(src: str) -> Dict[int, Set[str]]:
    """Map line number -> codes silenced by a '// qasm-lint: disable=Q004,Q005' comment on that line."""
    out: Dict[int, Set[str]] = {}
    for n, text in enumerate(src.split("\n"), 1):  # count lines exactly as _statements does
        m = SUPPRESS.search(text)
        if m:
            out[n] = {c.upper() for c in re.split(r"[\s,]+", m.group(1))}
    return out


# OpenQASM 3 pragmas ('pragma ...' or '#pragma ...') and annotations ('@reversible') run to the
# end of their line and have no ';', so they must not be glued onto the statement that follows
DIRECTIVE = re.compile(r"^[ \t]*(?:#?pragma\b|@[^\W\d][\w.]*)[^\n]*", re.M)


def _statements(src: str, collapse: bool = True) -> List[Tuple[int, str]]:
    out, buf, start, line, depth, quote, square = [], "", 1, 1, 0, "", 0
    for ch in DIRECTIVE.sub("", _strip_comments(src)):
        if not buf.strip():
            start = line
        if ch == "\n":
            line += 1
            quote = ""  # a string never spans lines
        if quote or ch in "\"'":  # braces and ';' inside a quoted string are text
            quote = "" if ch == quote else (quote or ch)
            buf += ch
            continue
        if ch in "[];":  # a ';' closes any bracket a malformed statement left open
            square = 0 if ch == ";" else max(square + (1 if ch == "[" else -1), 0)
        if ch in "{}" and square:  # 'q[{0, 2}]' is an index set, not a block
            buf += ch
            continue
        if ch == "{":
            depth += 1
        if ch == "}":
            depth -= 1
            if depth <= 0:  # an unmatched '}' must not swallow the rest of the file
                depth = 0
                out.append((start, buf + ch)); buf = ""; continue
        buf += ch
        if ch == ";" and depth == 0:
            out.append((start, buf)); buf = ""
    if buf.strip():
        out.append((start, buf))
    # collapse whitespace so a statement written over several lines parses like one line;
    # collapse=False keeps the newlines, so line numbers inside a block can still be counted
    return [(n, " ".join(s.split()) if collapse else s.strip()) for n, s in out if s.strip()]


def _split_gate_call(s: str) -> Optional[Tuple[str, str, str]]:
    """Split 'name(params) operands;' into its parts, allowing nested parentheses
    in the parameter list, e.g. 'rz(2*(pi/4)) q[0];'."""
    m = re.match(r"([^\W\d]\w*)(\s*)", s)
    if not m:
        return None
    name, i, params = m.group(1), m.end(), ""
    if i < len(s) and s[i] == "(":
        depth, j = 0, i
        while j < len(s):
            depth += {"(": 1, ")": -1}.get(s[j], 0)
            if depth == 0:
                break
            j += 1
        if depth:
            return None
        params, i = s[i:j + 1], j + 1
    rest = s[i:]
    if params and rest.strip() == ";" and GATE_ARITY.get(name) == 0:
        return name, params, ""  # the built in 'gphase(pi);' acts on no qubits
    if not params and not m.group(2):
        return None  # a gate name must be followed by whitespace before its operands
    m = re.fullmatch(r"\s*(.+?)\s*;", rest)
    if not m:
        return None
    return name, params, m.group(1)


DURATION = re.compile(r"((?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(ns|us|\u00b5s|\u03bcs|ms|s)")
NS_PER = {"ns": 1.0, "us": 1e3, "\u00b5s": 1e3, "\u03bcs": 1e3, "ms": 1e6, "s": 1e9}


def _duration_ns(text: str) -> Optional[float]:
    """Nanoseconds for a literal like '100ns' or '1.5us'; None for 'dt' units or expressions."""
    m = DURATION.fullmatch(text.strip())
    return float(m.group(1)) * NS_PER[m.group(2)] if m else None


def _branch_body(s: str) -> Optional[Tuple[int, str, str]]:
    """For 'if (cond) stmt;', 'if (cond) { ... }' or 'else ...', return where the
    guarded code starts in s, the code itself (braces removed) and the condition ('' for else)."""
    m = re.match(r"if\s*\(", s)
    if m:
        depth, j = 1, m.end()
        while j < len(s) and depth:
            depth += {"(": 1, ")": -1}.get(s[j], 0)
            j += 1
        if depth:
            return None
        cond = s[m.end():j - 1]
    else:
        m = re.match(r"else\b", s)
        if not m:
            return None
        j, cond = m.end(), ""
    while j < len(s) and s[j].isspace():
        j += 1
    body = s[j:]
    if body.startswith("{") and body.endswith("}"):
        return j + 1, body[1:-1], cond
    return j, body, cond


# a condition that tests one register or bit, as in OpenQASM 2 'c==1' or OpenQASM 3 'c[0]', '!c[0]' or 'c != 0'
CONDITION = re.compile(r"!?\s*(.+?)\s*(?:(?:==|!=|<=|>=|<|>)\s*(?:-?\d+|true|false))?")


# OpenQASM 3 classical assignment 'i = i + 1;', 'a += pi;' or 'c[0] = 1;'
ASSIGN = re.compile(r"([^\W\d]\w*)\s*(\[[^\]]*\])?\s*(?:\*\*|<<|>>|[-+*/%&|^~])?=(?!=)\s*(.+?)\s*;")
MODIFIER = re.compile(r"\s*(?:((?:neg)?ctrl)\s*(?:\(\s*(\d+)\s*\))?|inv|pow\s*\([^@]*?\))\s*@\s*")
# a register, a physical qubit '$0', one qubit 'q[2]', an OpenQASM 3 inclusive slice 'q[0:3]' / 'q[0:2:6]'
# or an index set 'q[{0, 2, 5}]'; OpenQASM 3 indices may be negative and count from the end, so 'q[-1]' is the last qubit
OPERAND = re.compile(r"(\$\d+|[^\W\d]\w*)\s*(?:\[\s*(?:(-?\d+)\s*(?::\s*(-?\d+)\s*(?::\s*(-?\d+)\s*)?)?"
                     r"|\{\s*(-?\d+(?:\s*,\s*-?\d+)*)\s*\}\s*)\])?")


def _operands(text: str) -> List[str]:
    """Split a comma separated operand list, keeping the commas of an index set 'q[{0, 2}]' inside it."""
    out, buf, depth = [], "", 0
    for ch in text:
        depth += {"[": 1, "]": -1}.get(ch, 0)
        if ch == "," and depth <= 0:
            out.append(buf); buf = ""
        else:
            buf += ch
    return out + [buf]


CONST_TOKEN = re.compile(r"\s*(?:(\d+)|([^\W\d]\w*)|(.))")


def _const_int(text: str, consts: Dict[str, int]) -> Optional[int]:
    """Value of an integer expression built from literals, const names, + - * and parentheses,
    such as 'SIZE - 2'; None for anything else. OpenQASM 3 evaluates these at compile time."""
    toks, pos, text = [], 0, text.strip()
    while pos < len(text):
        m = CONST_TOKEN.match(text, pos)
        num, name, op = m.groups()
        if name is not None and name not in consts or op is not None and op not in "+-*()":
            return None
        toks.append(int(num) if num else consts[name] if name else op)
        pos = m.end()
    at = 0

    def peek():
        return toks[at] if at < len(toks) else None

    def atom():
        nonlocal at
        t = peek(); at += 1
        if t == "-":
            v = atom()
            return None if v is None else -v
        if t == "(":
            v = expr()
            if v is None or peek() != ")":
                return None
            at += 1
            return v
        return t if isinstance(t, int) else None

    def term():
        nonlocal at
        v = atom()
        while v is not None and peek() == "*":
            at += 1
            w = atom()
            v = None if w is None else v * w
        return v

    def expr():
        nonlocal at
        v = term()
        while v is not None and peek() in ("+", "-"):
            op = peek(); at += 1
            w = term()
            v = None if w is None else v + w if op == "+" else v - w
        return v

    try:
        v = expr() if toks else None
    except RecursionError:  # absurdly deep parentheses
        return None
    return v if at == len(toks) else None


def _qubit(b: Tuple[str, int]) -> str:
    return b[0] if b[0].startswith("$") else f"{b[0]}[{b[1]}]"


def lint(src: str, native: Optional[Sequence[str]] = None, t2_us: Optional[float] = None,
         one_q_ns: float = ONE_Q_NS_DEFAULT, two_q_ns: float = TWO_Q_NS_DEFAULT, meas_ns: float = MEAS_NS_DEFAULT) -> List[Finding]:
    return _lint(src, native, t2_us, one_q_ns, two_q_ns, meas_ns)[0]


def _lint(src: str, native: Optional[Sequence[str]], t2_us: Optional[float],
          one_q_ns: float, two_q_ns: float, meas_ns: float) -> Tuple[List[Finding], float]:
    """Run every check; also return the critical path length in microseconds."""
    f: List[Finding] = []
    qregs: Dict[str, int] = {}
    decl_line: Dict[str, int] = {}
    cregs: Dict[str, int] = {}
    used: Set[Tuple[str, int]] = set()
    measured: Dict[Tuple[str, int], int] = {}
    ever_measured = False
    clock: Dict[Tuple[str, int], float] = {}
    custom: Dict[str, int] = {}  # gate name -> number of qubit arguments
    physical: Set[str] = set()  # OpenQASM 3 hardware qubits ($0, $1, ...), which need no declaration
    consts: Dict[str, int] = {}  # OpenQASM 3 integer constants, usable as register sizes
    classical: Set[str] = set()  # OpenQASM 3 classical variables such as 'int n;', which a condition may test
    aliases: Dict[str, Tuple[str, List[Tuple[str, int]]]] = {}  # 'let' name -> (kind, bits it stands for)
    measuring_defs: Set[str] = set()  # subroutines whose body measures
    if src.startswith("\ufeff"):  # editors on Windows often save UTF-8 with a byte order mark
        src = src[1:]
    stmts = _statements(src, collapse=False)
    if not stmts or not stmts[0][1].startswith("OPENQASM"):
        f.append(Finding("Q008", "warning", 1, "missing 'OPENQASM <version>;' header"))
    nat = set(native) if native else None

    def resolve(tok: str, line: int, regs: Dict[str, int], kind: str) -> List[Tuple[str, int]]:
        m = OPERAND.fullmatch(tok.strip())
        if not m:  # an index written with consts, as in 'q[SIZE - 2]' or 'q[0:n-1]'
            m = OPERAND.fullmatch(fold_index(tok.strip()))
        if not m:
            f.append(Finding("Q010", "error", line, f"cannot parse operand '{tok.strip()}'")); return []
        name, idx, chosen = m.group(1), m.group(2), m.group(5)
        if name.startswith("$"):
            if kind != "quantum" or idx is not None or chosen is not None:
                f.append(Finding("Q010", "error", line, f"cannot parse operand '{tok.strip()}'")); return []
            physical.add(name)
            return [(name, 0)]
        if aliases.get(name, ("",))[0] == kind:
            seq = aliases[name][1]
        elif name in regs:
            seq = [(name, i) for i in range(regs[name])]
        else:
            f.append(Finding("Q001", "error", line, f"undeclared {kind} register '{name}'")); return []
        if idx is None and chosen is None:
            return seq
        n = len(seq)
        if chosen is not None:
            picks = [int(i) for i in chosen.split(",")]
        elif m.group(3) is None:
            picks = [int(idx)]
        else:  # inclusive slice start:stop or start:step:stop; the step may be negative
            start = int(idx)
            step, stop = (1, int(m.group(3))) if m.group(4) is None else (int(m.group(3)), int(m.group(4)))
            start, stop = (v + n if v < 0 else v for v in (start, stop))
            rng = range(start, stop + (1 if step > 0 else -1), step) if step else range(0)
            if not rng:
                f.append(Finding("Q010", "error", line, f"empty range in operand '{tok.strip()}'")); return []
            # lazily, so a mistyped bound such as q[0:10000000000] stops at the first bad index
            picks = (i - n if i < 0 else i for i in rng)  # report an out of range start as written
        out = []
        for i in picks:
            if not -n <= i < n:
                f.append(Finding("Q002", "error", line, f"index {name}[{i}] out of range (size {n})")); return []
            out.append(seq[i])
        return out

    def fold_index(tok: str) -> str:
        """Rewrite const expressions inside the brackets of an operand as numbers."""
        m = re.fullmatch(r"(\$\d+|[^\W\d]\w*)\s*\[(.*)\]", tok)
        if not m:
            return tok
        inner = m.group(2).strip()
        braces = inner.startswith("{") and inner.endswith("}")
        parts = (inner[1:-1] if braces else inner).split("," if braces else ":")
        vals = [_const_int(p, consts) for p in parts]
        if None in vals:
            return tok
        body = ", ".join(map(str, vals)) if braces else ":".join(map(str, vals))
        return f"{m.group(1)}[{{{body}}}]" if braces else f"{m.group(1)}[{body}]"

    def skipped_use(s: str) -> bool:
        """A statement that is not interpreted (a loop, 'switch', a subroutine call) still uses the
        qubit registers it names, so they are not unused; return whether it measures."""
        for name in re.findall(r"(?<![\w$])[^\W\d]\w*", s):
            if aliases.get(name, ("",))[0] == "quantum":
                used.update(aliases[name][1])
            elif name in qregs:
                used.update((name, i) for i in range(qregs[name]))
        calls = set(re.findall(r"([^\W\d]\w*)\s*\(", s))
        return bool(re.search(r"\bmeasure\b", s) or calls & measuring_defs)

    def declare(name: str, size: int, quantum: bool, line: int) -> None:
        if name in qregs or name in cregs or name in aliases:
            f.append(Finding("Q016", "error", line,
                             f"register '{name}' is already declared on line {decl_line[name]}"))
            return
        (qregs if quantum else cregs)[name] = size
        decl_line[name] = line

    acts: List[Tuple[str, int]] = []  # every qubit each statement acts on, in order
    boxes: List[Tuple[int, Dict[Tuple[str, int], float], Optional[float]]] = []  # open boxes
    work = [(line, s, False) for line, s in reversed(stmts)]
    while work:
        line, s, conditional = work.pop()
        if s == BOX_END:  # the qubits a box used leave it together, after at least its stated duration
            mark, before, ns = boxes.pop()
            inside = set(acts[mark:])
            if inside:
                end = max(clock.get(b, 0.0) for b in inside)
                if ns is not None:
                    end = max(end, max(before.get(b, 0.0) for b in inside) + ns)
                for b in inside:
                    clock[b] = end
            continue
        if s.startswith(("OPENQASM", "include")):
            continue
        box = BOX.fullmatch(s)
        if box:
            dur = box.group(1)
            boxes.append((len(acts), dict(clock), _duration_ns(dur) if dur is not None else None))
            first = line + s[:box.start(2)].count("\n")
            work.append((line, BOX_END, conditional))
            work += [(first + n - 1, b, conditional) for n, b in reversed(_statements(box.group(2), collapse=False))]
            continue
        branch = _branch_body(s)
        if branch is not None:  # check the guarded statements; they may or may not run
            at, body, cond = branch
            c = CONDITION.fullmatch(cond.strip())
            name = OPERAND.fullmatch(c.group(1)) if c else None
            if name and name.group(1) not in classical | set(consts) | {"true", "false"} \
                    and not name.group(1).startswith("$"):
                resolve(c.group(1), line, cregs, "classical")  # a typo here would make the branch test nothing
            first = line + s[:at].count("\n")
            work += [(first + n - 1, b, True) for n, b in reversed(_statements(body, collapse=False))]
            continue
        s = " ".join(s.split())
        if SKIP_BLOCK.match(s):
            g = re.match(r"\s*gate\s+([^\W\d]\w*)\s*(?:\([^)]*\))?\s*([^{]*)\{", s)
            if g:
                custom[g.group(1)] = len([a for a in g.group(2).split(",") if a.strip()])
            d = re.match(r"def\s+([^\W\d]\w*)", s)
            if d and re.search(r"\bmeasure\b", s):
                measuring_defs.add(d.group(1))  # a call to it measures the qubits it is given
            if re.match(r"(for|while)\b", s):
                ever_measured = skipped_use(s) or ever_measured
            continue
        m = re.fullmatch(r"opaque\s+([^\W\d]\w*)\s*(?:\([^)]*\))?\s*([^;]*?)\s*;", s)
        if m:  # OpenQASM 2 gate declared without a body
            custom[m.group(1)] = len([a for a in m.group(2).split(",") if a.strip()]); continue
        if re.match(r"(extern|defcalgrammar)\b", s):  # OpenQASM 3 classical function and pulse grammar declarations
            continue
        m = CLASSICAL.fullmatch(s)
        if m:
            classical.add(m.group(3))
            value = (m.group(4) or "").strip()
            ever_measured = skipped_use(value) or ever_measured  # 'int r = f(q[0]);'
            if m.group(1) == "const" and m.group(2) in ("int", "uint"):
                n = _const_int(value, consts)  # 'const int m = n + 1;'
                if n is not None:
                    consts[m.group(3)] = n
            continue
        m = re.fullmatch(r"(?:(input|output)\s+)?(qubit|bit)\s*(?:\[([^\]]*)\])?\s+([^\W\d]\w*)"
                         r"\s*(?:=\s*(.+?)\s*)?;", s)
        size = 1 if m and m.group(3) is None else _const_int(m.group(3), consts) if m else None
        if m and (m.group(2) == "bit" or not (m.group(1) or m.group(5))) and size is not None and size >= 0:
            declare(m.group(4), size, m.group(2) == "qubit", line)
            init = m.group(5) or ""
            if not re.match(r"measure\b", init):
                ever_measured = skipped_use(init) or ever_measured  # 'bit b = f(q[0]);'
                continue
            s = f"{m.group(4)} = {init};"  # 'bit[2] c = measure q;' declares c, then measures into it
        m = re.fullmatch(r"let\s+([^\W\d]\w*)\s*=\s*(.+?)\s*;", s)
        if m:  # OpenQASM 3 alias: 'let q = all[0:1];', 'let ab = a ++ b;'
            parts = [p.strip() for p in m.group(2).split("++")]
            base = OPERAND.match(parts[0])
            quantum = not (base and (base.group(1) in cregs or aliases.get(base.group(1), ("",))[0] == "classical"))
            kind = "quantum" if quantum else "classical"
            got = [resolve(p, line, qregs if quantum else cregs, kind) for p in parts]
            if m.group(1) in qregs or m.group(1) in cregs or m.group(1) in aliases:
                f.append(Finding("Q016", "error", line,
                                 f"register '{m.group(1)}' is already declared on line {decl_line[m.group(1)]}"))
            elif all(got):
                aliases[m.group(1)] = (kind, [b for g in got for b in g])
                decl_line[m.group(1)] = line
            continue
        m = re.fullmatch(r"(qreg|creg)\s+([^\W\d]\w*)\s*\[\s*(\d+)\s*\]\s*;", s)
        if m:
            declare(m.group(2), int(m.group(3)), m.group(1) == "qreg", line); continue
        m = (re.fullmatch(r"measure\s+(?P<q>.+?)\s*->\s*(?P<c>.+?)\s*;", s)
             or re.fullmatch(r"(?P<c>.+?)\s*=\s*measure\s+(?P<q>.+?)\s*;", s)
             or re.fullmatch(r"measure\s+(?P<q>[^;]+?)\s*;", s))
        if m:
            q, c = m.group("q"), m.groupdict().get("c")
            qs = resolve(q, line, qregs, "quantum")
            if c is not None:
                cs = resolve(c, line, cregs, "classical")
                if qs and cs and len(qs) != len(cs):
                    f.append(Finding("Q014", "error", line,
                                     f"measure writes {len(qs)} qubit(s) into {len(cs)} classical bit(s)"))
            ever_measured = ever_measured or bool(qs)
            acts += qs
            for b in qs:
                used.add(b); measured[b] = line; clock[b] = clock.get(b, 0.0) + meas_ns
            continue
        m = re.fullmatch(r"delay\s*\[([^\]]*)\]\s*(.*?)\s*;", s)
        if m:  # OpenQASM 3 'delay[100ns] q[0];' idles the qubits (all of them when none are named)
            targets = [t for t in _operands(m.group(2)) if t.strip()]
            bits = [b for t in targets for b in resolve(t, line, qregs, "quantum")] if targets else [(n, i) for n, size in qregs.items() for i in range(size)] + [(p, 0) for p in physical]
            ns = _duration_ns(m.group(1))
            acts += bits
            if ns is not None:
                for b in bits:
                    clock[b] = clock.get(b, 0.0) + ns
            continue
        m = re.fullmatch(r"(reset|barrier)\s*(.*?)\s*;", s)
        if m:
            targets = [t for t in _operands(m.group(2)) if t.strip()] if m.group(2) else []
            bits = [b for t in targets for b in resolve(t, line, qregs, "quantum")] if targets else [(n, i) for n, size in qregs.items() for i in range(size)] + [(p, 0) for p in physical]
            acts += bits
            if m.group(1) == "reset":
                for b in bits:
                    used.add(b)
                    if not conditional:  # a reset that may not run does not clear the measurement
                        measured.pop(b, None)
            else:
                t = max((clock.get(b, 0.0) for b in bits), default=0.0)
                for b in bits:
                    clock[b] = t
            continue
        m = ASSIGN.fullmatch(s)
        if m and m.group(1) not in qregs and aliases.get(m.group(1), ("",))[0] != "quantum":
            if m.group(1) in cregs or m.group(1) in aliases:  # check the bit index it writes
                resolve(m.group(1) + (m.group(2) or ""), line, cregs, "classical")
            ever_measured = skipped_use(m.group(3)) or ever_measured  # the value may call a subroutine
            continue
        m = re.fullmatch(r"nop\b\s*(.*?)\s*;", s)
        if m and "nop" not in custom:  # OpenQASM 3.2 'nop q[0];' marks qubits as used and does nothing
            for t in (t for t in _operands(m.group(1)) if t.strip()):
                bits = resolve(t, line, qregs, "quantum")
                used.update(bits); acts += bits  # inside a box, nop keeps the qubit in step
            continue
        controls = 0
        while True:  # OpenQASM 3 gate modifiers: ctrl @, negctrl(n) @, inv @, pow(k) @
            mod = MODIFIER.match(s)
            if not mod:
                break
            if mod.group(1):
                controls += int(mod.group(2) or 1)
            s = s[mod.end():]
        call = _split_gate_call(s)
        if not call:
            ever_measured = skipped_use(s) or ever_measured
            f.append(Finding("Q011", "info", line, f"statement not checked: {s[:40]}")); continue
        gate, ops = call[0], _operands(call[2]) if call[2] else []
        if gate not in GATE_ARITY and gate not in custom:
            f.append(Finding("Q012", "warning", line, f"unknown gate '{gate}' (not standard or defined here)"))
        if nat is not None and gate not in nat and ops:  # a bare global phase never runs on the device
            f.append(Finding("Q005", "warning", line, f"gate '{gate}' is not in the target native set {sorted(nat)}"))
        arity = custom.get(gate, GATE_ARITY.get(gate))
        if arity is not None and len(ops) != arity + controls:
            want = arity + controls
            label = f"'{gate}' with {controls} control(s)" if controls else f"'{gate}'"
            f.append(Finding("Q013", "error", line, f"{label} takes {want} qubit(s), got {len(ops)}"))
        resolved = [resolve(o, line, qregs, "quantum") for o in ops]
        if any(not r for r in resolved):
            continue
        widths = {len(r) for r in resolved if len(r) > 1}
        if len(widths) > 1:
            f.append(Finding("Q015", "error", line,
                             f"'{gate}' broadcasts over registers of different sizes {sorted(widths)}"))
        elif len(ops) > 1:
            n = widths.pop() if widths else 1
            for k in range(n):  # broadcasting pairs the k-th qubit of every register operand
                group = [r[k] if len(r) > 1 else r[0] for r in resolved]
                if len(set(group)) < len(group):
                    f.append(Finding("Q006", "error", line, f"'{gate}' uses the same qubit twice"))
                    break
        bits = [b for r in resolved for b in r]
        acts += bits
        for b in bits:
            used.add(b)
            if b in measured and not conditional:  # a gate conditioned on the result is feed-forward
                f.append(Finding("Q004", "warning", line, f"gate on {_qubit(b)} after measurement on line {measured[b]} without reset"))
        dur = two_q_ns if len(ops) >= 2 else one_q_ns
        if len(ops) >= 2:
            t = max(clock.get(b, 0.0) for b in bits) + dur
            for b in bits:
                clock[b] = t
        else:
            for b in bits:
                clock[b] = clock.get(b, 0.0) + dur
    for name, n in qregs.items():
        for i in range(n):
            if (name, i) not in used:
                f.append(Finding("Q003", "info", decl_line.get(name, 1), f"qubit {name}[{i}] is declared but never used"))
    if (qregs or physical) and not ever_measured:
        f.append(Finding("Q009", "info", 1, "circuit never measures any qubit"))
    worst = max(clock.values(), default=0.0) / 1000.0
    if t2_us is not None and worst > t2_us:
        f.append(Finding("Q007", "warning", 1, f"estimated duration {worst:.3f} us exceeds T2 budget {t2_us} us; results will be dominated by decoherence"))
    off = _suppressions(src)
    return sorted((x for x in f if x.code not in off.get(x.line, ())), key=lambda x: (x.line, x.code)), worst


def duration_us(src: str, native: Optional[Sequence[str]] = None, one_q_ns: float = ONE_Q_NS_DEFAULT,
                two_q_ns: float = TWO_Q_NS_DEFAULT, meas_ns: float = MEAS_NS_DEFAULT) -> float:
    """Critical-path estimate in microseconds (same timing model as Q007)."""
    return _lint(src, native, None, one_q_ns, two_q_ns, meas_ns)[1]
