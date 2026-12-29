import glob
import hashlib
import json
import os
import re
import threading
import time
import tkinter as tk
from tkinter import messagebox, simpledialog
import winsound
import paho.mqtt.client as mqtt

try:
  import numpy as np
  import sounddevice as sd
except ImportError:
  root = tk.Tk()
  root.withdraw()
  messagebox.showerror(
      "Ошибка", "Введи в cmd: pip install sounddevice numpy paho-mqtt"
  )
  raise SystemExit

BROKER = "broker.emqx.io"
PORT = 1883
SAMPLE_RATE = 16000
BLOCK_SIZE = 1600
FRIENDS_FILE = "verity_friends.json"

NICK_COLORS = [
    "#00ff88",
    "#00d4ff",
    "#ff6b81",
    "#ffd32a",
    "#a55eea",
    "#ff9f43",
    "#1dd1a1",
]


class VeritySocialHub:

  def __init__(self):
    self.root = tk.Tk()
    self.root.title("Verity Social Hub v4.0")

    nick = simpledialog.askstring(
        "Verity Social Hub v4.0",
        "Введи свой уникальный ник:",
        initialvalue=self.detect_roblox_nick(),
        parent=self.root,
    )
    if not nick:
      self.root.destroy()
      return
    self.nickname = nick.strip()

    self.root.geometry("430x410+20+45")
    self.root.overrideredirect(True)
    self.root.attributes("-topmost", True)
    self.root.attributes("-alpha", 0.90)
    self.root.configure(bg="#0d1117")

    self.mode = "server"
    self.current_job_id = None
    self.active_room_id = None

    self.chat_topic = None
    self.voice_topic = None
    self.personal_inbox = f"verity_hub_v4/inbox/{self.nickname.lower()}"
    self.presence_topic = "verity_hub_v4/global_presence"

    self.mic_on = False
    self.deafen_on = False
    self.in_call = True
    self.call_start_time = time.time()
    self.last_speaker_time = 0
    self.is_mini = False

    self.friends = self.load_friends()
    self.online_friends = {}

    self.build_ui()

    try:
      self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:
      self.client = mqtt.Client()

    self.client.on_message = self.on_message

    self.out_stream = sd.RawOutputStream(
        samplerate=SAMPLE_RATE, channels=1, dtype="int16"
    )
    self.out_stream.start()

    threading.Thread(target=self.connect_mqtt, daemon=True).start()
    threading.Thread(target=self.watch_roblox_logs, daemon=True).start()
    threading.Thread(target=self.mic_loop, daemon=True).start()
    threading.Thread(target=self.presence_loop, daemon=True).start()
    threading.Thread(target=self.ui_updater_loop, daemon=True).start()

  def load_friends(self):
    if os.path.exists(FRIENDS_FILE):
      try:
        with open(FRIENDS_FILE, "r", encoding="utf-8") as f:
          return json.load(f)
      except Exception:
        pass
    return []

  def save_friends(self):
    try:
      with open(FRIENDS_FILE, "w", encoding="utf-8") as f:
        json.dump(self.friends, f, ensure_ascii=False, indent=2)
    except Exception:
      pass
  def build_ui(self):
    # 1. Шапка окна
    self.top_bar = tk.Frame(self.root, bg="#161b22", height=28)
    self.top_bar.pack(fill=tk.X)
    self.top_bar.bind("<Button-1>", self.start_move)
    self.top_bar.bind("<B1-Motion>", self.do_move)

    self.status_lbl = tk.Label(
        self.top_bar,
        text=f"⚡ {self.nickname} | Поиск сервера...",
        bg="#161b22",
        fg="#00ff88",
        font=("Segoe UI", 8, "bold"),
    )
    self.status_lbl.pack(side=tk.LEFT, padx=8)
    self.status_lbl.bind("<Button-1>", self.start_move)
    self.status_lbl.bind("<B1-Motion>", self.do_move)

    tk.Button(
        self.top_bar,
        text="✕",
        bg="#161b22",
        fg="#ff5555",
        bd=0,
        font=("Segoe UI", 9, "bold"),
        command=self.on_close,
    ).pack(side=tk.RIGHT, padx=6)

    self.mini_btn = tk.Button(
        self.top_bar,
        text="🗕 Мини",
        bg="#21262d",
        fg="#c9d1d9",
        bd=0,
        font=("Segoe UI", 8),
        command=self.toggle_mini_mode,
    )
    self.mini_btn.pack(side=tk.RIGHT, padx=4, pady=3)

    self.alpha_scale = tk.Scale(
        self.top_bar,
        from_=40,
        to=100,
        orient=tk.HORIZONTAL,
        showvalue=False,
        bg="#161b22",
        fg="#00ff88",
        troughcolor="#21262d",
        highlightthickness=0,
        bd=0,
        length=50,
        command=lambda v: self.root.attributes("-alpha", int(v) / 100.0),
    )
    self.alpha_scale.set(90)
    self.alpha_scale.pack(side=tk.RIGHT, padx=4)

    # 2. Панель звонка
    self.call_card = tk.Frame(
        self.root,
        bg="#161b22",
        highlightbackground="#30363d",
        highlightthickness=1,
    )
    self.call_card.pack(fill=tk.X, padx=8, pady=(6, 4))

    info_row = tk.Frame(self.call_card, bg="#161b22")
    info_row.pack(fill=tk.X, padx=8, pady=(5, 2))

    self.call_title = tk.Label(
        info_row,
        text="🎮 Канал: Сервер Roblox",
        bg="#161b22",
        fg="#ffffff",
        font=("Segoe UI", 9, "bold"),
    )
    self.call_title.pack(side=tk.LEFT)

    self.timer_lbl = tk.Label(
        info_row,
        text="00:00",
        bg="#161b22",
        fg="#00ff88",
        font=("Consolas", 9, "bold"),
    )
    self.timer_lbl.pack(side=tk.RIGHT)

    self.speaker_lbl = tk.Label(
        self.call_card,
        text="🔇 Эфир свободен",
        bg="#161b22",
        fg="#8b949e",
        font=("Segoe UI", 8),
    )
    self.speaker_lbl.pack(anchor="w", padx=8, pady=(0, 5))

    btn_row = tk.Frame(self.call_card, bg="#161b22")
    btn_row.pack(fill=tk.X, padx=8, pady=(0, 6))

    self.mic_btn = tk.Button(
        btn_row,
        text="🎤 Микро: ВЫКЛ",
        bg="#21262d",
        fg="#ffffff",
        bd=0,
        font=("Segoe UI", 8, "bold"),
        command=self.toggle_mic,
    )
    self.mic_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4), ipady=4)

    self.deafen_btn = tk.Button(
        btn_row,
        text="🎧 Звук: ВКЛ",
        bg="#21262d",
        fg="#00ff88",
        bd=0,
        font=("Segoe UI", 8, "bold"),
        command=self.toggle_deafen,
    )
    self.deafen_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4, ipady=4)

    self.call_btn = tk.Button(
        btn_row,
        text="📵 Выйти",
        bg="#da3633",
        fg="#ffffff",
        bd=0,
        font=("Segoe UI", 8, "bold"),
        command=self.toggle_call,
    )
    self.call_btn.pack(side=tk.RIGHT, padx=(4, 0), ipadx=6, ipady=4)

    # 3. Вкладки
    self.main_body = tk.Frame(self.root, bg="#0d1117")
    self.main_body.pack(fill=tk.BOTH, expand=True)

    tabs_bar = tk.Frame(self.main_body, bg="#0d1117")
    tabs_bar.pack(fill=tk.X, padx=8, pady=(2, 4))

    self.tab_chat_btn = tk.Button(
        tabs_bar,
        text="💬 Чат",
        bg="#238636",
        fg="#ffffff",
        bd=0,
        font=("Segoe UI", 8, "bold"),
        command=lambda: self.switch_tab("chat"),
    )
    self.tab_chat_btn.pack(
        side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3), ipady=3
    )

    self.tab_friends_btn = tk.Button(
        tabs_bar,
        text="👥 Друзья",
        bg="#21262d",
        fg="#c9d1d9",
        bd=0,
        font=("Segoe UI", 8, "bold"),
        command=lambda: self.switch_tab("friends"),
    )
    self.tab_friends_btn.pack(
        side=tk.LEFT, fill=tk.X, expand=True, padx=3, ipady=3
    )

    self.tab_rooms_btn = tk.Button(
        tabs_bar,
        text="🔒 Комнаты",
        bg="#21262d",
        fg="#c9d1d9",
        bd=0,
        font=("Segoe UI", 8, "bold"),
        command=lambda: self.switch_tab("rooms"),
    )
    self.tab_rooms_btn.pack(
        side=tk.LEFT, fill=tk.X, expand=True, padx=(3, 0), ipady=3
    )

    # Экран 1: Чат
    self.page_chat = tk.Frame(self.main_body, bg="#0d1117")
    self.page_chat.pack(fill=tk.BOTH, expand=True)

    input_frame = tk.Frame(self.page_chat, bg="#161b22", height=34)
    input_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=(4, 8))

    self.entry = tk.Entry(
        input_frame,
        bg="#21262d",
        fg="#ffffff",
        insertbackground="#00ff88",
        font=("Segoe UI", 10),
        bd=0,
    )
    self.entry.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(8, 4), ipady=4)
    self.entry.bind("<Return>", self.send_message)
    self.entry.bind("<Button-1>", self.force_focus)

    tk.Button(
        input_frame,
        text="➤",
        bg="#238636",
        fg="#ffffff",
        bd=0,
        font=("Segoe UI", 10, "bold"),
        width=3,
        command=self.send_message,
    ).pack(side=tk.RIGHT, fill=tk.Y)

    self.chat_box = tk.Text(
        self.page_chat,
        bg="#0d1117",
        fg="#c9d1d9",
        font=("Segoe UI", 9),
        bd=0,
        state=tk.DISABLED,
        wrap=tk.WORD,
    )
    self.chat_box.pack(fill=tk.BOTH, expand=True, padx=8, pady=2)
    self.chat_box.tag_config(
        "sys", foreground="#58a6ff", font=("Segoe UI", 8, "italic")
    )
    self.chat_box.tag_config("time", foreground="#6e7681", font=("Segoe UI", 8))
    for i, col in enumerate(NICK_COLORS):
      self.chat_box.tag_config(
          f"nick_{i}", foreground=col, font=("Segoe UI", 9, "bold")
      )

    # Экран 2: Друзья
    self.page_friends = tk.Frame(self.main_body, bg="#0d1117")

    add_row = tk.Frame(self.page_friends, bg="#161b22")
    add_row.pack(fill=tk.X, padx=8, pady=(2, 6))

    self.friend_entry = tk.Entry(
        add_row,
        bg="#21262d",
        fg="#ffffff",
        insertbackground="#00ff88",
        font=("Segoe UI", 9),
        bd=0,
    )
    self.friend_entry.pack(
        side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(6, 4), ipady=4
    )
    self.friend_entry.bind("<Button-1>", self.force_focus_friend)

    tk.Button(
        add_row,
        text="➕ Добавить друга",
        bg="#238636",
        fg="#ffffff",
        bd=0,
        font=("Segoe UI", 8, "bold"),
        padx=8,
        command=self.add_friend,
    ).pack(side=tk.RIGHT, fill=tk.Y)

    self.friends_list_frame = tk.Frame(self.page_friends, bg="#0d1117")
    self.friends_list_frame.pack(fill=tk.BOTH, expand=True, padx=8)
    self.refresh_friends_ui()

    # Экран 3: Приватные комнаты
    self.page_rooms = tk.Frame(self.main_body, bg="#0d1117")

    tk.Label(
        self.page_rooms,
        text="Создай или введи код приватной комнаты для созвона:",
        bg="#0d1117",
        fg="#8b949e",
        font=("Segoe UI", 8),
    ).pack(anchor="w", padx=10, pady=(4, 4))

    room_row = tk.Frame(self.page_rooms, bg="#161b22")
    room_row.pack(fill=tk.X, padx=8, pady=4)

    self.room_entry = tk.Entry(
        room_row,
        bg="#21262d",
        fg="#ffffff",
        insertbackground="#00ff88",
        font=("Segoe UI", 10),
        bd=0,
    )
    self.room_entry.pack(
        side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(8, 4), ipady=5
    )
    self.room_entry.bind("<Button-1>", self.force_focus_room)

    tk.Button(
        room_row,
        text="🚀 Войти в комнату",
        bg="#1f6feb",
        fg="#ffffff",
        bd=0,
        font=("Segoe UI", 8, "bold"),
        padx=10,
        command=self.join_custom_room,
    ).pack(side=tk.RIGHT, fill=tk.Y)

    tk.Button(
        self.page_rooms,
        text="🎮 Вернуться в общий канал сервера Roblox",
        bg="#21262d",
        fg="#00ff88",
        bd=0,
        font=("Segoe UI", 9, "bold"),
        command=self.switch_back_to_server,
    ).pack(fill=tk.X, padx=8, pady=10, ipady=6)

    self.add_system_msg(
        f"Привет, {self.nickname}! Доступны: Сервер Roblox, Друзья и Комнаты."
    )
  def switch_tab(self, tab):
    self.page_chat.pack_forget()
    self.page_friends.pack_forget()
    self.page_rooms.pack_forget()

    self.tab_chat_btn.config(bg="#21262d", fg="#c9d1d9")
    self.tab_friends_btn.config(bg="#21262d", fg="#c9d1d9")
    self.tab_rooms_btn.config(bg="#21262d", fg="#c9d1d9")

    if tab == "chat":
      self.page_chat.pack(fill=tk.BOTH, expand=True)
      self.tab_chat_btn.config(bg="#238636", fg="#ffffff")
    elif tab == "friends":
      self.refresh_friends_ui()
      self.page_friends.pack(fill=tk.BOTH, expand=True)
      self.tab_friends_btn.config(bg="#238636", fg="#ffffff")
    elif tab == "rooms":
      self.page_rooms.pack(fill=tk.BOTH, expand=True)
      self.tab_rooms_btn.config(bg="#1f6feb", fg="#ffffff")

  def add_friend(self):
    name = self.friend_entry.get().strip()
    if not name or name.lower() == self.nickname.lower():
      return
    if name not in self.friends:
      self.friends.append(name)
      self.save_friends()
    self.friend_entry.delete(0, tk.END)
    self.refresh_friends_ui()

  def remove_friend(self, name):
    if name in self.friends:
      self.friends.remove(name)
      self.save_friends()
      self.refresh_friends_ui()

  def refresh_friends_ui(self):
    for w in self.friends_list_frame.winfo_children():
      w.destroy()

    if not self.friends:
      tk.Label(
          self.friends_list_frame,
          text="Список друзей пуст. Введи ник друга сверху!",
          bg="#0d1117",
          fg="#6e7681",
          font=("Segoe UI", 8),
      ).pack(pady=15)
      return

    now = time.time()
    for friend in self.friends:
      row = tk.Frame(self.friends_list_frame, bg="#161b22", pady=4, padx=6)
      row.pack(fill=tk.X, pady=2)

      is_online = (now - self.online_friends.get(friend.lower(), 0)) < 12
      dot = "🟢" if is_online else "⚫"
      fg_col = "#00ff88" if is_online else "#8b949e"

      tk.Label(
          row,
          text=f"{dot} {friend}",
          bg="#161b22",
          fg=fg_col,
          font=("Segoe UI", 9, "bold"),
      ).pack(side=tk.LEFT)

      tk.Button(
          row,
          text="✕",
          bg="#161b22",
          fg="#ff5555",
          bd=0,
          font=("Segoe UI", 8),
          command=lambda f=friend: self.remove_friend(f),
      ).pack(side=tk.RIGHT, padx=(4, 0))

      tk.Button(
          row,
          text="📞 Позвонить",
          bg="#238636",
          fg="#ffffff",
          bd=0,
          font=("Segoe UI", 8, "bold"),
          padx=8,
          command=lambda f=friend: self.call_friend(f),
      ).pack(side=tk.RIGHT)
  def call_friend(self, friend_name):
    pair = sorted([self.nickname.lower(), friend_name.lower()])
    call_room = f"call_{pair[0]}_{pair[1]}"
    self.connect_to_channel(
        call_room, f"📞 Звонок с {friend_name}", is_room=True
    )
    self.switch_tab("chat")
    self.add_system_msg(f"Звоним пользователю {friend_name}...")

    target_inbox = f"verity_hub_v4/inbox/{friend_name.lower()}"
    self.client.publish(target_inbox, f"RING|{self.nickname}|{call_room}")

  def handle_incoming_call(self, caller, call_room):
    threading.Thread(
        target=lambda: winsound.Beep(1000, 250), daemon=True
    ).start()
    ans = messagebox.askyesno(
        "📞 Входящий звонок!",
        f"Игрок {caller} вызывает тебя на голосовой звонок!\nПринять вызов?",
        parent=self.root,
    )
    if ans:
      self.connect_to_channel(call_room, f"📞 Звонок с {caller}", is_room=True)
      self.switch_tab("chat")
      self.in_call = True
      self.mic_on = True
      self.mic_btn.config(text="🎙️ В ЭФИРЕ", bg="#238636")
      self.client.publish(
          self.chat_topic, f"SYS|{self.nickname} принял звонок! 📞"
      )

  def join_custom_room(self):
    code = self.room_entry.get().strip()
    if not code:
      return
    self.connect_to_channel(
        f"room_{code}", f"🔒 Комната: {code}", is_room=True
    )
    self.switch_tab("chat")

  def switch_back_to_server(self):
    self.mode = "server"
    self.current_job_id = None
    self.switch_tab("chat")
    self.add_system_msg("Возвращаемся в общий канал сервера Roblox...")

  def connect_to_channel(self, channel_id, display_title, is_room=False):
    if self.chat_topic:
      self.client.unsubscribe(self.chat_topic)
    if self.voice_topic:
      self.client.unsubscribe(self.voice_topic)

    self.mode = "room" if is_room else "server"
    self.active_room_id = channel_id
    self.chat_topic = f"verity_hub_v4/chat/{channel_id}"
    self.voice_topic = f"verity_hub_v4/voice/{channel_id}"

    self.client.subscribe(self.chat_topic)
    self.client.subscribe(self.voice_topic)
    self.call_start_time = time.time()

    self.call_title.config(text=display_title, fg="#00ff88")
    self.add_system_msg(f"Вы вошли в канал: {display_title}")

  def connect_mqtt(self):
    try:
      self.client.connect(BROKER, PORT, 60)
      self.client.subscribe(self.personal_inbox)
      self.client.subscribe(self.presence_topic)
      self.client.loop_forever()
    except Exception as e:
      self.root.after(0, self.add_system_msg, f"Ошибка сети: {e}")
  def on_message(self, client, userdata, msg):
    topic = msg.topic
    if topic == self.personal_inbox:
      raw = msg.payload.decode("utf-8", errors="ignore")
      if raw.startswith("RING|"):
        _, caller, call_room = raw.split("|", 2)
        self.root.after(0, self.handle_incoming_call, caller, call_room)

    elif topic == self.presence_topic:
      user = msg.payload.decode("utf-8", errors="ignore").strip().lower()
      if user:
        self.online_friends[user] = time.time()

    elif topic == self.chat_topic:
      raw = msg.payload.decode("utf-8", errors="ignore")
      if raw.startswith("SYS|"):
        self.root.after(0, self.add_system_msg, raw[4:])
        return
      sep = raw.find("|")
      if sep != -1:
        sender, text = raw[:sep], raw[sep + 1 :]
        if sender != self.nickname:
          self.root.after(0, self.add_chat_msg, sender, text)
          threading.Thread(
              target=lambda: winsound.Beep(850, 50), daemon=True
          ).start()

    elif (
        topic == self.voice_topic and self.in_call and not self.deafen_on
    ):
      raw = msg.payload
      sep = raw.find(b"|")
      if sep != -1:
        sender = raw[:sep].decode("utf-8", errors="ignore")
        if sender != self.nickname:
          try:
            self.out_stream.write(raw[sep + 1 :])
            self.last_speaker_time = time.time()
            self.root.after(
                0,
                self.speaker_lbl.config,
                {"text": f"🔊 Говорит: {sender}", "fg": "#00ff88"},
            )
          except Exception:
            pass

  def presence_loop(self):
    while True:
      try:
        self.client.publish(self.presence_topic, self.nickname)
      except Exception:
        pass
      time.sleep(4)

  def get_latest_roblox_server(self):
    local_app = os.getenv("LOCALAPPDATA")
    if not local_app:
      return None
    logs_dir = os.path.join(local_app, "Roblox", "logs")
    log_files = glob.glob(os.path.join(logs_dir, "*.log"))
    if not log_files:
      return None
    latest_log = max(log_files, key=os.path.getmtime)
    try:
      with open(latest_log, "r", encoding="utf-8", errors="ignore") as f:
        matches = re.findall(r"Joining game '([a-f0-9-]+)'", f.read())
        if matches:
          return matches[-1]
    except Exception:
      pass
    return None

  def watch_roblox_logs(self):
    while True:
      if self.mode == "server":
        job_id = self.get_latest_roblox_server()
        if job_id and job_id != self.current_job_id:
          self.current_job_id = job_id
          self.root.after(
              0,
              self.status_lbl.config,
              {"text": f"⚡ {self.nickname} | Сервер: {job_id[:8]}..."},
          )
          self.root.after(
              0,
              self.connect_to_channel,
              job_id,
              f"🎮 Сервер Roblox ({job_id[:8]}...)",
              False,
          )
      time.sleep(2)
  def mic_loop(self):
    with sd.RawInputStream(
        samplerate=SAMPLE_RATE,
        blocksize=BLOCK_SIZE,
        channels=1,
        dtype="int16",
    ) as in_stream:
      prefix = f"{self.nickname}|".encode("utf-8")
      while True:
        data, _ = in_stream.read(BLOCK_SIZE)
        if self.mic_on and self.in_call and self.voice_topic:
          samples = np.frombuffer(data, dtype=np.int16)
          if np.max(np.abs(samples)) > 250:
            self.client.publish(self.voice_topic, prefix + bytes(data))
        else:
          time.sleep(0.05)

  def ui_updater_loop(self):
    while True:
      if self.in_call and self.call_start_time:
        elapsed = int(time.time() - self.call_start_time)
        mins, secs = divmod(elapsed, 60)
        self.root.after(
            0, self.timer_lbl.config, {"text": f"{mins:02d}:{secs:02d}"}
        )
      if (
          self.last_speaker_time > 0
          and (time.time() - self.last_speaker_time) > 0.6
      ):
        self.last_speaker_time = 0
        self.root.after(
            0,
            self.speaker_lbl.config,
            {"text": "🔇 Эфир свободен", "fg": "#8b949e"},
        )
      time.sleep(0.3)

  def get_nick_tag(self, name):
    idx = int(hashlib.md5(name.encode("utf-8")).hexdigest(), 16) % len(
        NICK_COLORS
    )
    return f"nick_{idx}"

  def add_system_msg(self, text):
    self.chat_box.config(state=tk.NORMAL)
    self.chat_box.insert(tk.END, f"✦ {text}\n", "sys")
    self.chat_box.see(tk.END)
    self.chat_box.config(state=tk.DISABLED)

  def add_chat_msg(self, sender, text):
    now = time.strftime("%H:%M")
    tag = self.get_nick_tag(sender)
    self.chat_box.config(state=tk.NORMAL)
    self.chat_box.insert(tk.END, f"[{now}] ", "time")
    self.chat_box.insert(tk.END, f"{sender}: ", tag)
    self.chat_box.insert(tk.END, f"{text}\n")
    self.chat_box.see(tk.END)
    self.chat_box.config(state=tk.DISABLED)

  def send_message(self, event=None):
    text = self.entry.get().strip()
    if not text or not self.chat_topic:
      return
    self.entry.delete(0, tk.END)
    self.add_chat_msg(self.nickname, text)
    self.client.publish(self.chat_topic, f"{self.nickname}|{text}")

  def toggle_mini_mode(self):
    self.is_mini = not self.is_mini
    x, y = self.root.winfo_x(), self.root.winfo_y()
    if self.is_mini:
      self.main_body.pack_forget()
      self.root.geometry(f"315x105+{x}+{y}")
      self.mini_btn.config(text="🗖 Открыть")
    else:
      self.main_body.pack(fill=tk.BOTH, expand=True)
      self.root.geometry(f"430x410+{x}+{y}")
      self.mini_btn.config(text="🗕 Мини")

  def toggle_mic(self):
    if not self.in_call:
      return
    self.mic_on = not self.mic_on
    self.mic_btn.config(
        text="🎙️ В ЭФИРЕ" if self.mic_on else "🎤 Микро: ВЫКЛ",
        bg="#238636" if self.mic_on else "#21262d",
    )

  def toggle_deafen(self):
    self.deafen_on = not self.deafen_on
    self.deafen_btn.config(
        text="🔇 Звук: ВЫКЛ" if self.deafen_on else "🎧 Звук: ВКЛ",
        bg="#da3633" if self.deafen_on else "#21262d",
        fg="#ffffff" if self.deafen_on else "#00ff88",
    )

  def toggle_call(self):
    self.in_call = not self.in_call
    if self.in_call:
      self.call_start_time = time.time()
      self.call_btn.config(text="📵 Выйти", bg="#da3633")
      self.add_system_msg("Ты подключился к голосовому каналу!")
    else:
      self.mic_on = False
      self.mic_btn.config(text="🎤 Микро: ВЫКЛ", bg="#21262d")
      self.call_btn.config(text="📞 Войти", bg="#238636")
      self.timer_lbl.config(text="--:--")
      self.add_system_msg("Ты вышел из звонка (текстовый чат активен).")

  def force_focus(self, event=None):
    self.root.focus_force()
    self.entry.focus_set()

  def force_focus_friend(self, event=None):
    self.root.focus_force()
    self.friend_entry.focus_set()

  def force_focus_room(self, event=None):
    self.root.focus_force()
    self.room_entry.focus_set()

  def detect_roblox_nick(self):
    try:
      logs_dir = os.path.join(os.getenv("LOCALAPPDATA"), "Roblox", "logs")
      log_files = glob.glob(os.path.join(logs_dir, "*.log"))
      if log_files:
        latest_log = max(log_files, key=os.path.getmtime)
        with open(latest_log, "r", encoding="utf-8", errors="ignore") as f:
          m = re.search(r'"userName":"([^"]+)"', f.read())
          if m:
            return m.group(1)
    except Exception:
      pass
    return ""

  def start_move(self, event):
    self.x = event.x
    self.y = event.y

  def do_move(self, event):
    dx = event.x - self.x
    dy = event.y - self.y
    self.root.geometry(f"+{self.root.winfo_x() + dx}+{self.root.winfo_y() + dy}")

  def on_close(self):
    try:
      self.out_stream.stop()
      self.out_stream.close()
    except Exception:
      pass
    self.root.destroy()

  def run(self):
    self.root.mainloop()

if __name__ == "__main__":
  app = VeritySocialHub()
  if hasattr(app, "nickname"):
    app.run()
