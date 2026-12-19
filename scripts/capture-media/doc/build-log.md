# Build log

Notes from putting the garden monitor together, one weekend at a time. The parts list and the watering rule are in [the project overview](garden.md).

## Weekend 1

### Wiring the sensor

The sensor reads 2.9 V in dry soil and 1.4 V in a glass of water. The full pin layout is in the [wiring diagram](wiring.svg).

### Testing the relay

The relay clicks reliably at 3.3 V logic, so no level shifter is needed.

## Weekend 2

### Mounting the pump

The pump sits in the reservoir; the tubing runs along the railing to the planter.

### Calibration

| Soil | Reading |
| --- | ---: |
| Dry | 2.9 V |
| Damp | 2.1 V |
| Wet | 1.5 V |

## Open questions

- Does the reservoir need a float switch?
- Should readings go to a file or to a spreadsheet?
