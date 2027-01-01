"""Local synthetic demonstration entry point."""
from __future__ import annotations
import json
from .pipeline import OARPipeline
from .synthetic import generate_synthetic_observation


def main() -> None:
    obs = generate_synthetic_observation(seed=2407)
    result = OARPipeline(random_seed=2407).run(obs)
    print(json.dumps({"event": result.event.model_dump(mode="json"),
                      "signature_valid": result.event.verify_signature(),
                      "candidate_detected": result.candidate_detected,
                      "vetoed": result.vetoed,
                      "stages": [s.__dict__ for s in result.stages],
                      "report": result.report}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
