# netsim specification

`netsim` simulates the hydraulics of a water distribution network over time: heads at nodes and flows
in links at a sequence of snapshots, with demand patterns, storage tanks and controls. This document is
the reference for what the program must compute. Where the code or its tests disagree with it, the code
and the tests are wrong.

```
python -m netsim <network.json> -o <results.json>
```

On success the program writes the results and exits with status 0. If the input is invalid or a
snapshot cannot be solved it prints `netsim: error: <reason>` to stderr and exits with status 1.

## 1. Units

The input names its unit system with `"units": "SI"` (the default) or `"units": "US"`. Results are
written in the same system.

| quantity | SI | US |
|---|---|---|
| flow, demand | L/s | US gal/min (gpm) |
| elevation, head, tank level | m | ft |
| pipe length | m | ft |
| pipe and PRV diameter | mm | in |
| pipe roughness | mm | millifeet (0.001 ft) |
| tank diameter | m | ft |
| pressure, PRV setting | m of water | psi |
| kinematic viscosity | m²/s | ft²/s |
| pump curve | head in m, flow in L/s | head in ft, flow in gpm |
| time | s | s |

Constants: g = 9.80665 m/s², 1 ft = 0.3048 m, 1 in = 0.0254 m, 1 US gal = 3.785411784 L,
1 psi = 0.70307 m of water. Pressure is head minus elevation: p = H − z (in m of water, then converted).

## 2. Input

```json
{
  "units": "SI",
  "viscosity": 1.0e-6,
  "duration": 86400, "hydraulic_step": 3600, "pattern_step": 3600,
  "patterns": {"day": [0.6, 0.8, 1.2, 1.4]},
  "junctions":  [{"id": "J1", "elevation": 20.0, "demand": 4.5, "pattern": "day"}],
  "reservoirs": [{"id": "R1", "head": 60.0}],
  "tanks":      [{"id": "T1", "elevation": 45.0, "init_level": 3.0, "min_level": 0.5,
                  "max_level": 6.0, "diameter": 10.0}],
  "pipes":      [{"id": "P1", "start": "J1", "end": "T1", "length": 500, "diameter": 150,
                  "roughness": 0.1, "minor_loss": 2.0, "check_valve": false, "status": "open"}],
  "pumps":      [{"id": "PU1", "start": "R1", "end": "J1", "shutoff_head": 40.0, "coeff": 0.05,
                  "exponent": 1.9, "speed": 1.0, "status": "open"}],
  "prvs":       [{"id": "V1", "start": "J1", "end": "J2", "diameter": 150, "setting": 30.0,
                  "minor_loss": 4.0}],
  "controls":   [{"link": "PU1", "status": "closed", "tank": "T1", "above": 5.0},
                 {"link": "PU1", "status": "open", "at_time": 21600},
                 {"link": "PU1", "speed": 0.8, "at_time": 43200}]
}
```

- Ids are strings and unique across all nodes and links.
- Optional fields and their defaults: `viscosity` 1.0e-6 m²/s (always this value in m²/s, whatever
  the unit system), `duration` 0, `hydraulic_step` 3600, `pattern_step` 3600, `demand` 0, `pattern`
  none (multiplier 1), `minor_loss` 0 for pipes, `check_valve` false, `status` "open", `speed` 1.
- A link's `start` and `end` fix its sign convention: positive flow goes from start to end.
- A PRV must connect two junctions. Controls act on pipes and pumps only.
- `duration` 0 means a single snapshot at t = 0.

## 3. Snapshot hydraulics

A snapshot is solved for given junction demands, tank levels and commanded link states (status and
pump speed, from the input and the controls). Reservoir heads are fixed. A tank is a fixed head equal to
its `elevation` plus its current level. The unknowns are the head H at every junction and the flow Q in
every link.

**Continuity.** At every junction, the sum of flows in minus the sum of flows out equals the junction's
demand at that time.

### 3.1 Pipes

For a pipe with flow Q (m³/s), diameter D, length L, roughness ε, minor-loss coefficient K and area
A = πD²/4, let V = Q/A and Re = |V|·D/ν, with ν the network's kinematic viscosity. The head drop from
start to end is

    H_start − H_end = (f·L/D + K) · V·|V| / (2g)

so both the friction and the minor loss always oppose the direction of flow, and the drop is 0 at
Q = 0. The Darcy friction factor f is

- Re ≤ 2000 (laminar): f = 64/Re
- Re ≥ 4000 (turbulent): the root of the Colebrook-White equation
  1/√f = −2·log10( ε/(3.7·D) + 2.51/(Re·√f) ), solved to full double precision (not an explicit
  approximation such as Swamee-Jain)
- 2000 < Re < 4000 (transition): linear in Re between the two ends,
  f = f₂ + (Re − 2000)/2000 · (f₄ − f₂), where f₂ = 64/2000 and f₄ is the Colebrook-White value at
  Re = 4000 for this pipe's relative roughness.

A pipe with `check_valve: true` allows flow only from start to end. It is **shut** (Q = 0) when the head
at its end is at least the head at its start, and open (obeying the law above, with Q ≥ 0) otherwise.

### 3.2 Pumps

A pump adds head from its start to its end. At speed s (relative to the speed its curve was measured
at) and flow Q ≥ 0, the head it adds follows the affinity laws:

    H_end − H_start = s²·h₀ − r · s^(2−n) · Q^n

with h₀ = `shutoff_head`, r = `coeff` and n = `exponent` in the units of section 1. A pump cannot run
backwards: it is **shut** (Q = 0) when the lift it would have to provide, H_end − H_start, is at least
its shutoff head at the current speed, s²·h₀. A pump with speed 0 is off.

### 3.3 Pressure reducing valves

A PRV keeps the pressure at its downstream (end) node at its `setting` when it can. Its target head is
z_end + setting. It is in exactly one of three states:

- **active**: H_end = z_end + setting, Q ≥ 0, and H_start − H_end ≥ the open-valve loss at Q;
- **open**: the upstream head cannot sustain the setting, so the valve is fully open and acts as a minor
  loss: H_start − H_end = K·V·|V|/(2g) with V = Q/A on the PRV's own diameter, Q ≥ 0, and
  H_end ≤ z_end + setting;
- **closed**: Q = 0, because flow would otherwise reverse (H_end ≥ H_start) or because the downstream
  head is already at or above the target (H_end ≥ z_end + setting).

### 3.4 Link status

A link is **closed** when its input `status` or a control says so, or (pumps) its speed is 0. A closed
link carries no flow and imposes no head relation. Check valves, pumps and PRVs can also shut
themselves as described above. A solution must satisfy, for every link, the law of the state it is in,
together with the conditions that define that state.

### 3.5 Full and empty tanks

A tank is **full** when its level is within 1e-6 m of `max_level` and **empty** when within 1e-6 m of
`min_level`. A full tank accepts no inflow: every link connected to it is treated as if it had a check
valve that allows flow only out of the tank. An empty tank gives no outflow: every connected link only
allows flow into it. A link held at zero flow this way must be one that would otherwise carry flow in
the forbidden direction (for a pipe: the head on the far side is at least the tank head for a full
tank, at most the tank head for an empty one; for a pump, include its shutoff head at the current speed).

## 4. Extended-period simulation

### 4.1 Snapshot times

The simulation solves a snapshot at t = 0 and then repeatedly advances to the next snapshot time until
t = `duration`, where it solves a final snapshot. After a snapshot at time t, the next one is at the
earliest of:

1. the next multiple of `hydraulic_step` after t (snapshots stay on the clock: after an extra snapshot
   at 5000 s with a 3600 s step the next regular one is at 7200 s, not 8600 s);
2. the next multiple of `pattern_step` after t;
3. the time of any timed control later than t;
4. for every tank whose level is changing, the time at which, at the current net inflow, its level
   would reach any of: its `min_level`, its `max_level`, or the level of any control that refers to
   that tank. Only levels more than 1e-6 m away from the current level, in the direction the level is
   moving, are considered;
5. `duration`.

Times within 1e-6 s of each other are the same time.

### 4.2 At each snapshot time

In this order:

1. **Tank levels.** For a step from t₀ to t₁, each tank's level changes by Q_net·(t₁ − t₀)/A_tank,
   where Q_net is the net flow into the tank (over all links connected to it, whichever end the tank
   is) in the snapshot at t₀, and A_tank = π·diameter²/4. The result is limited to
   [`min_level`, `max_level`]. Levels at t = 0 are `init_level`.
2. **Controls**, in the order given in the input. A timed control fires when t is its `at_time`. A level
   control fires when the tank's current level is ≥ `above` − 1e-6 m or ≤ `below` + 1e-6 m. A firing
   control sets the link's commanded `status` and/or the pump's `speed`; a later control in the list
   overrides an earlier one. Commanded states persist until a control changes them.
3. **Demands.** A junction's demand is its base `demand` times its pattern's multiplier for the period
   in force: the multiplier at index ⌊t / pattern_step⌋ modulo the pattern length (t within 1e-6 s of a
   period boundary belongs to the new period).
4. **Hydraulics** as in section 3.

## 5. Output

```json
{
  "units": "SI",
  "snapshots": [
    {"time": 0.0,
     "nodes": {"J1": {"head": 61.2, "pressure": 41.2, "demand": 2.7},
               "R1": {"head": 60.0},
               "T1": {"head": 48.0, "level": 3.0}},
     "links": {"P1": {"flow": 12.5, "status": "open"},
               "V1": {"flow": 3.1, "status": "active"}}}
  ]
}
```

Every snapshot lists every node and every link. Values are in the input's units. `status` is `open` or
`closed` for pipes and pumps (closed for any reason: commanded, check valve, pump shutoff, full or empty
tank) and `active`, `open` or `closed` for PRVs. A tank's `level` is its level at the snapshot time,
before that snapshot's hydraulics are solved.

## 6. Accuracy

Results must satisfy continuity to within 1e-4 L/s at every junction and each link's head law to within
1e-4 m. Snapshot times must be correct to within 0.01 s, and tank levels to within 1e-5 m.
