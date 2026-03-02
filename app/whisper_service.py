# from faster_whisper import WhisperModel

# whisper_model = WhisperModel(
#     "base",        # tiny was too fast but inaccurate for Telugu
#     device="cpu",
#     compute_type="int8",
#     cpu_threads=6,
#     num_workers=2
# )
# whisper_service.py

whisper_model = None

def get_whisper_model():
    try:
        from faster_whisper import WhisperModel

        model = WhisperModel(
            "base",
            device="cpu",
            compute_type="int8",
            cpu_threads=6,
            num_workers=2
        )

        print("✅ Whisper loaded")
        return model

    except ImportError:
        print("⚠️ faster_whisper not installed (Whisper archived)")
        return None