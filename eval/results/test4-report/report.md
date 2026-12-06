# Eval report: test4

| System | Accuracy | Scored | Cost/item ($) | p50 ms | p95 ms | Escalation | Errors |
|---|---|---|---|---|---|---|---|
| neuroroute | 87.2% | 125/125 | 0.00018117 | 3801.42 | 14192.6 | 20.0% | 0 |
| fixed_a | 80.8% | 125/125 | 0.00048793 | 2763.05 | 22333.6 | 0.0% | 0 |
| fixed_b | 76.0% | 125/125 | 5.189e-05 | 979.72 | 7601.55 | 0.0% | 0 |

## Savings (neuroroute vs baseline)

- vs fixed_a: cost saved 62.87%, accuracy change 0.064
- vs fixed_b: cost saved -249.11%, accuracy change 0.112

## Fixed systems at their own model's price

- fixed_a: 69 items answered by a fallback; all at openai/gpt-oss-120b price: 0.000279/item
- fixed_b: 17 items answered by a fallback; all at nvidia/nemotron-3.5-lightning-30b-a3b price: 2.7e-05/item

## Calibration (neuroroute, test split)

- Status: **not calibrated** (125 items, ECE 0.1097)
- Confidence is a reliability score, not a probability: not calibrated until validated on the test split (>= 30 items, ECE <= 0.1).

![cost vs accuracy](cost_vs_accuracy.png)
![calibration](calibration.png)
