from pathlib import Path
from dotenv import load_dotenv


# Load environment variables from the repository root .env file.
_ROOT_ENV = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(dotenv_path=_ROOT_ENV)
