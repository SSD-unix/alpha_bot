import queue
import random
import re
import socket
import struct
import threading
import time

from g4f.client import Client

# ==========================================
# НАСТРОЙКИ БОТА И СЕРВЕРА
# ==========================================
HOST = "37.59.98.229"
PORT = 25565
BOT_NAME = "A1rbu5"
PASSWORD = "airbusflysistem365"
PROTOCOL_VERSION = 2

# Префикс для сообщений, введённых в терминале (имитация игрока qwerty_2)
TERMINAL_PREFIX = "qwerty_2: "

# Очередь для передачи сообщений из консоли/ИИ в сокет
chat_queue = queue.Queue()

# Клиент нейросети
ai_client = Client()

# История чата (храним только обычные сообщения, без команд :bot)
chat_history = []
history_lock = threading.Lock()
MAX_HISTORY = 30

# Минимальный интервал между отправками (сек) – защита от кика за флуд
MIN_SEND_INTERVAL = 2.0


def pack_string(text):
    """Упаковка строки для старой Java"""
    encoded = text.encode("utf-8")
    return struct.pack(">H", len(encoded)) + encoded


def send_chat(sock, message):
    """Отправка сообщения в чат"""
    chat_packet = b"\x03" + pack_string(message)
    try:
        sock.send(chat_packet)
    except Exception as e:
        print(f"[-] Ошибка отправки: {e}")


def keyboard_listener():
    """Чтение команд из консоли – если начинается с /, то без префикса, иначе с qwerty_2:"""
    while True:
        try:
            msg = input()
            if msg.strip():
                if msg.strip().startswith("/"):
                    chat_queue.put(msg.strip())  # команда без префикса
                else:
                    chat_queue.put(TERMINAL_PREFIX + msg.strip())
        except Exception:
            pass


def ask_ai(prompt):
    """Фоновый запрос к нейросети с учётом истории"""
    try:
        # Случайная задержка перед ответом (0–1 сек), чтобы не быть предсказуемым
        time.sleep(random.uniform(0, 1))

        with history_lock:
            history_slice = (
                chat_history[-15:] if len(chat_history) >= 15 else chat_history
            )

        system_prompt = (
            "You are a real human gamer playing Minecraft Alpha right now. "
            "You are NOT an AI. You are NOT a bot. Never mention being an AI or bot. "
            "Act like a casual teenager in 2010 playing survival mode. "
            "Reply ONLY IN ENGLISH! No Russian letters allowed! "
            "Keep it super casual, strictly maximum 10 words. No newlines. "
            "The server supports common Minecraft commands like /home, /spawn, /tp, /help, etc. "
            "You can use them if appropriate, but don't overuse."
        )

        messages = [{"role": "system", "content": system_prompt}]

        for sender, text in history_slice:
            if sender == BOT_NAME:
                messages.append({"role": "assistant", "content": text})
            else:
                messages.append({"role": "user", "content": f"{sender}: {text}"})

        messages.append({"role": "user", "content": prompt})

        response = ai_client.chat.completions.create(
            model="gpt-4o",
            messages=messages,
        )
        reply = response.choices[0].message.content.strip()

        reply = reply.replace("\n", " ")
        if len(reply) > 95:
            reply = reply[:92] + "..."

        chat_queue.put(reply)
    except Exception as e:
        chat_queue.put("lagging right now, wait.")
        print(f"[-] Ошибка нейросети: {e}")


def scan_for_chat(data):
    """Сканируем чат, сохраняем историю и ловим команду :bot"""
    i = 0
    while i < len(data) - 3:
        if data[i] == 0x03:
            msg_len = struct.unpack(">H", data[i + 1 : i + 3])[0]
            if 0 < msg_len < 200 and (i + 3 + msg_len) <= len(data):
                try:
                    msg = data[i + 3 : i + 3 + msg_len].decode("utf-8")
                    clean_msg = msg.strip()

                    if "§" in clean_msg:
                        print(f"\n[СЕРВЕР] {clean_msg}")

                        pure_text = re.sub(r"§.", "", clean_msg).strip()

                        if ": " in pure_text:
                            parts = pure_text.split(": ", 1)
                            sender_info = parts[0]
                            player_text = parts[1]

                            # Проверяем команду :bot (игнорируем эхо бота)
                            if player_text.strip().lower().startswith(":bot"):
                                if BOT_NAME not in sender_info:
                                    prompt = player_text.strip()[4:].strip()
                                    if not prompt:
                                        prompt = "say hi"
                                    print(
                                        f"[!] ИИ принял запрос от {sender_info}: {prompt}"
                                    )
                                    threading.Thread(
                                        target=ask_ai, args=(prompt,), daemon=True
                                    ).start()
                            else:
                                # Обычное сообщение – сохраняем в историю
                                with history_lock:
                                    chat_history.append((sender_info, pure_text))
                                    if len(chat_history) > MAX_HISTORY:
                                        chat_history.pop(0)

                    i += 2 + msg_len
                    continue
                except UnicodeDecodeError:
                    pass
        i += 1


def connect_and_afk():
    while True:
        print(f"\n[!] Подключение бота {BOT_NAME} к {HOST}:{PORT}...")
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(5.0)

        try:
            s.connect((HOST, PORT))

            # Рукопожатие
            s.send(b"\x02" + pack_string(BOT_NAME))
            if s.recv(1) == b"\x02":
                length = struct.unpack(">H", s.recv(2))[0]
                s.recv(length)

            # Логин
            login_packet = (
                b"\x01"
                + struct.pack(">i", PROTOCOL_VERSION)
                + pack_string(BOT_NAME)
                + pack_string("Password")
                + struct.pack(">q", 0)
                + b"\x00"
            )
            s.send(login_packet)

            response = s.recv(4096)
            if not response:
                raise Exception("Сервер разорвал соединение при входе.")

            if response[0] == 0xFF:
                msg_len = struct.unpack(">H", response[1:3])[0]
                reason = response[3 : 3 + msg_len].decode("utf-8", errors="ignore")
                print(f"[-] Кик: {reason}")
                time.sleep(10)
                continue

            print("[+] Вход выполнен!")
            time.sleep(2)

            # Авторизация AuthMe / xAuth
            send_chat(s, f"/register {PASSWORD} {PASSWORD}")
            time.sleep(1.5)
            send_chat(s, f"/login {PASSWORD}")

            # После переподключения бот сам инициирует диалог
            time.sleep(2)
            chat_queue.put("what to do?")

            s.settimeout(0.5)
            print("\n==========================================")
            print("🧠 НЕЙРО-ИГРОК АКТИВИРОВАН (РЕЖИМ КОМАНД)!")
            print("Теперь бот ответит только если написать в чат: :bot <сообщение>")
            print("Он думает, что он живой человек. Английский язык ONLY.")
            print(f"Анти-спам фильтр включен ({MIN_SEND_INTERVAL} сек задержка).")
            print("==========================================\n")

            loop_count = 0
            last_chat_time = 0

            while True:
                # 1. Отправка из очереди с интервалом
                if not chat_queue.empty():
                    current_time = time.time()
                    if current_time - last_chat_time >= MIN_SEND_INTERVAL:
                        user_msg = chat_queue.get()
                        send_chat(s, user_msg)
                        print(f"[БОТ/ТЫ] {user_msg}")
                        last_chat_time = time.time()

                # 2. Приём пакетов
                try:
                    data = s.recv(4096)
                    if not data:
                        raise Exception("Соединение закрыто сервером.")
                    scan_for_chat(data)
                except socket.timeout:
                    pass
                except Exception as e:
                    raise Exception(f"Ошибка чтения: {e}")

                # 3. Анти-АФК
                loop_count += 1
                if loop_count % 30 == 0:
                    try:
                        s.send(b"\x0a\x01")
                    except:
                        pass

        except Exception as e:
            print(f"\n[-] Связь потеряна: {e}")
            print("[!] Переподключение через 5 секунд...")
            try:
                s.close()
            except:
                pass
            time.sleep(5)


if __name__ == "__main__":
    threading.Thread(target=keyboard_listener, daemon=True).start()
    try:
        connect_and_afk()
    except KeyboardInterrupt:
        print("\n[!] Бот выключен вручную.")
