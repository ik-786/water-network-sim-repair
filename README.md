# water-network-sim-repair

[![CI](https://github.com/ik-786/water-network-sim-repair/actions/workflows/ci.yml/badge.svg)](https://github.com/ik-786/water-network-sim-repair/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.11-blue) ![format](https://img.shields.io/badge/format-Terminal--Bench%20%2F%20Harbor-lightgrey) ![license](https://img.shields.io/badge/license-MIT-lightgrey)

An agent benchmark task in the [Terminal-Bench](https://www.tbench.ai/) / Harbor format, from civil and
hydraulic engineering. It is a debugging task, not a write-from-scratch one.

The agent gets `netsim`, an extended-period simulator for water distribution networks of about 900
lines (pipes, pumps on variable-speed drives, check valves, pressure reducing valves, storage tanks,
demand patterns and controls), and a precise specification of what it must compute. The program runs,
its example output looks plausible, and its unit tests pass. It still has 11 defects, and each one
changes the results only in a particular hydraulic regime: reversed flow through fittings, warm water,
a pump slowed overnight, a tank filling up halfway through a time step, US customary units. One of the
shipped unit tests asserts one of the defects as correct behaviour.

The agent has to make the simulator follow the specification everywhere. It is graded on 11 networks it
never sees, and every one has to be right.

## Why it is hard

- **No failing test to start from.** Nothing in the container fails. The agent has to read a 200-line
  specification against 900 lines of code, or build its own checks, to find out what is wrong.
- **Each defect hides in one regime.** The two example networks run at speed 1, in SI units, with
  water at 20 C and the tank only ever drawn as an end node, so most defects do not change them at all.
- **Fixing part of it is worth nothing.** Each single defect on its own makes at least two hidden
  networks fail (see the table below), so a repair that finds 10 of the 11 still scores 0.
- **Some defects hide behind others.** The two pump defects sit in different functions and both show
  only on slowed pumps; fixing the pump curve leaves the shutoff check wrong. In the shipped program
  every snapshot of most networks falls on the clock, so the defect that takes the step after an event
  off the clock only becomes visible once the missing tank-level events are added.
- **The tests disagree with the specification.** A unit test asserts that US roughness is in
  millimetres. An agent that trusts the tests over the spec keeps that defect.
- **The physics is unforgiving.** The grader checks head balances to 1e-4 m, so an explicit friction
  approximation in the transition zone, which is within 1 or 2 percent, is caught.

## The planted defects

Each is an exact edit of the reference solution, listed in [`validation/bugs.py`](validation/bugs.py).
[`dev/build_env.py`](dev/build_env.py) applies all of them to produce the shipped program, and CI
checks that the shipped copy is up to date.

| defect | what is wrong | shows up with | hidden networks that fail |
|---|---|---|---|
| `viscosity_ignored` | the viscosity given in the input is read but never used | any fluid that is not water at 20 C | `glycol_cooling_loop`, `grid_49_nodes`, `us_hillside_boosters`, `warm_water_small_bore` |
| `transition_endpoint` | the transition zone interpolates towards Swamee-Jain instead of Colebrook-White | pipes with 2000 < Re < 4000 | `glycol_cooling_loop`, `grid_49_nodes`, `timed_controls_offgrid`, `warm_water_small_bore` |
| `minor_loss_direction` | the minor loss always opposes start-to-end flow, even when the flow is reversed | fittings on pipes carrying flow from end to start | `grid_49_nodes`, `reverse_flow_minor_losses`, `us_customary_town` |
| `affinity_head` | the shutoff head scales with speed instead of speed squared | pumps not at speed 1 | `grid_49_nodes`, `timed_controls_offgrid`, `vfd_booster_station` |
| `shutoff_check_full_speed` | a shut pump is reopened by comparing the lift with its full-speed shutoff head | a slowed pump that cannot reach the downstream head | `us_hillside_boosters`, `vfd_booster_station` (status checks never settle) |
| `prv_setting_as_head` | the PRV setting, a pressure, is used as a head | PRVs whose downstream node is above datum | `grid_49_nodes`, `pressure_zones_prv`, `us_customary_town` |
| `tank_outlets_ignored` | only links drawn into a tank count towards its level | links whose start node is a tank | `grid_49_nodes`, `overflow_and_empty`, `tank_drain_orientation`, `timed_controls_offgrid`, `vfd_booster_station` |
| `no_level_events` | the step is not cut short when a tank reaches a control level or a limit | level controls, tanks that fill or empty | `grid_49_nodes`, `overflow_and_empty`, `tank_drain_orientation`, `timed_controls_offgrid`, `us_customary_town` |
| `steps_not_on_clock` | after an off-grid snapshot the next regular one is a full step later instead of on the clock | any event between hydraulic steps | `grid_49_nodes`, `us_customary_town` |
| `pattern_period_rounded` | the demand pattern period is rounded instead of truncated | snapshots in the second half of a pattern period | `grid_49_nodes`, `overflow_and_empty`, `tank_drain_orientation`, `timed_controls_offgrid`, `us_customary_town` |
| `us_roughness_in_mm` | US roughness (millifeet) is converted as if it were millimetres | US-unit networks | `us_customary_town`, `us_hillside_boosters` |

The last column is generated by `python scripts/run_local.py --matrix`.

## How it is graded

![How the task is graded](docs/grading.svg)

The verifier, [`tests/netcheck.py`](tests/netcheck.py), stores no expected answers and runs no simulator
of its own. For each snapshot the program reports, it checks the numbers against the equations of the
specification:

- **Continuity** at every junction, to 1e-4 L/s.
- **The head law of every open link**, to 1e-4 m: Darcy-Weisbach with a Colebrook-White friction
  factor solved by bisection, laminar and transition branches as specified, minor losses with the sign
  of the flow; the pump curve with affinity laws at the current speed; the PRV's active or fully open
  condition.
- **Every zero flow must be justified**: a closed status or control, a check valve facing a higher head,
  a pump whose shutoff head at its speed cannot reach the lift, a PRV whose downstream head is above
  its target or above its upstream head, or a full or empty tank.

Between snapshots it replays the clock: from the flows the program itself reported, it computes when
the next snapshot is due (the next hydraulic step on the clock, the next pattern period, the next timed
control, or the moment a tank reaches a control level or a limit), what each tank's level must be by
then, which controls fire and which pattern multiplier is in force. Because event times and levels are
derived from the program's own flows, a correct solver with a different convergence tolerance or
iteration order still passes.

## Hidden networks

| network | units | span | what it exercises |
|---|---|---|---|
| `reverse_flow_minor_losses` | SI | 1 snapshot | two sources on a looped grid, pipes drawn against the flow with fittings, a check valve that must shut |
| `warm_water_small_bore` | SI | 1 snapshot | water at 50 C in a building, 12 to 40 mm pipes in laminar, transitional and turbulent flow |
| `glycol_cooling_loop` | SI | 1 snapshot | a water-glycol process loop at 3.8 times the viscosity of water |
| `pressure_zones_prv` | SI | 1 snapshot | three PRVs, one regulating, one fully open, one shut by a second source |
| `us_hillside_boosters` | US | 1 snapshot | parallel boosters, one on a drive at 85 % that cannot reach the lift |
| `vfd_booster_station` | SI | 6 h | boosters slowed by timed controls, one shuts itself at the lower speed |
| `us_customary_town` | US | 24 h | gpm, ft, psi and millifeet, an elevated tank with level controls, a PRV zone |
| `tank_drain_orientation` | SI | 24 h | a tank that feeds through pipes drawn from it, level controls inside 2 h pattern periods |
| `overflow_and_empty` | SI | 16 h | one tank fills and must refuse inflow, another empties and must stop giving water |
| `timed_controls_offgrid` | SI | 24 h | controls at 05:30, 08:30 and 22:15, a 30 min pattern step, a gravity main switched in and out |
| `grid_49_nodes` | SI | 24 h | a 7 x 7 looped grid with mixed pipe orientation, two tanks, two pumps, a PRV zone, water at 10 C |

[`dev/make_cases.py`](dev/make_cases.py) builds them and prints a census of each run (flow regimes, links
that closed, PRV states, off-grid snapshots), so a network that stops exercising what it was built for
is visible.

## Validation

`python scripts/run_local.py --all` runs the verifier on the reference solution, on the program as
shipped and on 11 variants of the reference that each contain one defect. CI runs it on every push,
together with the oracle and null checks inside Docker.

| program | reward |
|---|---|
| reference solution | 1 |
| shipped program (all 11 defects) | 0 |
| reference + any single defect | 0, for each of the 11 |

The verifier was also run on a deliberately different correct build: status tolerances 10 to 20 times
looser, a Newton tolerance of 2e-6 m, a looser Colebrook iteration and a cold start at every status
trial. It passed all 11 networks, so the grading does not depend on the reference's numerical choices.

## Layout

```text
instruction.md            the task statement the agent sees
task.toml                 metadata and time limits
environment/Dockerfile    python:3.11-slim with numpy and pytest
environment/app/          what the agent gets in /app
  netsim/                 the simulator with the defects (generated, do not edit)
  docs/SPEC.md            the specification
  tests/                  the shipped unit tests
  examples/               two example networks
solution/solve.sh         reference solution (oracle): installs the corrected package
solution/netsim/          the corrected package
tests/test.sh             runs the verifier, writes /logs/verifier/reward.txt (1 = pass)
tests/test_outputs.py     runs netsim on each hidden network and checks it
tests/netcheck.py         the checker
tests/cases/              the hidden networks
validation/bugs.py        the planted defects, as exact edits
dev/build_env.py          builds environment/app/netsim from the reference and the defects
dev/make_cases.py         builds the hidden networks
scripts/run_local.py      runs the task without Docker
```

## Running it

With Docker:

```bash
docker build -t task-env environment
# reference solution, expect 1
docker run --rm -v "$PWD/tests:/tests" -v "$PWD/solution:/solution" task-env \
  bash -c "bash /solution/solve.sh && bash /tests/test.sh; cat /logs/verifier/reward.txt"
# the program as shipped, expect 0
docker run --rm -v "$PWD/tests:/tests" task-env bash -c "bash /tests/test.sh; cat /logs/verifier/reward.txt"
```

Without Docker (Python 3.11, numpy and pytest), from the repository root:

```bash
python scripts/run_local.py --oracle
python scripts/run_local.py --bug no_level_events
python scripts/run_local.py --all
python scripts/run_local.py --matrix
```

After changing the reference solution or a defect, run `python dev/build_env.py`; after changing a
network, run `python dev/make_cases.py`.

## Notes

- The hidden networks are public in this repository, so the task suits demonstration and agent
  development, not contamination-free evaluation. For a private benchmark, keep `tests/cases/`,
  `solution/` and `validation/` out of any public copy.
- All networks are synthetic. The friction, pump and valve laws follow standard practice (as in EPANET),
  but the specification fixes details EPANET leaves to its implementation, such as a linear transition
  zone and exact event times, so that every result can be checked from first principles.

## Related

- [terminal-bench-engineering-tasks](https://github.com/ik-786/terminal-bench-engineering-tasks): power
  flow, truss and multi-revolution Lambert tasks, where the agent writes the solver.
- [semi-batch-reactor-safety-control](https://github.com/ik-786/semi-batch-reactor-safety-control): a
  chemical reactor safety controller task.
- [reward-hacking-detector](https://github.com/ik-786/reward-hacking-detector): flags agents that pass
  tests without solving the task.

## License

MIT
