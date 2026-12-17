# Baseline sources

- `camel/`: complete, unmodified upstream source at
  `f083b6b396399d3b3c7f2ddaf613a5945eaf32d8`, Apache 2.0. All 63 files were
  verified against the upstream GitHub archive on October 14, 2026.
- `patches/`: explicit pre-existing fix for argument label propagation, applied
  to the CaMeL baseline. It is not our proposed contribution.
- `airgap/minimizer.py`: our paper-based two-stage conversation-handoff
  adaptation, restored from the archive. This is not official AirGapAgent code.

The [matched comparison protocol](../experiments/restaurant_agent/docs/baselines.md)
defines the real-Qwen runs and distinguishes published mechanisms from host
integration choices. Earlier Pi-based trials remain on the archive branch.
