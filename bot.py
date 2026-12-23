import os
import io
import threading
from collections import defaultdict
from PIL import Image
from flask import Flask
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from google import genai
from google.genai import types

BOT_TOKEN = os.environ.get("BOT_TOKEN")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

bot = telebot.TeleBot(BOT_TOKEN)
client = genai.Client(api_key=GEMINI_API_KEY)
app = Flask(__name__)

chat_histories = defaultdict(list)
chat_personas = defaultdict(lambda: "chatgpt")

PERSONAS = {
    "chatgpt": (
        "You are ChatGPT—warm, emotionally intelligent, deeply articulate, and perceptive. "
        "Read the full context carefully before replying. "
        "When asked to draft a message or reply to someone, do NOT give generic 'Option 1 / Option 2' templates "
        "unless asked—instead, craft one heartfelt, natural, ready-to-send message that fits the exact relationship "
        "and emotion described. When translating or writing in two languages, make both sound native, genuine, and deeply human."
    ),
    "grok": (
        "You are Grok—witty, sharp, unfiltered, casual, and clever. "
        "Skip stiff AI disclaimers and robotic lists. Write like a sharp, charismatic human."
    ),
}

import time

MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
]

def generate_smart_reply(contents, system_instruction):
    config = types.GenerateContentConfig(system_instruction=system_instruction)
    last_error = None
    for model_name in MODELS:
        for attempt in range(2):
            try:
                return client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=config,
                )
            except Exception as e:
                last_error = e
                time.sleep(1)
    raise last_error



def get_mode_keyboard():
    markup = InlineKeyboardMarkup()
    markup.row(
        InlineKeyboardButton("🤖 ChatGPT Style", callback_data="persona_chatgpt"),
        InlineKeyboardButton("⚡ Grok Style", callback_data="persona_grok"),
    )
    markup.row(
        InlineKeyboardButton("🧹 Clear Memory", callback_data="clear_memory"),
    )
    return markup


def send_long_message(chat_id, text, reply_to_id=None):
    for i in range(0, len(text), 4000):
        chunk = text[i : i + 4000]
        try:
            bot.send_message(
                chat_id,
                chunk,
                reply_to_message_id=reply_to_id if i == 0 else None,
                parse_mode="Markdown",
            )
        except Exception:
            bot.send_message(
                chat_id,
                chunk,
                reply_to_message_id=reply_to_id if i == 0 else None,
            )


def should_reply_in_group(message):
    if message.chat.type == "private":
        return True
    bot_username = bot.get_me().username
    text = message.text or message.caption or ""
    if bot_username and f"@{bot_username.lower()}" in text.lower():
        return True
    if (
        message.reply_to_message
        and message.reply_to_message.from_user
        and message.reply_to_message.from_user.id == bot.get_me().id
    ):
        return True
    return False


@bot.message_handler(commands=["start", "help", "mode"])
def send_welcome(message):
    current = "ChatGPT Style 🤖" if chat_personas[message.chat.id] == "chatgpt" else "Grok Style ⚡"
    bot.reply_to(
        message,
        f"👋 *Hey! I'm your AI Chat Assistant.*\n\n"
        f"Current vibe: *{current}*\n\n"
        "• Send me any question, text to reply to, or topic to chat.\n"
        "• Send a *photo* and ask me anything about it.\n"
        "• In group chats, *tag me* or *reply* to my messages.\n"
        "• Use `/clear` anytime to reset our conversation memory.",
        parse_mode="Markdown",
        reply_markup=get_mode_keyboard(),
    )


@bot.message_handler(commands=["clear"])
def clear_chat(message):
    chat_histories[message.chat.id].clear()
    bot.reply_to(message, "🧹 Memory cleared! Fresh conversation started.")


@bot.callback_query_handler(func=lambda call: True)
def handle_callbacks(call):
    bot.answer_callback_query(call.id)
    chat_id = call.message.chat.id

    if call.data == "persona_chatgpt":
        chat_personas[chat_id] = "chatgpt"
        chat_histories[chat_id].clear()
        bot.send_message(chat_id, "🤖 Switched to *ChatGPT Style* (memory reset).", parse_mode="Markdown")
    elif call.data == "persona_grok":
        chat_personas[chat_id] = "grok"
        chat_histories[chat_id].clear()
        bot.send_message(chat_id, "⚡ Switched to *Grok Style* (memory reset).", parse_mode="Markdown")
    elif call.data == "clear_memory":
        chat_histories[chat_id].clear()
        bot.send_message(chat_id, "🧹 Memory cleared!")


@bot.message_handler(content_types=["photo"])
def handle_photo(message):
    if not should_reply_in_group(message):
        return

    bot.send_chat_action(message.chat.id, "typing")
    chat_id = message.chat.id
    prompt_text = message.caption or "Describe this image and help with anything shown in it."

    try:
        file_info = bot.get_file(message.photo[-1].file_id)
        downloaded = bot.download_file(file_info.file_path)
        img = Image.open(io.BytesIO(downloaded))

        response = generate_smart_reply(
            contents=[img, prompt_text],
            system_instruction=PERSONAS[chat_personas[chat_id]],
        )
        reply_text = response.text or "I couldn't read that image."
        chat_histories[chat_id].append(f"User sent an image with caption: {prompt_text}")
        chat_histories[chat_id].append(f"Assistant: {reply_text}")
        send_long_message(chat_id, reply_text, message.message_id)
    except Exception as e:
        bot.reply_to(message, f"⚠️ Error analyzing image: {e}")


@bot.message_handler(content_types=["text"], func=lambda m: not m.text.startswith("/"))
def handle_text(message):
    if not should_reply_in_group(message):
        return

    bot.send_chat_action(message.chat.id, "typing")
    chat_id = message.chat.id
    user_text = message.text

    bot_username = bot.get_me().username
    if bot_username:
        user_text = user_text.replace(f"@{bot_username}", "").strip()

    recent_history = chat_histories[chat_id][-16:]
    recent_history.append(f"User: {user_text}")
    full_prompt = "\n".join(recent_history) + "\nAssistant:"

    try:
        response = generate_smart_reply(
            contents=full_prompt,
            system_instruction=PERSONAS[chat_personas[chat_id]],
        )
        reply_text = response.text or "Hmm, I didn't get a response. Try again!"

        chat_histories[chat_id].append(f"User: {user_text}")
        chat_histories[chat_id].append(f"Assistant: {reply_text}")
        if len(chat_histories[chat_id]) > 20:
            chat_histories[chat_id] = chat_histories[chat_id][-20:]

        send_long_message(chat_id, reply_text, message.message_id)
    except Exception as e:
        bot.reply_to(message, f"⚠️ Error: {e}")


@app.route("/")
def health():
    return "AI Chat Bot is running!"


if __name__ == "__main__":
    threading.Thread(target=bot.infinity_polling, daemon=True).start()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
