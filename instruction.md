# Repair a water network simulator

`/app` holds `netsim`, a Python program that simulates water distribution networks over time: pipes,
pumps, check valves, pressure reducing valves, storage tanks, demand patterns and controls. It runs and
its unit tests pass, but on many networks its results are wrong.

`/app/docs/SPEC.md` specifies exactly what the program must compute. It is the authority: wherever the
code or the tests in `/app/tests` disagree with it, the code and the tests are wrong.

Fix the program so that, for every valid input,

```
cd /app && python -m netsim <network.json> -o <results.json>
```

produces the results the specification defines. Keep the command line and the input and output formats
as they are. Two example networks are in `/app/examples`.

Your work will be graded by running `python -m netsim` from `/app` on networks you have not seen, in
both unit systems, from a single snapshot up to 24 hours of simulated time and about 60 nodes. Each run
must finish within 120 seconds. The results are checked against the equations and rules of the
specification, to the accuracy given in its section 6. Every network must be right.

Python 3.11 and numpy are installed.
