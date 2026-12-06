"""NeuroRoute estimator training (T-07.02)."""

import os

# transformers 5 asks the HF Hub for optional fast kernels on every .train() call;
# anonymous requests hit HF's rate limit (429) mid-run. Off before transformers loads.
os.environ["USE_HUB_KERNELS"] = "NO"
