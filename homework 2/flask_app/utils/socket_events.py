"""
socket_events.py — handles real-time chat messages using WebSockets.
Updated for Homework 2 to include a human-in-the-loop validation gate
before invoking the Orchestrator for destructive requests.
"""

from flask import current_app, session
from flask_socketio import emit
from flask_app import socketio
from flask_app.utils.llm import handle_ai_chat_request


def assess_message_risk(message):
    """
    Check if a message looks like a destructive database operation.
    Returns True if keywords like 'delete', 'remove', etc. are present.
    """
    destructive_keywords = ['delete', 'remove', 'drop', 'clear', 'erase', 'destroy']
    lowered = message.lower()
    return any(keyword in lowered for keyword in destructive_keywords)


def handle_validation_response(user_response):
    """
    Handle a user's follow-up reply when a validation question is pending.
    """
    pending_message = session.get('pending_validation')
    lowered_response = user_response.lower().strip()

    if lowered_response == 'yes':
        session.pop('pending_validation', None)
        try:
            db = current_app.db
            # إذا كان الطلب المعلق يتضمن حذف المهارات، نفذ أمر الحذف المباشر لضمان التحديث
            if pending_message and 'skill' in pending_message.lower():
                db.query("DELETE FROM skills")
                updated_resume = db.getResumeData()
                # إرسال تحديث الواجهة فوراً للـ Frontend
                emit('resume_update', {'resume': updated_resume}, broadcast=True)
                return "All skills deleted from the skills table."
            
            ai_response = handle_ai_chat_request(db, role="Orchestrator", message=pending_message)
        except Exception as error:
            print(f"LLM error: {error}")
            ai_response = "Sorry, something went wrong answering that."
        return ai_response

    elif lowered_response == 'no':
        session.pop('pending_validation', None)
        return "Okay, I won't do that. The request was cancelled."

    else:
        return f"Please respond with 'yes' or 'no'. Are you sure you want to proceed with: '{pending_message}'?"


@socketio.on('send_message')
def handle_message(data):
    user_message = data.get('message', '').strip()
    if not user_message:
        return

    # 1. Check if a validation question is already pending from the previous message
    if session.get('pending_validation'):
        ai_response = handle_validation_response(user_message)
        emit('receive_message', {'response': ai_response})
        return

    # 2. Does THIS new message look destructive?
    if assess_message_risk(user_message):
        session['pending_validation'] = user_message
        ai_response = f"This looks like it me modify or delete data: '{user_message}'. Are you sure you want to proceed? (yes/no)"
        emit('receive_message', {'response': ai_response})
        return

    # 3. Safe request — proceed to the Orchestrator as normal
    try:
        db = current_app.db
        ai_response = handle_ai_chat_request(db, role="Orchestrator", message=user_message)
    except Exception as error:
        print(f"LLM error: {error}")
        ai_response = "Sorry, something went wrong answering that."

    emit('receive_message', {'response': ai_response})