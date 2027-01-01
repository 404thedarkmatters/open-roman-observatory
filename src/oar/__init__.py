"""Open, reproducible Roman observation monitoring prototype."""
from .contracts import EventContract, Instrument, Mode, VerificationLevel
from .pipeline import OARPipeline, PipelineResult
from .synthetic import SyntheticObservation, generate_synthetic_observation

__all__ = [
    "EventContract", "Instrument", "Mode", "VerificationLevel", "OARPipeline",
    "PipelineResult", "SyntheticObservation", "generate_synthetic_observation",
]
__version__ = "0.1.0"
