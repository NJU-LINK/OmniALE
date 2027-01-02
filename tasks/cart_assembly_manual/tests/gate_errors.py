"""Candidate defects and evaluator infrastructure failures have distinct outcomes."""
import subprocess


class CandidateError(ValueError):
    """An observed defect in the submitted delivery."""


class InfrastructureError(RuntimeError):
    """A missing tool, timeout, or evaluator-side execution failure; never a zero."""


class ReviewError(ValueError):
    """Invalid/mismatched independent review; not a candidate defect."""


def run_tool(command, timeout=120, attempts=3):
    """Retry only infrastructure failures; decoded bad media is a candidate error."""
    if type(attempts) is not int or not 1 <= attempts <= 3:
        raise ValueError('Infrastructure attempts must be an integer in [1, 3]')
    for attempt in range(1, attempts + 1):
        try:
            result = subprocess.run([str(v) for v in command], capture_output=True,
                                    text=True, encoding='utf-8', errors='replace', timeout=timeout)
        except (FileNotFoundError, PermissionError) as exc:
            raise InfrastructureError(str(exc)) from exc
        except (subprocess.TimeoutExpired, OSError) as exc:
            if attempt == attempts:
                raise InfrastructureError(f'Tool infrastructure failure after {attempt} attempts: {exc}') from exc
            continue
        if result.returncode:
            message = (result.stderr or result.stdout or 'No diagnostic output')[-3000:]
            unavailable = ('No such filter', 'error while loading shared libraries',
                           'Unknown decoder', 'Decoder not found', 'Cannot load lib',
                           'not compiled', 'No device available', 'Cannot allocate memory',
                           'No space left', 'Resource temporarily unavailable',
                           'Failed to allocate', 'Failed allocating', 'Unable to allocate',
                           'Out of memory', 'Memory allocation failed', 'std::bad_alloc')
            # Signals and host resource exhaustion do not establish bad media.
            if result.returncode < 0 or any(token.lower() in message.lower() for token in unavailable):
                if attempt == attempts:
                    raise InfrastructureError(f'Tool infrastructure failure after {attempt} attempts (exit {result.returncode}): {message}')
                continue
            raise CandidateError(f'Media cannot be decoded/probed (exit {result.returncode}): {message}')
        result.infrastructure_attempts = attempt
        return result
