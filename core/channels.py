"""Standard event and state bus channel names."""


class Channels:
    MEDIA_STATUS = "media.status"
    MEDIA_FRAME = "media.frame"
    MEDIA_AUDIO_CHUNK = "media.audio_chunk"
    STT_TRANSCRIPT_UPDATE = "stt.transcript_update"
    CONTEXT_UPDATED = "context.updated"
    AGENT_CONTROL = "agent.control"
    AGENT_STATE = "agent.state"
    AI_HINT_UPDATE = "ai.hint_update"
    TELEMETRY_METRICS = "telemetry.metrics"
    STORAGE_HISTORY_EVENT = "storage.history_event"
