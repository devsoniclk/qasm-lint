import subprocess, sys, unittest
from pathlib import Path
from qasm_lint.linter import lint, duration_us

EX = Path(__file__).resolve().parents[1] / "examples" / "bell_bugs.qasm"
GOOD = """OPENQASM 2.0;
include "qelib1.inc";
qreg q[2];
creg c[2];
h q[0];
cx q[0],q[1];
measure q -> c;
"""


def codes(src, **kw):
    return {f.code for f in lint(src, **kw)}


class T(unittest.TestCase):
    def test_clean_qasm2(self):
        self.assertEqual(codes(GOOD), set())

    def test_example_bugs(self):
        c = codes(EX.read_text())
        self.assertTrue({"Q006", "Q004", "Q002", "Q003"} <= c, c)

    def test_undeclared_and_arity(self):
        self.assertIn("Q001", codes("OPENQASM 3; qubit[1] q; h r[0];"))
        self.assertIn("Q013", codes("OPENQASM 3; qubit[2] q; cx q[0];"))

    def test_reset_clears_measure(self):
        src = "OPENQASM 3; qubit[1] q; bit[1] c; c[0] = measure q[0]; reset q[0]; x q[0]; c[0] = measure q[0];"
        self.assertNotIn("Q004", codes(src))

    def test_measure_then_reset_still_counts_as_measured(self):
        src = "OPENQASM 3; qubit[1] q; bit[1] c; h q[0]; c[0] = measure q[0]; reset q[0];"
        self.assertNotIn("Q009", codes(src))
        self.assertIn("Q009", codes("OPENQASM 3; qubit[1] q; h q[0];"))

    def test_byte_order_mark_before_header(self):
        self.assertEqual(codes("\ufeff" + GOOD), set())
        p = subprocess.run([sys.executable, "-m", "qasm_lint.cli", "-"], input=("\ufeff" + GOOD).encode("utf-8"),
                           capture_output=True)
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn(b"no findings", p.stdout)

    def test_native_and_header(self):
        self.assertIn("Q005", codes(GOOD, native=["rz", "sx", "ecr"]))
        self.assertIn("Q008", codes("qubit[1] q; h q[0];"))

    def test_t2_budget(self):
        body = "OPENQASM 3; qubit[2] q; bit[2] c;" + "cx q[0], q[1];" * 400 + "c = measure q;"
        self.assertIn("Q007", codes(body.replace("bit[2] c;", "bit[2] c;"), t2_us=50))
        self.assertAlmostEqual(duration_us(GOOD), (35 + 300 + 1000) / 1000, places=3)

    def test_duration_is_not_rounded(self):
        src = "OPENQASM 3; qubit[1] q; x q[0];"
        self.assertAlmostEqual(duration_us(src, one_q_ns=0.4), 0.0004, places=9)
        self.assertAlmostEqual(duration_us(src, one_q_ns=1.2345), 0.0012345, places=9)
        self.assertEqual(duration_us("OPENQASM 3; qubit[1] q;"), 0.0)

    def test_delay_counts_towards_duration(self):
        base = "OPENQASM 3; include \"stdgates.inc\"; qubit[2] q; bit[2] c; h q[0]; {} c = measure q;"
        self.assertEqual(codes(base.format("delay[2us] q[0];")), set())
        self.assertAlmostEqual(duration_us(base.format("delay[2us] q[0];")), (35 + 2000 + 1000) / 1000, places=6)
        self.assertAlmostEqual(duration_us(base.format("delay[1.5e3ns];")), (1500 + 35 + 1000) / 1000, places=6)
        self.assertAlmostEqual(duration_us(base.format("delay[100dt] q;")), (35 + 1000) / 1000, places=6)
        self.assertIn("Q001", codes(base.format("delay[10ns] r[0];")))
        physical = "OPENQASM 3; bit[1] c; x $0; delay[1ms]; c[0] = measure $0;"
        self.assertAlmostEqual(duration_us(physical), (35 + 1e6 + 1000) / 1000, places=6)

    def test_bare_measure_statement(self):
        src = "OPENQASM 3; qubit[2] q; h q[0]; cx q[0], q[1]; measure q;"
        self.assertEqual(codes(src), set())
        self.assertIn("Q002", codes("OPENQASM 3; qubit[1] q; h q[0]; measure q[3];"))

    def test_measure_width_mismatch(self):
        self.assertIn("Q014", codes("OPENQASM 2.0; qreg q[3]; creg c[2]; h q[0]; measure q -> c;"))
        self.assertIn("Q014", codes("OPENQASM 3; qubit[2] q; bit[1] c; h q[0]; c = measure q;"))
        self.assertNotIn("Q014", codes("OPENQASM 3; qubit[2] q; bit[2] c; h q[0]; c[1] = measure q[0];"))

    def test_nested_parameter_expressions(self):
        src = "OPENQASM 3; qubit[2] q; bit[2] c; rz(2*(pi/4)) q[0]; u3(pi, (pi/2), -(pi)) q[1]; c = measure q;"
        self.assertEqual(codes(src), set())
        self.assertIn("Q013", codes("OPENQASM 3; qubit[2] q; rz((pi)) q[0], q[1];"))

    def test_full_standard_library_is_known(self):
        src = ("OPENQASM 2.0; include \"qelib1.inc\"; qreg q[5]; creg c[5];"
               "u0(1) q[0]; csx q[0],q[1]; cu(0,0,0,0) q[0],q[1]; rccx q[0],q[1],q[2];"
               "c3x q[0],q[1],q[2],q[3]; c3sqrtx q[0],q[1],q[2],q[3]; c4x q[0],q[1],q[2],q[3],q[4];"
               "measure q -> c;")
        self.assertEqual(codes(src), set())
        self.assertIn("Q013", codes("OPENQASM 2.0; qreg q[3]; c3x q[0],q[1],q[2];"))

    def test_unused_qubit_points_at_its_declaration(self):
        src = "OPENQASM 3;\nqubit[2] q;\nbit[1] c;\nh q[0];\nc[0] = measure q[0];\n"
        q003 = [x for x in lint(src) if x.code == "Q003"]
        self.assertEqual([x.line for x in q003], [2])

    def test_redeclared_register(self):
        self.assertIn("Q016", codes("OPENQASM 2.0; qreg q[2]; qreg q[3];"))
        self.assertIn("Q016", codes("OPENQASM 3; qubit[2] q; bit[2] q;"))
        self.assertNotIn("Q016", codes("OPENQASM 3; qubit[2] q; bit[2] c;"))

    def test_broadcast_operands(self):
        self.assertIn("Q006", codes("OPENQASM 2.0; qreg q[2]; cx q, q;"))
        self.assertIn("Q006", codes("OPENQASM 2.0; qreg q[2]; cx q[0], q;"))
        self.assertIn("Q015", codes("OPENQASM 2.0; qreg a[2]; qreg b[3]; cx a, b;"))
        ok = "OPENQASM 2.0; qreg a[2]; qreg b[2]; creg c[4]; h a; cx a, b; measure a[0] -> c[0];"
        self.assertFalse({"Q006", "Q015"} & codes(ok))

    def test_custom_gate_arity(self):
        defn = "OPENQASM 3; gate rot(theta) a, b { rz(theta) a; cx a, b; } qubit[3] q;"
        self.assertNotIn("Q013", codes(defn + " rot(0.5) q[0], q[1];"))
        self.assertIn("Q013", codes(defn + " rot(0.5) q[0];"))
        self.assertIn("Q013", codes(defn + " rot(0.5) q[0], q[1], q[2];"))

    def test_opaque_gate_declaration(self):
        decl = "OPENQASM 2.0; include \"qelib1.inc\"; opaque mygate(a) q1, q2; qreg q[2]; creg c[2];"
        self.assertEqual(codes(decl + " mygate(0.1) q[0], q[1]; measure q -> c;"), set())
        self.assertIn("Q013", codes(decl + " mygate(0.1) q[0];"))
        self.assertEqual(codes("OPENQASM 2.0; opaque magic q; qreg r[1]; creg c[1]; magic r[0]; measure r -> c;"), set())

    def test_gate_modifiers(self):
        src = ("OPENQASM 3; qubit[3] q; bit[3] c; h q[0]; ctrl @ x q[0], q[1]; negctrl(2) @ x q[0], q[1], q[2];"
               "inv @ s q[0]; pow(2) @ ctrl @ rz(pi/2) q[1], q[2]; c = measure q;")
        self.assertEqual(codes(src), set())
        self.assertIn("Q013", codes("OPENQASM 3; qubit[2] q; ctrl @ x q[0];"))
        self.assertIn("Q006", codes("OPENQASM 3; qubit[2] q; ctrl @ x q[0], q[0];"))

    def test_global_phase_gate(self):
        src = "OPENQASM 3.0;\nqubit[2] q;\nbit[2] c;\ngphase(pi/2);\nctrl @ gphase(pi) q[0];\nh q[1];\nc = measure q;\n"
        self.assertEqual(codes(src), set())
        self.assertIn("Q013", codes("OPENQASM 3; qubit[1] q; gphase(pi) q[0];"))
        self.assertEqual(codes("OPENQASM 3; gphase(pi);", native=["rz"]), set())  # a global phase is not run
        self.assertIn("Q005", codes("OPENQASM 3; qubit[1] q; ctrl @ gphase(pi) q[0];", native=["rz"]))

    def test_bare_barrier_syncs_every_declared_qubit(self):
        src = "OPENQASM 3; qubit[2] q; bit[2] c;" + "x q[0];" * 10 + "barrier; x q[1]; c[1] = measure q[1];"
        self.assertAlmostEqual(duration_us(src), (10 * 35 + 35 + 1000) / 1000, places=3)

    def test_statement_split_across_lines(self):
        src = "OPENQASM 2.0;\nqreg q[2];\ncreg c[2];\ncx q[0],\n   q[5];\nmeasure q\n  -> c;\n"
        found = lint(src)
        self.assertEqual([(x.code, x.line) for x in found], [("Q002", 4)])
        q011 = [x for x in lint("OPENQASM 3; qubit[1] q; f(q[0],\n  q[0]);") if x.code == "Q011"]
        self.assertEqual([x.message for x in q011], ["statement not checked: f(q[0], q[0]);"])

    def test_comment_markers_and_semicolons_inside_strings(self):
        tail = "qubit[2] q;\nbit[2] c;\nh q[5];\ncx q[0], q[1];\nc = measure q;\n"
        for head in ('include "lib//gates.inc";', 'include "x/*y.inc";', 'defcalgrammar "open;pulse";',
                     "include 'lib//gates.inc';"):
            found = [(x.code, x.line) for x in lint("OPENQASM 3.0;\n" + head + "\n" + tail)]
            self.assertEqual(found, [("Q002", 5)], head)

    def test_pragmas_and_annotations_end_at_the_line(self):
        src = ("OPENQASM 3.0;\n#pragma braket verbatim\nqubit[2] q;\nbit[2] c;\npragma noise off\n"
               "@reversible\ngate g a { x a; }\nh q[5];\ng q[0];\ncx q[0], q[1];\nc = measure q;\n")
        self.assertEqual([(x.code, x.line) for x in lint(src)], [("Q002", 8)])

    def test_stray_closing_brace_does_not_hide_the_rest(self):
        src = "OPENQASM 2.0;\nqreg q[2];\n}\nh q[5];\ncx q[0],q[0];\n"
        found = {(x.code, x.line) for x in lint(src)}
        self.assertTrue({("Q011", 3), ("Q002", 4), ("Q006", 5)} <= found, found)

    def test_physical_qubits(self):
        src = ("OPENQASM 3.0;\ninclude \"stdgates.inc\";\nbit[2] c;\nrz(pi/2) $0;\nsx $0;\necr $0, $1;\n"
               "barrier $0, $1;\nc[0] = measure $0;\nc[1] = measure $1;\n")
        self.assertEqual(codes(src), set())
        q004 = [x for x in lint("OPENQASM 3; bit[1] c; c[0] = measure $2; x $2;") if x.code == "Q004"]
        self.assertEqual([x.message for x in q004], ["gate on $2 after measurement on line 1 without reset"])
        self.assertIn("Q006", codes("OPENQASM 3; cx $1, $1;"))
        self.assertIn("Q009", codes("OPENQASM 3; h $0;"))
        self.assertIn("Q010", codes("OPENQASM 3; h $0[1];"))

    def test_classical_declarations(self):
        src = ("OPENQASM 3.0;\ninclude \"stdgates.inc\";\ninput float[64] theta;\noutput int[32] shots;\n"
               "bool flag = true;\nduration d = 100ns;\ncomplex[float[64]] z;\nqubit[1] q;\nbit[1] c;\n"
               "rz(theta) q[0];\nc[0] = measure q[0];\n")
        self.assertEqual(codes(src), set())

    def test_bit_declarations_with_io_or_initializer(self):
        src = ("OPENQASM 3.0;\ninput bit[1] flag;\noutput bit[2] c;\nqubit[3] q;\nbit[1] r = \"0\";\nh q[0];\n"
               "c = measure q[0:1];\nbit last = measure q[2];\nr[0] = measure q[2];\n")
        self.assertEqual(codes(src), set())
        self.assertEqual(codes("OPENQASM 3; qubit[2] q; h q[0]; bit[2] c = measure q;"), set())
        self.assertIn("Q014", codes("OPENQASM 3; qubit[2] q; h q[0]; bit[1] c = measure q;"))
        self.assertIn("Q016", codes("OPENQASM 3; qubit[1] q; bit[1] q = measure q;"))
        self.assertIn("Q011", codes("OPENQASM 3; qubit[1] q = 0; h q;"))

    def test_extern_and_defcalgrammar_declarations(self):
        src = ("OPENQASM 3.0;\ndefcalgrammar \"openpulse\";\nextern get_angle(int[32]) -> angle;\n"
               "cal { extern port d0; }\nqubit[1] q;\nbit[1] c;\nh q[0];\nc[0] = measure q[0];\n")
        self.assertEqual(codes(src), set())

    def test_unicode_identifiers(self):
        src = ("OPENQASM 3.0;\ninclude \"stdgates.inc\";\ninput float[64] \u03b8;\ngate r\u03c6(\u03c6) a { rz(\u03c6) a; }\n"
               "qubit[2] q;\nqubit \u03b1;\nbit[3] c;\nrz(\u03b8) q[0];\nr\u03c6(\u03b8) q[1];\ncx q[0], \u03b1;\n"
               "c[0:1] = measure q;\nc[2] = measure \u03b1;\n")
        self.assertEqual(codes(src), set())
        self.assertIn("Q002", codes("OPENQASM 3; qubit[2] \u03b1; h \u03b1[3];"))

    def test_const_register_size(self):
        src = "OPENQASM 3; const int n = 3; const uint[8] m = n; qubit[n] q; bit[m] c; h q[0]; c = measure q;"
        self.assertEqual(codes(src), set())
        self.assertIn("Q002", codes("OPENQASM 3; const int n = 2; qubit[n] q; h q[2];"))

    def test_conditional_statements_are_checked(self):
        qasm2 = "OPENQASM 2.0;\nqreg q[2];\ncreg c[2];\nh q[0];\nmeasure q[0] -> c[0];\nif(c==1) x q[7];\nmeasure q[1] -> c[1];\n"
        self.assertEqual([(x.code, x.line) for x in lint(qasm2)], [("Q002", 6)])
        qasm3 = ("OPENQASM 3.0;\nqubit[3] q;\nbit[3] c;\nh q[0];\nc[0] = measure q[0];\nif (c[0]) {\n  x q[1];\n"
                 "  cx q[1];\n} else if (c[1]) {\n  z q[1];\n} else {\n  if (c[2]) {\n    y q[9];\n  }\n}\nc = measure q;\n")
        self.assertEqual([(x.code, x.line) for x in lint(qasm3)], [("Q013", 8), ("Q002", 13)])

    def test_condition_register_is_checked(self):
        src = "OPENQASM 2.0;\nqreg q[1];\ncreg c[1];\nmeasure q[0] -> c[0];\nif(cc==1) x q[0];\n"
        self.assertEqual([(x.code, x.line, x.message) for x in lint(src)],
                         [("Q001", 5, "undeclared classical register 'cc'")])
        self.assertIn("Q002", codes("OPENQASM 3; qubit[1] q; bit[2] c; c[0] = measure q[0]; if (c[2]) { x q[0]; }"))
        self.assertIn("Q001", codes("OPENQASM 3; qubit[1] q; bit[1] c; c[0] = measure q[0]; if (!d[0]) x q[0];"))
        ok = ("OPENQASM 3; qubit[1] q; bit[2] c; int n = 2; input bool flag; let m = c[0:1]; c[0] = measure q[0];"
              "if (c[0]) x q[0]; if (c == 1) x q[0]; if (!c[-1]) x q[0]; if (n > 1) x q[0]; if (flag) x q[0];"
              "if (m[1] == true) x q[0]; if (true) x q[0]; if (popcount(c) > 1) x q[0];")
        self.assertEqual(codes(ok), set())

    def test_feed_forward_is_not_gate_after_measurement(self):
        src = "OPENQASM 2.0; qreg q[2]; creg c[2]; h q[0]; measure q[0] -> c[0]; if(c==1) x q[0]; if(c==1) x q[1];"
        self.assertEqual(codes(src), set())  # q[1] is used inside the branch, and x q[0] is feed-forward
        self.assertNotIn("Q004", codes("OPENQASM 3; qubit[1] q; bit[1] c; c[0] = measure q[0]; if (c[0]) { x q[0]; }"))
        self.assertIn("Q004", codes("OPENQASM 3; qubit[1] q; bit[1] c; c[0] = measure q[0]; if (c[0]) { reset q[0]; } h q[0];"))
        q004 = [x for x in lint("OPENQASM 3; bit[1] c; c[0] = measure $2; if (c[0]) { reset $2; } x $2;") if x.code == "Q004"]
        self.assertEqual([x.message for x in q004], ["gate on $2 after measurement on line 1 without reset"])

    def test_register_slices(self):
        src = "OPENQASM 3; qubit[4] q; bit[4] c; h q[0:3]; cx q[0:1], q[2:3]; c[0:1] = measure q[0:1]; c[2:3] = measure q[2:3];"
        self.assertEqual(codes(src), set())
        self.assertIn("Q002", codes("OPENQASM 3; qubit[2] q; h q[0:2];"))
        self.assertIn("Q006", codes("OPENQASM 3; qubit[3] q; cx q[0:1], q[0:1];"))
        self.assertNotIn("Q006", codes("OPENQASM 3; qubit[3] q; cx q[0:1], q[1:2];"))
        self.assertIn("Q014", codes("OPENQASM 3; qubit[3] q; bit[3] c; c[0:1] = measure q;"))
        self.assertIn("Q003", codes("OPENQASM 3; qubit[4] q; bit[4] c; h q[0:2:2]; c = measure q[0:2:2] ;"))
        self.assertIn("Q010", codes("OPENQASM 3; qubit[4] q; h q[3:1];"))
        self.assertIn("Q010", codes("OPENQASM 3; h $0[0:1];"))

    def test_negative_indices_count_from_the_end(self):
        src = "OPENQASM 3; qubit[4] q; bit[4] c; x q[-1]; cx q[-4], q[-3]; h q[-2:-1]; c = measure q;"
        self.assertEqual(codes(src), set())
        self.assertIn("Q006", codes("OPENQASM 3; qubit[3] q; cx q[2], q[-1];"))
        self.assertIn("Q003", codes("OPENQASM 3; qubit[3] q; bit[1] c; c[0] = measure q[-1];"))
        q002 = [x.message for x in lint("OPENQASM 3; qubit[3] q; x q[-4];") if x.code == "Q002"]
        self.assertEqual(q002, ["index q[-4] out of range (size 3)"])
        # a negative step walks backwards to an inclusive stop
        self.assertEqual(codes("OPENQASM 3; qubit[4] q; bit[4] c; h q[3:-1:0]; c = measure q;"), set())
        self.assertIn("Q003", codes("OPENQASM 3; qubit[4] q; bit[4] c; h q[3:-2:0]; c = measure q[3:-2:0];"))
        self.assertIn("Q010", codes("OPENQASM 3; qubit[4] q; h q[0:-1:3];"))
        self.assertEqual(codes("OPENQASM 3; qubit[3] r; let last = r[-1]; bit[1] c; h r[0:1]; c[-1] = measure last;"), set())

    def test_index_sets(self):
        src = ("OPENQASM 3.0;\nqubit[4] q;\nbit[4] c;\nh q[{0, 2}];\ncx q[{0, 2}], q[{1, 3}];\n"
               "let odd = q[{1, -1}];\nbarrier q[{0, 1}], q[3];\nc[{0, 1, 2, 3}] = measure q;\n")
        self.assertEqual(codes(src), set())
        found = [x for x in lint("OPENQASM 3;\nqubit[3] q;\nbit[3] c;\nx q[{0, 5}];\nc = measure q;") if x.code != "Q003"]
        self.assertEqual([(x.code, x.line, x.message) for x in found], [("Q002", 4, "index q[5] out of range (size 3)")])
        self.assertIn("Q006", codes("OPENQASM 3; qubit[3] q; cx q[{0, 1}], q[{2, 1}];"))
        self.assertIn("Q015", codes("OPENQASM 3; qubit[3] q; cx q[{0, 1}], q[{0, 1, 2}];"))

    def test_let_alias(self):
        src = ("OPENQASM 3.0;\ninclude \"stdgates.inc\";\nbit[3] c;\nqubit[3] _all_qubits;\n"
               "let q = _all_qubits[0:1];\nlet anc = _all_qubits[2];\nh q[0];\ncx q[0], q[1];\nx anc;\n"
               "c[0:1] = measure q;\nc[2] = measure anc;\n")
        self.assertEqual(codes(src), set())
        self.assertIn("Q002", codes("OPENQASM 3; qubit[3] r; let q = r[0:1]; h q[2];"))
        self.assertIn("Q006", codes("OPENQASM 3; qubit[3] r; let q = r[1:2]; cx q[0], r[1];"))
        joined = "OPENQASM 3; qubit[1] a; qubit[1] b; bit[2] c; let ab = a ++ b; let m = c[0:1]; h ab; m = measure ab;"
        self.assertEqual(codes(joined), set())
        self.assertEqual(codes("OPENQASM 3; bit[2] c; let p = $0 ++ $1; cx p[0], p[1]; c = measure p;"), set())
        self.assertIn("Q016", codes("OPENQASM 3; qubit[2] r; let r = r[0:1];"))
        self.assertIn("Q016", codes("OPENQASM 3; qubit[2] r; let q = r[0:1]; qubit[1] q;"))

    def test_inline_suppression(self):
        src = ("OPENQASM 3.0;\nqubit[2] q; // qasm-lint: disable=Q003\nbit[1] c;\nc[0] = measure q[0];\n"
               "/* reuse the\n   qubit */ x q[0]; // qasm-lint: disable = Q004, Q012\nfoo q[0];\n")
        found = {(x.code, x.line) for x in lint(src)}
        self.assertEqual(found, {("Q004", 7), ("Q012", 7)})
        self.assertIn("Q004", codes("OPENQASM 3; qubit[1] q; bit[1] c; c[0] = measure q[0]; x q[0]; // qasm-lint: disable=Q003"))
        slow = "OPENQASM 3; // qasm-lint: disable=q007\nqubit[1] q; bit[1] c; x q[0]; c[0] = measure q[0];"
        self.assertNotIn("Q007", codes(slow, t2_us=0.5))
        self.assertAlmostEqual(duration_us(slow), (35 + 1000) / 1000, places=6)

    def test_inline_suppression_allows_a_reason_and_spaces(self):
        head = "OPENQASM 3.0;\nqubit[2] q;\nbit[1] c;\nc[0] = measure q[0];\n"
        self.assertEqual(codes(head + "x q[0]; // qasm-lint: disable=Q004 reuse after readout\n"), {"Q003"})
        self.assertEqual(codes(head + "foo q[0]; // qasm-lint: disable=Q004 Q012\n"), {"Q003"})
        self.assertEqual(codes(head + "foo q[0]; // qasm-lint: disable=Q004,Q012 (ancilla reuse)\n"), {"Q003"})

    def test_gate_definition_skipped(self):
        src = "OPENQASM 3; gate mygate a { h a; } qubit[1] q; bit[1] c; mygate q[0]; c[0] = measure q[0];"
        self.assertEqual(codes(src), set())

    def test_const_expressions_in_sizes_and_indices(self):
        # the example from the OpenQASM 3 types page: 'z q2[SIZE - 2];'
        src = ("OPENQASM 3.0;\nconst uint SIZE = 4;\nqubit[SIZE] q2;\nbit[SIZE] c;\n"
               "z q2[SIZE - 2];\nh q2;\nc = measure q2;\n")
        self.assertEqual(lint(src), [])
        src = ("OPENQASM 3.0;\nconst int n = 2;\nconst int m = n + 1;\nqubit[m] q;\nbit[2 * (n - 1) + 1] c;\n"
               "cx q[{m - 1, 0}], q[0:n - 1];\nc = measure q;\nx q[m];\n")
        self.assertEqual([(x.code, x.line) for x in lint(src)], [("Q002", 8)])
        # a name that is not a const is still an operand qasm-lint cannot read
        self.assertIn("Q010", codes("OPENQASM 3;\nqubit[2] q;\nx q[i];\nmeasure q;\n"))

    def test_huge_slice_bound_is_reported_quickly(self):
        import time
        t = time.perf_counter()
        found = lint("OPENQASM 3;\nqubit[2] q;\nx q[0:100000000];\nmeasure q;\n")
        self.assertLess(time.perf_counter() - t, 1.0)  # used to build the whole range first
        self.assertEqual([(x.code, x.message) for x in found], [("Q002", "index q[2] out of range (size 2)")])
        self.assertEqual(codes("OPENQASM 3;\nqubit[4] q;\nx q[3:-1:0];\nmeasure q;\n"), set())

    def test_nop_marks_qubits_used(self):
        src = "OPENQASM 3.2;\nqubit[2] q;\nbit c;\nnop q[1];\nnop;\nnop $0, q[0];\nc = measure q[0];\nnop q[2];\n"
        found = lint(src, native=["x"])
        self.assertEqual([(x.code, x.line) for x in found], [("Q002", 8)])  # no Q012, Q005, Q011 or Q003
        self.assertEqual(duration_us("OPENQASM 3.2;\nqubit q;\nnop q;\n"), 0.0)

    def test_box_body_is_checked(self):
        src = "OPENQASM 3.0;\nqubit[2] q;\nbit[2] c;\nbox[100ns] {\n  h q[5];\n  c = measure q;\n}\n"
        # used to be skipped: no Q002, and Q003 and Q009 for qubits that the box measures
        self.assertEqual([(x.code, x.line) for x in lint(src)], [("Q002", 5)])

    def test_box_timing(self):
        # the box lasts its stated 2 us, so the x on q[1] after it starts at 2 us
        src = "OPENQASM 3;\nqubit[2] q;\nbox[2us] {\n  x q[0];\n  nop q[1];\n}\nx q[1];\n"
        self.assertAlmostEqual(duration_us(src), 2.035)
        # without a duration the box ends when its slowest qubit does, so q[1] waits for q[0]
        src = "OPENQASM 3;\nqubit[2] q;\nx q[0];\nbox {\n  x q[0];\n  nop q[1];\n}\nx q[1];\n"
        self.assertAlmostEqual(duration_us(src), 0.105)

    def test_qubits_used_in_skipped_statements_are_not_unused(self):
        src = ("OPENQASM 3.0;\nqubit[2] q;\nqubit[2] spare;\nbit[2] c;\n"
               "for uint i in [0:1] {\n  h q[i];\n  c[i] = measure q[i];\n}\n")
        # the loop body is not interpreted, but q is used and measured there; spare really is unused
        self.assertEqual([(x.code, x.message) for x in lint(src)],
                         [("Q003", "qubit spare[0] is declared but never used"),
                          ("Q003", "qubit spare[1] is declared but never used")])
        self.assertEqual(codes("OPENQASM 3.0;\nqubit q;\nbit c;\nwhile (c == 0) { h q; c = measure q; }\n"), set())
        # a subroutine call or a switch is not checked (Q011), but it does use the qubits it names
        src = "OPENQASM 3.0;\nqubit[2] q;\ndef f(qubit a) -> bit { return measure a; }\nbit b = f(q[0]);\nf(q[1]);\n"
        self.assertEqual(codes(src), {"Q011"})
        src = "OPENQASM 3.1;\nqubit q;\nbit c;\nint i = 0;\nswitch (i) { case 0 { c = measure q; } }\n"
        self.assertEqual(codes(src), {"Q011"})

    def test_classical_assignments(self):
        src = ("OPENQASM 3.0;\nqubit[2] q;\nbit[2] c;\nint i = 0;\nangle a;\n"
               "i = i + 1;\na += pi / 2;\nc[0] = 1;\nc[2] = 0;\nrz(a) q[0];\nc = measure q;\n")
        # 'i = i + 1;' used to be a call to an unknown gate 'i' with an unparseable operand (Q012, Q010)
        self.assertEqual([(x.code, x.line) for x in lint(src)], [("Q002", 9)])
        # a value computed by a subroutine uses the qubits passed to it
        src = ("OPENQASM 3.0;\nqubit[2] q;\ndef f(qubit a) -> bit { return measure a; }\n"
               "bit b;\nb = f(q[0]);\nint r = f(q[1]);\n")
        self.assertEqual(lint(src), [])

    def test_cli_stdin_missing_file_and_native_list(self):
        run = lambda args, inp=None: subprocess.run([sys.executable, "-m", "qasm_lint.cli", *args],
                                                    input=inp, capture_output=True, text=True)
        p = run(["-"], GOOD)
        self.assertEqual(p.returncode, 0, p.stderr); self.assertIn("no findings", p.stdout)
        p = run(["does-not-exist.qasm"])
        self.assertEqual(p.returncode, 2); self.assertIn("cannot read", p.stderr); self.assertNotIn("Traceback", p.stderr)
        p = run(["-", "--native", "h, cx", "--fail-on", "warning"], GOOD)
        self.assertNotIn("Q005", p.stdout)

    def test_cli_rejects_non_utf8_input_cleanly(self):
        import os, tempfile
        with tempfile.NamedTemporaryFile("wb", suffix=".qasm", delete=False) as fh:
            fh.write(b"OPENQASM 2.0;\nqreg q[1]; // caf\xe9\n")
        try:
            p = subprocess.run([sys.executable, "-m", "qasm_lint.cli", fh.name], capture_output=True, text=True)
        finally:
            os.unlink(fh.name)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("not valid UTF-8", p.stderr)
        self.assertNotIn("Traceback", p.stderr)

    def test_cli_checks_other_files_when_one_is_unreadable(self):
        import json
        p = subprocess.run([sys.executable, "-m", "qasm_lint.cli", "does-not-exist.qasm", str(EX), "--format", "sarif"],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("cannot read does-not-exist.qasm", p.stderr)
        results = json.loads(p.stdout)["runs"][0]["results"]  # used to be empty output, not SARIF
        self.assertIn("Q006", {r["ruleId"] for r in results})
        p = subprocess.run([sys.executable, "-m", "qasm_lint.cli", "does-not-exist.qasm", "-"], input=GOOD,
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        self.assertNotIn("no findings", p.stdout)

    def test_cli_timing_flags(self):
        base = [sys.executable, "-m", "qasm_lint.cli", "-", "--t2-us", "2"]
        fast = subprocess.run(base, input=GOOD, capture_output=True, text=True)
        slow = subprocess.run(base + ["--meas-ns", "5000"], input=GOOD, capture_output=True, text=True)
        self.assertNotIn("Q007", fast.stdout)
        self.assertIn("Q007", slow.stdout)

    def test_cli_sarif(self):
        import json
        p = subprocess.run([sys.executable, "-m", "qasm_lint.cli", str(EX), "--format", "sarif"],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 1)
        log = json.loads(p.stdout)
        self.assertEqual(log["version"], "2.1.0")
        results = log["runs"][0]["results"]
        q006 = [r for r in results if r["ruleId"] == "Q006"][0]
        self.assertEqual(q006["level"], "error")
        self.assertEqual(q006["locations"][0]["physicalLocation"]["region"]["startLine"], 6)
        rule_ids = {r["id"] for r in log["runs"][0]["tool"]["driver"]["rules"]}
        self.assertTrue({r["ruleId"] for r in results} <= rule_ids)

    def test_version_matches_pyproject(self):
        import re
        from qasm_lint import __version__
        pyproject = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text()
        self.assertEqual(re.search(r'^version = "([^"]+)"', pyproject, re.M).group(1), __version__)

    def test_readme_lists_every_rule(self):
        import re
        from qasm_lint.sarif import RULES
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        table = {c for row in re.findall(r"^\| (Q\d+(?: / Q\d+)*) \|", readme, re.M) for c in row.split(" / ")}
        self.assertEqual(table, set(RULES))

    def test_sarif_uri_is_percent_encoded(self):
        from qasm_lint.sarif import to_sarif
        found = lint("qreg q[1];")
        log = to_sarif({"circuits/my bell #2.qasm": found, "-": found})
        uris = [r["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] for r in log["runs"][0]["results"]]
        self.assertEqual(set(uris), {"circuits/my%20bell%20%232.qasm", "stdin"})

    def test_cli_exit(self):
        p = subprocess.run([sys.executable, "-m", "qasm_lint.cli", str(EX)], capture_output=True, text=True)
        self.assertEqual(p.returncode, 1); self.assertIn("Q006", p.stdout)


if __name__ == "__main__":
    unittest.main()
