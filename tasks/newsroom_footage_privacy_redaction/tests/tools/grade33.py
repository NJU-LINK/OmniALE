"""Resolve recording inputs for the external evaluator."""
import grade_case_v3_2 as media


def evaluate(sid, output, models, audit_events):
    inputs = media.PUBLIC_DIR if sid == 'dev_field' else media.HELDOUT_DIR
    return models.measure(sid, inputs, output, audit_events, media)
