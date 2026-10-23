"""Shared bounded text input for dialogue providers."""
import re
from .contracts import WorkbenchError, fields
MAX_HISTORY = 40
MAX_TEXT = 32768

def validate_history(history):
    if not isinstance(history, list) or len(history) > MAX_HISTORY:
        raise WorkbenchError('invalid_chat_history')
    total = 0
    for row in history:
        if (not isinstance(row, dict) or set(row) != {'role', 'content'}
                or row['role'] not in ('user', 'assistant')
                or not isinstance(row['content'], str) or not 1 <= len(row['content']) <= MAX_TEXT):
            raise WorkbenchError('invalid_chat_history')
        total += len(row['content'].encode('utf-8'))
    if total > 128 * 1024:
        raise WorkbenchError('invalid_chat_history')
    return history


def validate_message(value):
    fields(value, ('message', 'history'), ('message',))
    message = value['message']
    if not isinstance(message, str) or not 1 <= len(message.strip()) <= 4096:
        raise WorkbenchError('invalid_assistant_message')
    history = validate_history(value.get('history', []))
    for text in [message] + [row['content'] for row in history]:
        if re.search(r'(?:密码|api_key|token|密钥)\s*[:：=]\s*\S+', text, re.I):
            raise WorkbenchError('assistant_sensitive_input', message='请勿将凭据发送给对话模型。')
    return message.strip(), history
