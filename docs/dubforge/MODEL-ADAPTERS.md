# Registering DubForge models

The runtime adapters are the source of truth for what can run. Separation discovers compatible UVR files from `[paths].uvr_models`. ASR enumerates engines in `backend/forge/tools/asr_engines.py`. TTS enumerates engines and dispatches workers in `backend/forge/tools/tts_engines.py`. Vision uses the configured HTTP runtime in `backend/forge/tools/ai_visual.py` and validates the returned model identity.

For an existing adapter, configure the supported model and runtime paths in the active `prepare.toml`. For example, an existing UVR installation can supply `[paths].uvr_models` as the absolute folder containing its `.onnx` and `.ckpt` weights. A new installation can use `uvr_models = "models/uvr"` relative to the base shown in **Settings → Local setup**. The separation adapter discovers files there and reports each file's supported stem target. Refresh **Models → Separation** to verify discovery, then choose a compatible entry in Prepare.

For a new model family, implement an adapter in the relevant backend module. Define the inputs, device support, language capabilities and parameter validation there. Derive its registry entry from the same engine information so the picker can use verified availability. Exercise the engine with a real model before advertising it as selectable.

Optional descriptors in `models.d/*.toml` or `backend/configs/models.d/*.toml` add catalog documentation. They never load code or add dispatch support. For example, a candidate can be displayed while its adapter is being developed:

```toml
[[model]]
id = "candidate-local-asr"
display = "Candidate local ASR"
category = "asr"
adapter = "candidate_asr"
device = "cpu"
capabilities = ["transcription", "transcription.single"]
languages = ["en"]
```

This entry appears as `unsupported-adapter`. An entry naming a built-in adapter is still `catalog-only` until the adapter itself recognizes a configured installation. For actual models, add license and redistribution facts that can be verified. Neither the registry nor the alpha package downloads or redistributes weights.
