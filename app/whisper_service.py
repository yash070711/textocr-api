from faster_whisper import WhisperModel

whisper_model = WhisperModel(
    "base",        # tiny was too fast but inaccurate for Telugu
    device="cpu",
    compute_type="int8",
    cpu_threads=6,
    num_workers=2
)