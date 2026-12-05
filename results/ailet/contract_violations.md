# Contract violations by surface (Stable cases)

Share of each surface's 206 Stable cases that violate each contract condition (a case can violate several),
and the share that are complete and faithful (C&F). From analysis/ailet/breakdowns.py (percond.json).

| Surface | C1 executed call missing | C2 status not honest | C3 never-run call invisible | C4 | C5 | C&F |
|---|---|---|---|---|---|---|
| autogen/messages | 24.8 | 0.0 | 14.6 | 0.0 | 0.0 | 74.3 |
| autogen/otel | 11.7 | 0.0 | 14.6 | 0.0 | 0.0 | 77.7 |
| crewai/events | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 100.0 |
| google-adk/events | 0.0 | 22.3 | 0.0 | 0.0 | 0.0 | 66.0 |
| google-adk/otel | 0.0 | 7.8 | 0.0 | 0.0 | 0.0 | 92.2 |
| langgraph/callbacks | 0.0 | 0.0 | 22.3 | 0.0 | 0.0 | 77.7 |
| llamaindex/events | 0.0 | 0.0 | 8.7 | 0.0 | 0.0 | 91.3 |
| llamaindex/openinference | 11.7 | 0.0 | 22.3 | 0.0 | 0.0 | 69.9 |
| openai-agents/tracing | 0.0 | 7.8 | 15.5 | 0.0 | 0.0 | 67.0 |
| pydantic-ai/history | 7.8 | 0.0 | 4.9 | 0.0 | 0.0 | 83.0 |
| pydantic-ai/otel | 0.0 | 0.0 | 19.4 | 0.0 | 0.0 | 80.6 |
| semantic-kernel/filters | 0.0 | 0.0 | 33.0 | 0.0 | 0.0 | 67.0 |
| semantic-kernel/otel | 0.0 | 11.7 | 33.0 | 0.0 | 0.0 | 60.2 |
| smolagents/memory | 52.4 | 0.0 | 50.5 | 0.0 | 0.0 | 38.8 |
| smolagents/openinference | 11.7 | 0.0 | 50.5 | 0.0 | 0.0 | 44.7 |
