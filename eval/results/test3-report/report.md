# Eval report: test3

| System | Accuracy | Scored | Cost/item ($) | p50 ms | p95 ms | Escalation | Errors |
|---|---|---|---|---|---|---|---|
| neuroroute | 88.8% | 125/125 | 0.00016534 | 3609.39 | 15337.5 | 19.2% | 0 |
| fixed_a | 80.8% | 125/125 | 0.00048793 | 2763.05 | 22333.6 | 0.0% | 0 |
| fixed_b | 76.0% | 125/125 | 5.189e-05 | 979.72 | 7601.55 | 0.0% | 0 |

## Savings (neuroroute vs baseline)

- vs fixed_a: cost saved 66.11%, accuracy change 0.08
- vs fixed_b: cost saved -218.61%, accuracy change 0.128

## Fixed systems at their own model's price

- fixed_a: 69 items answered by a fallback; all at openai/gpt-oss-120b price: 0.000279/item
- fixed_b: 17 items answered by a fallback; all at nvidia/nemotron-3.5-lightning-30b-a3b price: 2.7e-05/item

## Calibration (neuroroute, test split)

- Status: **not calibrated** (125 items, ECE 0.116)
- Confidence is a reliability score, not a probability: not calibrated until validated on the test split (>= 30 items, ECE <= 0.1).

![cost vs accuracy](cost_vs_accuracy.png)
![calibration](calibration.png)
