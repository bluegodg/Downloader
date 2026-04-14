import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'data'
TEMP_DIR = DATA_DIR / 'temp'
OUTPUT_DIR = DATA_DIR / 'output'
LOG_DIR = DATA_DIR / 'logs'
APP_LOG_FILE = LOG_DIR / 'app.log'
STATIC_DIR = BASE_DIR / 'app' / 'static'
TEMPLATES_DIR = BASE_DIR / 'app' / 'templates'

APP_NAME = 'Downloader'
REQUEST_TIMEOUT = 20.0
TEMP_RETENTION_SECONDS = 6 * 60 * 60
DIAGNOSTICS_RECENT_LOG_LINES = 80
DEFAULT_USER_AGENT = (
    'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36'
)
SUPPORTED_PLATFORMS = ('douyin', 'xiaohongshu', 'bilibili')
ADAPTER_PLUGIN_SPECS = tuple(
    spec.strip()
    for spec in os.getenv('DOWNLOADER_ADAPTER_PLUGINS', '').split(',')
    if spec.strip()
)

for path in (DATA_DIR, TEMP_DIR, OUTPUT_DIR, LOG_DIR, STATIC_DIR, TEMPLATES_DIR):
    path.mkdir(parents=True, exist_ok=True)
