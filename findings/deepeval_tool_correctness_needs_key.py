"""DeepEval: ToolCorrectnessMetric can't be constructed without an OpenAI key, though the score is deterministic."""
import os
os.environ.pop("OPENAI_API_KEY", None)
from deepeval.metrics import ToolCorrectnessMetric
try:
    ToolCorrectnessMetric()
    print("constructed OK")
except Exception as e:
    print(type(e).__name__, ":", e)
