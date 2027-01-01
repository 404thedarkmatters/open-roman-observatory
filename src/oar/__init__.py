"""Open, reproducible Roman observation monitoring prototype."""
from .contracts import (
    EventContract, FixtureProvenance, Instrument, Mode, SourceMode,
    VerificationLevel,
)
from .pipeline import OARPipeline, PipelineResult
from .synthetic import (
    FIXTURE_GENERATOR_VERSION, SyntheticObservation, generate_synthetic_observation,
)

__all__ = [
    "EventContract", "FixtureProvenance", "Instrument", "Mode", "SourceMode",
    "VerificationLevel", "OARPipeline", "PipelineResult", "SyntheticObservation",
    "FIXTURE_GENERATOR_VERSION", "generate_synthetic_observation",
]
__version__ = "0.1.0"
