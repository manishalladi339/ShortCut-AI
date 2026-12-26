#!/opt/shortcut-voice/bin/python
"""Opt-in HTDemucs entrypoint; never disable PyTorch's weights-only mode."""
import os
os.environ["TORCH_FORCE_WEIGHTS_ONLY_LOAD"] = "1"

from torch.serialization import safe_globals
from demucs.htdemucs import HTDemucs
from demucs.separate import main

# The official single-model checkpoint includes this architecture class.
# Reject unknown additional serialized globals rather than disabling the
# weights-only policy. Model compatibility must be qualified on real media.
with safe_globals([HTDemucs]):
    main()
