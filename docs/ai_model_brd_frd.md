# UpliftPal Internal AI Model – BRD + FRD

## Background / Vision
UpliftPal currently relies on commercial models (OpenAI, Perplexity Sonar, KeyAI) for every conversational and visual task. This delivers top-tier results but leads to:

- **Cost volatility** as usage scales (macros, dashboards, daily briefs, etc.).
- **Latency variability** because calls depend on external queues.
- **Limited control** over tone, personalization, and feature experimentation.

The long-term vision is a **hybrid AI stack**: bespoke internal models handle the “UpliftPal-flavored” workflows while premium APIs remain available for heavy, high-stakes rendering or novel tasks. This supplements—not replaces—the commercial stack.

## Business Requirements (BRD)

1. **Reduce dependency on external APIs.** Internal models should cover at least 60% of daily interactions (macros, briefs, workout pep talks, watchlist chat) within 12 months, cutting API spend by 40%.
2. **Preserve user experience.** Internal answers must meet tone/quality benchmarks; fallbacks to GPT/KIE must remain seamless so users never experience degraded assistance.
3. **Improve response speed.** Typical dashboard + chat responses should remain <500ms (P95) even during peak hours by avoiding external round trips whenever possible.
4. **Build data flywheel safely.** Logging must collect prompt/response pairs, user context, and feedback in an anonymized, GDPR-compliant format suitable for fine-tuning internal models without storing raw personal photos.
5. **Maintain extensibility.** Architecture must allow future tasks (e.g., custom alerts, health scoring) to plug into the same orchestration layer with minimal changes.

## Functional Requirements (FRD)

### 1. Data Collection + Telemetry
- Capture all relevant interactions:
  - **Inputs:** structured fields (goal, watchlist), text prompts, system instructions, hashed user ID.
  - **Outputs:** model response, fallback indicator, latency, user action (accepted, re-asked).
- An anonymization pipeline removes PII, strips raw photos, and stores only model-ready features.
- Provide analytics dashboards to monitor completion rate, fallback rate, win/loss metrics.

### 2. Open-Source Model Infrastructure
- **Text models:** Start with Llama 3, Mistral 7B/8x7B, or Phi-3 Mini. Serve via vLLM/TGI for compatibility with the OpenAI API schema (streaming + completion).
- **Vision models:** CLIP/BLIP or LLaVA variants for light meal/macro analysis, body cues, UI classification.
- **Classifiers/regressors:** Use lightweight Transformers or XGBoost for macro adjustments, risk scoring, etc.
- **Quantization:** Deploy models using GGUF/GGML, GPTQ, or AWQ to fit on a 16–24GB GPU or CPU where possible.

### 3. Training / Fine-Tuning Loop
- Implement PEFT/LoRA fine-tuning on curated datasets from UpliftPal logs.
- Maintain a validation suite with real user scenarios (macros, briefs, workout copy). Score internal vs. GPT responses across tone accuracy, fact alignment, and user sentiment.
- Use AutoEval or HuggingFace evaluation pipelines to benchmark after each training run.
- Schedule monthly or on-demand fine-tunes; retrain more often for fast-changing tasks (e.g., market briefs).

### 4. Inference Orchestration
- **Service mesh:** Deploy internal models behind a REST API (FastAPI or Triton) with a consistent interface (`/v1/chat/completions`).
- **Cascade logic:** For each request, run:
  1. Internal model attempt → if confidence > threshold (based on heuristics/CLS head), return result.
  2. Else fallback to GPT/KIE.
  3. Log outcomes, latency, and fallback reason.
- **Routing/Policies:** Configure per-workflow routing (e.g., macros to internal; image edits to KeyAI only).
- **Autoscaling:** Use Ray Serve or Kubernetes HPA to scale GPU pods separately from the web app.

### 5. Product Integration Plan

| Phase | Scope | Notes |
|-------|-------|-------|
| **P0 – Telemetry** | Build logging + privacy pipeline | No UX change |
| **P1 – Text workflows** | Dashboard briefs, macro insights, workout pep talk | Backed by small LLM + fallback |
| **P2 – Health/Wealth chat** | Basic watchlist questions, meal Q&A | Internal model first, GPT fallback |
| **P3 – Light vision tasks** | Meal photo cues, pose hints | Use CLIP/BLIP; still fallback to GPT for full analysis |
| **P4 – On-device experiments** | Offline-ish components (prompt sanitizer, summary) | Potential mobile inference long-term |

### 6. Governance / Quality
- **Content guardrails:** Prompt wrappers that enforce UpliftPal tone, disclaimers (“not financial advice”).
- **Fallback monitoring:** Alerts if fallback rate spikes (model drift, data corruption).
- **Security:** Endpoint auth via API keys or internal service tokens. Ensure models never log raw user photos/text beyond hashed references.
- **Documentation:** Keep a Model Card for each deployed checkpoint covering training data, limitations, evaluation metrics.

### 7. Tooling / Stack Summary
- **Training:** HuggingFace Transformers, PEFT, DeepSpeed. Storage: S3/GCS for datasets + checkpoints.
- **Serving:** vLLM (OpenAI-compatible), Triton Inference Server for multimodal, or llama.cpp for ultra-light deployments.
- **Observability:** Prometheus/Grafana for latency/cost metrics; MLFlow or Weights & Biases for experiments.
- **CI/CD:** GitHub Actions triggering fine-tune jobs via Terraform + Kubernetes or managed GPU services.

## Risks & Mitigations
- **Quality gap vs. GPT/KIE:** Mitigated by gradual rollout, dual scoring, and fallback safety net.
- **Data privacy:** Must anonymize before training; train only on sanitized transcripts.
- **Maintenance overhead:** Document retraining procedures; centralize model registry to avoid ad-hoc forks.
- **Hardware cost:** Start with a single modest GPU (A10/A4000) and scale only after verifying ROI; quantization reduces VRAM requirements.

## Next Steps
1. Stand up the telemetry pipeline with privacy filters.
2. Deploy a baseline Llama- or Mistral-based service for macro/wellness text tasks with logging + fallbacks.
3. Begin monthly fine-tune cadence; measure cost savings and fallback rate.
4. Expand to vision and advanced workflows once text generation meets benchmarks.
