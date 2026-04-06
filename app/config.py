import os
YOUTUBE_CHANNEL_CONFIG = [
    {"id": "UCzPpbeK8ANcNKg5aoMB0miw", "name": "Dylan Page"},
    {"id": "UC-CSyyi47VX1lD9zyeABW3w", "name": "Dhruv Rathee"},
    {"id": "UC7KbIaEOuY7H2j-cvhJ3mYA", "name": "Johnny Harris"},
    {"id": "UCsBjURrPoezykLs9EqgamOA", "name": "Fireship"},
    {"id": "UCmTM_hPCeckqN3cPWtYZZcg", "name": "Deshbhakt"},
    {"id": "UCwnKziETDbHJtx78nIkfYug", "name": "Caspian Report"},
    {"id": "UCVG72F2Q5yCmLQfctNK6M2A", "name": "Zateo"},
    {"id": "UCqlthGjbLIci7i3x2gk8P4Q", "name": "Nadir On The Go"},
    {"id": "UCwIzJ_UWnn1Uc8d1H8nCuUA", "name": "Enayet  Chowdhury"}
]

# Derived for backward compatibility with existing imports.
YOUTUBE_CHANNELS = [channel["id"] for channel in YOUTUBE_CHANNEL_CONFIG]
YOUTUBE_CHANNEL_NAME_BY_ID = {channel["id"]: channel["name"] for channel in YOUTUBE_CHANNEL_CONFIG}
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "whisper-large-v3-turbo").strip() or "whisper-large-v3-turbo"