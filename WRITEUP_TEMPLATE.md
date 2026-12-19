# TITAN-PLE: Evidence-Grounded Multi-Tool Harness for Long-Horizon Engineering Tasks

> **Do not submit this template unchanged.** Replace every bracketed field with results from real runs on the 29 public development tasks. Never invent scores, ablations, costs, or failures.

## Headline finding
[One-sentence finding supported by measured dev-set evidence.]

## 1. Insight & failure analysis (25 points)
We designed TITAN-PLE around evidence retrieval, tool execution, and explicit verification rather than a single prompt. On the 29-task dev set, [N] tasks passed [defined pass criterion]. The most common observed failures were [failure categories with counts].

| Failure category | Count | Example task | Root cause | Mitigation tested |
|---|---:|---|---|---|
| Drawing extraction | [ ] | [ ] | [ ] | [ ] |
| Wrong/missing code reference | [ ] | [ ] | [ ] | [ ] |
| Unit/conversion error | [ ] | [ ] | [ ] | [ ] |
| Incomplete deliverable | [ ] | [ ] | [ ] | [ ] |
| Tool/runtime failure | [ ] | [ ] | [ ] | [ ] |

Include actual examples and controlled ablations. Do not infer failure categories without inspecting task logs and grader output.

## 2. Engineering reasoning (25 points)
Choose one representative task. Explain the source documents, revision conflicts, engineering workflow, calculations, tool calls, independent checks, and final deliverables. Compare the agent's path with the workflow a qualified engineer would follow. State what remained unverified.

## 3. Cross-model generalizability (15 points)
Run at least two models on the same 29 tasks with the same harness and evaluation settings.

| Model | Dev score | Input tokens | Output tokens | Runtime | Cost |
|---|---:|---:|---:|---:|---:|
| [Model A] | [ ] | [ ] | [ ] | [ ] | [ ] |
| [Model B] | [ ] | [ ] | [ ] | [ ] | [ ] |

Document judge configuration and ensure model comparisons are controlled.

## 4. Efficiency & scaling (20 points)
Report score against tool calls, tokens, runtime or verification attempts. Identify the accuracy plateau and remaining headroom. Include the required score-vs-cost plot using measured data.

## 5. Clarity & visuals (15 points)
Include:
1. Architecture diagram.
2. Score-vs-cost plot (measured dev results).
3. Failure breakdown across the 29 public tasks.

Explain technical terms for readers outside engineering. Keep the final writeup within 2,000 words.

## Reproducibility
- Repository: [GitHub URL]
- Commit: [40-character SHA]
- `submission.yaml` model: [google-cloud/<id>]
- Official checks: [paste actual successful outputs]
- Dev artifact generation: [command, dataset revision]
- Judge model: [actual judge model and configuration]
