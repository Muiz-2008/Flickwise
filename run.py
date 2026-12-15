"""Start the development server:  python run.py  then open http://127.0.0.1:5001

Port 5001 is used because macOS reserves 5000 for AirPlay Receiver.
"""

from dotenv import load_dotenv

load_dotenv()  # read TMDB_API_KEY etc. from .env *before* the app reads its config

from app import create_app  # noqa: E402  (must come after load_dotenv)

app = create_app()

if __name__ == "__main__":
    app.run(debug=True, port=5001)
