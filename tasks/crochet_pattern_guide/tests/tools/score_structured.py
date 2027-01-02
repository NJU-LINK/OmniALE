"""Grade the illustrated manual through the repository's common PDF checks."""
from pathlib import Path
import sys

from interval_iou import interval_iou

TASK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TASK.parents[1] / 'evaluation'))
from pdf_verifier import main

if __name__ == '__main__':
    main(interval_iou, TASK)
