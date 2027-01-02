"""Open, reproducible Roman observation monitoring prototype."""
from .contracts import (
    EventContract, FixtureProvenance, Instrument, Mode, SourceMode,
    VerificationLevel,
)
from .pipeline import OARPipeline, PipelineResult
from .synthetic import (
    FIXTURE_GENERATOR_VERSION, SyntheticObservation, generate_synthetic_observation,
)
from .mast_loader import (
    DEFAULT_MISSION as MAST_DEFAULT_MISSION, MastLoadResult, MastObservation,
    load_mast_observation, observation_from_mast_row, parse_detector_id,
)

__all__ = [
    "EventContract", "FixtureProvenance", "Instrument", "Mode", "SourceMode",
    "VerificationLevel", "OARPipeline", "PipelineResult", "SyntheticObservation",
    "FIXTURE_GENERATOR_VERSION", "generate_synthetic_observation",
    "MastLoadResult", "MastObservation", "MAST_DEFAULT_MISSION",
    "load_mast_observation", "observation_from_mast_row", "parse_detector_id",
]
__version__ = "0.1.0"
