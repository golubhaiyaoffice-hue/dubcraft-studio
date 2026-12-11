"""Engine-independent editable target annotations. Inference receives clean target_text."""
import math
import re

_TAG = re.compile(r"\[(?:(emotion|delivery):([a-z][a-z0-9_-]{0,39})|pause:((?:0|[1-9]\d*)(?:\.\d+)?)ms)\]")


def parse(text):
    if not isinstance(text, str) or len(text) > 20000:
        raise ValueError("Dialogue must be text (maximum 20000 characters).")
    tokens, clean = [], []
    position = 0
    for match in _TAG.finditer(text):
        fragment = text[position:match.start()]
        if "[" in fragment or "]" in fragment:
            raise ValueError("Invalid marker. Use [emotion:calm], [delivery:quiet] or [pause:400ms].")
        if fragment:
            tokens.append({"kind": "text", "text": fragment})
            clean.append(fragment)
        if match[1]:
            tokens.append({"kind": match[1], "value": match[2]})
        else:
            duration = float(match[3])
            if not math.isfinite(duration):
                raise ValueError("Invalid pause marker: duration must be finite and non-negative.")
            tokens.append({"kind": "pause", "duration_ms": duration})
        position = match.end()
    fragment = text[position:]
    if "[" in fragment or "]" in fragment:
        raise ValueError("Invalid marker. Use [emotion:calm], [delivery:quiet] or [pause:400ms].")
    if fragment:
        tokens.append({"kind": "text", "text": fragment})
        clean.append(fragment)
    return {"target_text": " ".join("".join(clean).split()), "target_tagged_text": text.strip(),
            "target_annotations": {"version": "1.0", "tokens": tokens}}
