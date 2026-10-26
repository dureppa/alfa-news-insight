"""News worker readiness without loading a model or making external requests."""

import json
import os
from pathlib import Path

import psycopg

from recommendations.diagnostics import pipeline_status
from recommendations.encoder import ASSETS, DEFAULT_ENCODER_DIR


def ready(model_dir: Path, prepared_cards: int) -> bool:
    return prepared_cards > 0 and all(
        (model_dir / asset.local).is_file()
        and (model_dir / asset.local).stat().st_size == asset.size
        for asset in ASSETS
    )


def main() -> int:
    try:
        status = pipeline_status(os.environ["RECOMMENDATIONS_DATABASE_URL"])
        path = Path(os.environ.get("RECOMMENDATIONS_ENCODER_DIR", str(DEFAULT_ENCODER_DIR)))
        result = ready(path, status.prepared_cards)
        print(
            json.dumps(
                {
                    "ready": result,
                    "prepared_cards": status.prepared_cards,
                    "pending_cards": status.pending_cards,
                    "source_errors": status.source_errors,
                }
            )
        )
        return 0 if result else 1
    except (KeyError, OSError, ValueError, psycopg.Error):
        print('{"ready":false}')
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
