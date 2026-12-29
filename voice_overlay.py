import glob
import os
import re
import threading
import time
import tkinter as tk
from tkinter import messagebox, simpledialog
import paho.mqtt.client as mqtt

try:
  import numpy as np
  import sounddevice as sd
except ImportError:
  root = tk.Tk()
  root.withdraw()
  messagebox.showerror(
      "Ошибка",
      "Установи библиотеки звука!\nВведи в cmd: pip install sounddevice numpy",
  )
  raise SystemExit

BROKER = "broker.emqx.io"
PORT = 1883
SAMPLE_RATE = 16000  # 16 кГц — чёткий голос как в рации с минимальным трафиком
BLOCK_SIZE = 1600  # Кусочки по 0.1 секунды (100 мс)

class RobloxVoiceOverlay:

  def __init__(self):
    self.root = tk.Tk()
    self.root.title("Roblox Voice Overlay")

    nick = simpledialog.askstring(
        "Roblox Voice Overlay",
        "Введи свой ник для голосового чата:",
        initialvalue=self.detect_roblox_nick(),
        parent=self.root,
    )
    if not nick:
      self.root.destroy()
      return
    self.nickname = nick.strip()

    # Компактное полупрозрачное мини-окошко под текстовым чатом
    self.root.geometry("290x125+20+320")
    self.root.overrideredirect(True)
    self.root.attributes("-topmost", True)
    self.root.attributes("-alpha", 0.86)
    self.root.configure(bg="#111111")

    self.current_job_id = None
    self.topic = None
    self.mic_on = False
    self.last_speaker_time = 0

    # Верхняя панель для перетаскивания
    self.top_bar = tk.Frame(self.root, bg="#1f1f1f", height=24)
    self.top_bar.pack(fill=tk.X)
    self.top_bar.bind("<Button-1>", self.start_move)
    self.top_bar.bind("<B1-Motion>", self.do_move)

    self.title_lbl = tk.Label(
        self.top_bar,
        text="🎙️ Войс: Ожидание плейса...",
        bg="#1f1f1f",
        fg="#00ff88",
        font=("Segoe UI", 8, "bold"),
    )
    self.title_lbl.pack(side=tk.LEFT, padx=6)

    self.close_btn = tk.Button(
        self.top_bar,
        text="✕",
        bg="#1f1f1f",
        fg="#ff5555",
        bd=0,
        font=("Segoe UI", 9, "bold"),
        command=self.on_close,
    )
    self.close_btn.pack(side=tk.RIGHT, padx=6)

    # Главная кнопка микрофона
    self.mic_btn = tk.Button(
        self.root,
        text="🎤 Микрофон: ВЫКЛ (Нажми)",
        bg="#2b2b2b",
        fg="#ffffff",
        activebackground="#3a3a3a",
        activeforeground="#ffffff",
        bd=0,
        font=("Segoe UI", 10, "bold"),
        command=self.toggle_mic,
    )
    self.mic_btn.pack(fill=tk.X, padx=10, pady=(10, 6), ipady=6)

    # Индикатор, кто говорит сейчас
    self.speaker_lbl = tk.Label(
        self.root,
        text="🔇 Эфир свободен",
        bg="#111111",
        fg="#888888",
        font=("Segoe UI", 9),
    )
    self.speaker_lbl.pack(pady=(0, 6))

    try:
      self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:
      self.client = mqtt.Client()

    self.client.on_message = self.on_message

    # Аудиопоток для воспроизведения голосов друзей
    self.out_stream = sd.RawOutputStream(
        samplerate=SAMPLE_RATE, channels=1, dtype="int16"
    )
    self.out_stream.start()

    threading.Thread(target=self.connect_mqtt, daemon=True).start()
    threading.Thread(target=self.watch_roblox_logs, daemon=True).start()
    threading.Thread(target=self.mic_loop, daemon=True).start()
    threading.Thread(target=self.reset_speaker_ui, daemon=True).start()

  def detect_roblox_nick(self):
    try:
      logs_dir = os.path.join(os.getenv("LOCALAPPDATA"), "Roblox", "logs")
      log_files = glob.glob(os.path.join(logs_dir, "*.log"))
      if log_files:
        latest_log = max(log_files, key=os.path.getmtime)
        with open(latest_log, "r", encoding="utf-8", errors="ignore") as f:
          text = f.read()
          m = re.search(r'"userName":"([^"]+)"', text)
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

  def toggle_mic(self):
    if not self.topic:
      self.speaker_lbl.config(
          text="⚠️ Сначала зайди на сервер Roblox!", fg="#ffaa00"
      )
      return
    self.mic_on = not self.mic_on
    if self.mic_on:
      self.mic_btn.config(
          text="🎙️ В ЭФИРЕ (Нажми, чтобы выкл)", bg="#00aa55", fg="#ffffff"
      )
    else:
      self.mic_btn.config(
          text="🎤 Микрофон: ВЫКЛ (Нажми)", bg="#2b2b2b", fg="#ffffff"
      )

  def connect_mqtt(self):
    try:
      self.client.connect(BROKER, PORT, 60)
      self.client.loop_forever()
    except Exception as e:
      self.root.after(
          0,
          self.speaker_lbl.config,
          {"text": f"Ошибка сети: {e}", "fg": "#ff5555"},
      )

  def on_message(self, client, userdata, msg):
    # Формат пакета: b"NICKNAME|" + сырые байты звука int16
    raw = msg.payload
    sep = raw.find(b"|")
    if sep == -1:
      return
    sender = raw[:sep].decode("utf-8", errors="ignore")
    if sender == self.nickname:
      return  # Свой голос себе не проигрываем, чтобы не было эха!

    audio_bytes = raw[sep + 1 :]
    try:
      self.out_stream.write(audio_bytes)
      self.last_speaker_time = time.time()
      self.root.after(
          0,
          self.speaker_lbl.config,
          {"text": f"🔊 Говорит: {sender}", "fg": "#00ff88"},
      )
    except Exception:
      pass

  def mic_loop(self):
    # Захват звука с микрофона по умолчанию
    with sd.RawInputStream(
        samplerate=SAMPLE_RATE,
        blocksize=BLOCK_SIZE,
        channels=1,
        dtype="int16",
    ) as in_stream:
      prefix = f"{self.nickname}|".encode("utf-8")
      while True:
        data, _ = in_stream.read(BLOCK_SIZE)
        if self.mic_on and self.topic:
          # Простой шумоподавитель: не шлём полную тишину, чтобы экономить трафик
          samples = np.frombuffer(data, dtype=np.int16)
          if np.max(np.abs(samples)) > 250:
            self.client.publish(self.topic, prefix + bytes(data))
        else:
          time.sleep(0.05)

  def reset_speaker_ui(self):
    while True:
      if (
          self.last_speaker_time > 0
          and (time.time() - self.last_speaker_time) > 0.6
      ):
        self.last_speaker_time = 0
        self.root.after(
            0,
            self.speaker_lbl.config,
            {"text": "🔇 Эфир свободен", "fg": "#888888"},
        )
      time.sleep(0.2)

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
        content = f.read()
        matches = re.findall(r"Joining game '([a-f0-9\-]+)'", content)
        if matches:
          return matches[-1]
    except Exception:
      pass
    return None

  def watch_roblox_logs(self):
    while True:
      job_id = self.get_latest_roblox_server()
      if job_id and job_id != self.current_job_id:
        if self.topic:
          self.client.unsubscribe(self.topic)
        self.current_job_id = job_id
        self.topic = f"verity_rbx_voice/{job_id}"
        self.client.subscribe(self.topic)
        self.root.after(
            0,
            self.title_lbl.config,
            {"text": f"🎙️ Войс-сервер: {job_id[:8]}..."},
        )
      time.sleep(2)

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
  app = RobloxVoiceOverlay()
  if hasattr(app, "nickname"):
    app.run()
