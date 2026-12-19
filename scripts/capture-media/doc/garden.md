# Balcony garden monitor

A small sensor box that waters the tomatoes when the soil gets dry, and logs every reading so the next season starts with real numbers.

> [!TIP]
> Calibrate the moisture sensor in a glass of water first: that reading is your 100%.

## Parts

- [x] Soil moisture sensor
- [x] Relay board
- [ ] Water pump

| Part | Supply | Cost |
| --- | --- | ---: |
| Moisture sensor | 3.3 V | €4 |
| Relay board | 5 V | €6 |
| Pump and tubing | 5 V | €11 |

## Watering rule

```python
def should_water(moisture, last_watered_hours):
    return moisture < 35 and last_watered_hours > 6
```

![Sketch of the sensor box beside the planter](box.png)
