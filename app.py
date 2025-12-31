import os
from uuid import uuid4
from datetime import datetime
from dotenv import load_dotenv

from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS

from sqlalchemy.orm import sessionmaker
from sqlalchemy import select
from models import init_db, User, Session, Message, MoodLog

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///mhc_bot.db")
SECRET_KEY = os.getenv("SECRET_KEY", "change_this")

engine = init_db(DATABASE_URL)
SessionLocal = sessionmaker(bind=engine, autoflush=False, future=True)

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.config["SECRET_KEY"] = SECRET_KEY
CORS(app, resources={r"/api/*": {"origins": "*"}})  # for dev; set specific origin later

# Simple keyword lists
CRISIS_KEYWORDS = [
    "suicide", "kill myself", "end it all", "can't live", "cant live", "die myself",
    "i want to die", "i'll kill myself", "i will kill myself"
]
NEGATIVE_KEYWORDS = ["sad", "lonely", "anxious", "stressed", "depressed", "scared", "overwhelmed", "panic"]


def detect_crisis(text: str) -> bool:
    t = text.lower()
    return any(k in t for k in CRISIS_KEYWORDS)


def detect_negative(text: str) -> bool:
    t = text.lower()
    return any(k in t for k in NEGATIVE_KEYWORDS)


def bot_reply(user_text: str) -> str:
    if detect_crisis(user_text):
        return (
            "I'm really sorry you're feeling this. If you are in immediate danger, please contact emergency services now.\n"
            "You deserve support — please consider contacting a trusted person or a local helpline. "
            "If you want, I can share helpline info for your country."
        )
    if detect_negative(user_text):
        return (
            "I hear you — that sounds heavy. Would you like a short grounding exercise, a breathing exercise, or to talk more about what's worrying you?"
        )
    return "Thanks for sharing — tell me more about how your day is going or how you're feeling."


# ---- Helper DB functions ----
def get_user_by_name(db, name: str):
    stmt = select(User).where(User.name == name)
    res = db.execute(stmt).scalars().first()
    return res


def get_user_by_id(db, user_id: str):
    stmt = select(User).where(User.id == user_id)
    return db.execute(stmt).scalars().first()


@app.route("/")
def index():
    # Serve the test UI file
    return send_from_directory("static", "index.html")


@app.route("/api/start", methods=["POST"])
def api_start():
    payload = request.get_json() or {}
    name = (payload.get("name") or "").strip()
    mood = payload.get("mood")
    note = (payload.get("note") or "").strip() if payload.get("note") else None

    if not name:
        return jsonify({"error": "Name is required"}), 400

    db = SessionLocal()
    try:
        user = get_user_by_name(db, name)
        if not user:
            user = User(id=str(uuid4()), name=name, created_at=datetime.utcnow())
            db.add(user)
            db.commit()

        session_obj = Session(id=str(uuid4()), user_id=user.id, started_at=datetime.utcnow(), ended_at=None)
        db.add(session_obj)

        # optional mood log
        if mood is not None:
            try:
                rating = int(mood)
                if 1 <= rating <= 5:
                    mood_entry = MoodLog(id=str(uuid4()), user_id=user.id, rating=rating, note=note, created_at=datetime.utcnow())
                    db.add(mood_entry)
            except ValueError:
                pass

        db.commit()

        disclaimer = (
            "Hi — I'm your mental health companion. I'm not a professional, but I'm here to listen.\n"
            "If you are in crisis, contact emergency services or a trusted person immediately."
        )

        return jsonify({
            "session_id": session_obj.id,
            "user_name": user.name,
            "welcome_message": disclaimer
        })
    finally:
        db.close()


@app.route("/api/chat", methods=["POST"])
def api_chat():
    payload = request.get_json() or {}
    session_id = payload.get("session_id")
    text = (payload.get("text") or "").strip()

    if not session_id or not text:
        return jsonify({"error": "session_id and text are required"}), 400

    db = SessionLocal()
    try:
        stmt = select(Session).where(Session.id == session_id)
        session_obj = db.execute(stmt).scalars().first()
        if not session_obj:
            return jsonify({"error": "Invalid session"}), 400

        # save user message
        user_msg = Message(id=str(uuid4()), session_id=session_id, sender="user", text=text, timestamp=datetime.utcnow())
        db.add(user_msg)
        db.commit()

        # bot reply logic
        reply = bot_reply(text)

        bot_msg = Message(id=str(uuid4()), session_id=session_id, sender="bot", text=reply, timestamp=datetime.utcnow())
        db.add(bot_msg)
        db.commit()

        return jsonify({"reply": reply})
    finally:
        db.close()


@app.route("/api/moods", methods=["GET"])
def api_moods():
    user_id = request.args.get("user_id")
    if not user_id:
        return jsonify({"error": "user_id required"}), 400

    db = SessionLocal()
    try:
        stmt = select(MoodLog).where(MoodLog.user_id == user_id).order_by(MoodLog.created_at.desc())
        rows = db.execute(stmt).scalars().all()
        out = [
            {"id": r.id, "rating": r.rating, "note": r.note, "created_at": r.created_at.isoformat()}
            for r in rows
        ]
        return jsonify({"moods": out})
    finally:
        db.close()


@app.route("/api/end", methods=["POST"])
def api_end():
    payload = request.get_json() or {}
    session_id = payload.get("session_id")
    if not session_id:
        return jsonify({"status": "no session_id provided"}), 400

    db = SessionLocal()
    try:
        stmt = select(Session).where(Session.id == session_id)
        session_obj = db.execute(stmt).scalars().first()
        if session_obj:
            session_obj.ended_at = datetime.utcnow()
            db.commit()
        return jsonify({"status": "ended"})
    finally:
        db.close()


if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
