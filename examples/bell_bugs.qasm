OPENQASM 3.0;
include "stdgates.inc";
qubit[3] q;
bit[2] c;
h q[0];
cx q[0], q[0];      // same qubit twice
cx q[0], q[1];
c[0] = measure q[0];
x q[0];             // gate after measurement, no reset
c[1] = measure q[4]; // out of range
