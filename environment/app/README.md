# netsim

Extended-period simulation of water distribution networks: pipes, pumps, check valves, pressure
reducing valves, tanks, demand patterns and controls.

```
python -m netsim examples/two_zone_town.json -o results.json
python -m pytest tests
```

The behaviour is specified in `docs/SPEC.md`.

| module | contents |
|---|---|
| `netsim/units.py` | unit systems and conversion factors |
| `netsim/model.py` | input parsing and validation |
| `netsim/hydraulics.py` | friction, link laws, the snapshot solver and status rules |
| `netsim/simulation.py` | time stepping, patterns, controls and tanks |
| `netsim/cli.py` | command line and output |
