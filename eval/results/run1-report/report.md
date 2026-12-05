# Eval report: run1

| System | Accuracy | Scored | Cost/item ($) | p50 ms | p95 ms | Escalation | Errors |
|---|---|---|---|---|---|---|---|
| neuroroute | 45.2% | 42/42 | 0.00044642 | 18164.5 | 50553.4 | 0.0% | 7 |
| fixed_a | 59.5% | 42/42 | 0.00028266 | 905.43 | 2369.92 | 0.0% | 0 |
| fixed_b | 51.3% | 39/42 | 0.00028678 | 9723.03 | 24420.2 | 0.0% | 6 |

## Savings (neuroroute vs baseline)

- vs fixed_a: cost saved -57.93%, accuracy change -0.1428
- vs fixed_b: cost saved -55.66%, accuracy change -0.0604

## Calibration (neuroroute, test split)

- Status: **not calibrated** (35 items, ECE 0.2989)
- Confidence is a reliability score, not a probability: not calibrated until validated on the test split (>= 30 items, ECE <= 0.1).

![cost vs accuracy](cost_vs_accuracy.png)
![calibration](calibration.png)
