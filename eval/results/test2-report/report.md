# Eval report: test2

| System | Accuracy | Scored | Cost/item ($) | p50 ms | p95 ms | Escalation | Errors |
|---|---|---|---|---|---|---|---|
| neuroroute | 88.8% | 107/125 | 0.00034688 | 4576.51 | 17083.9 | 26.4% | 0 |
| fixed_a | 83.7% | 98/125 | 0.00048686 | 2707.71 | 22218.8 | 0.0% | 1 |

## Savings (neuroroute vs baseline)

- vs fixed_a: cost saved 28.75%, accuracy change 0.0512

## Calibration (neuroroute, test split)

- Status: **not calibrated** (107 items, ECE 0.1057)
- Confidence is a reliability score, not a probability: not calibrated until validated on the test split (>= 30 items, ECE <= 0.1).

![cost vs accuracy](cost_vs_accuracy.png)
![calibration](calibration.png)
