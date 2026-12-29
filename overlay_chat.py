import glob
import os
import re
import threading
import time
import tkinter as tk
from tkinter import simpledialog
import paho.mqtt.client as mqtt

BROKER = "broker.emqx.io"
PORT = 1883

class AutoRobloxOverlay:

  def __init__(self):
    self.root = tk.Tk()
    self.root.title("Roblox Auto Chat")

    nick = simpledialog.askstring(
        "Roblox Overlay Chat",
        "Введи свой ник в чате:",
        initialvalue=self.detect_roblox_nick(),
        parent=self.root,
    )
    if not nick:
      self.root.destroy()
      return
    self.nickname = nick.strip()

    self.root.geometry("390x250+20+60")
    self.root.overrideredirect(True)
    self.root.attributes("-topmost", True)
    self.root.attributes("-alpha", 0.85)
    self.root.configure(bg="#111111")

    self.current_job_id = None
    self.topic = None

    # Верхняя панель для перетаскивания
    self.top_bar = tk.Frame(self.root, bg="#1f1f1f", height=24)
    self.top_bar.pack(fill=tk.X)
    self.top_bar.bind("<Button-1>", self.start_move)
    self.top_bar.bind("<B1-Motion>", self.do_move)

    self.title_lbl = tk.Label(
        self.top_bar,
        text="💬 Roblox Чат — Ожидание входа в плейс...",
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
        command=self.root.destroy,
    )
    self.close_btn.pack(side=tk.RIGHT, padx=6)

    # Нижняя панель ввода (закрепляем СНИЗУ первым делом, чтобы её никогда не обрезало!)
    self.input_frame = tk.Frame(self.root, bg="#2b2b2b", height=32)
    self.input_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=6)

    self.entry = tk.Entry(
        self.input_frame,
        bg="#333333",
        fg="#ffffff",
        insertbackground="#00ff88",
        font=("Segoe UI", 10),
        bd=0,
    )
    self.entry.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(6, 4), ipady=4)
    self.entry.bind("<Return>", self.send_message)
    self.entry.bind("<Button-1>", self.force_focus)

    self.send_btn = tk.Button(
        self.input_frame,
        text="➤",
        bg="#00aa55",
        fg="#ffffff",
        bd=0,
        font=("Segoe UI", 10, "bold"),
        width=3,
        command=self.send_message,
    )
    self.send_btn.pack(side=tk.RIGHT, fill=tk.Y)

    # Поле сообщений (занимает всё оставшееся место сверху)
    self.chat_box = tk.Text(
        self.root,
        bg="#111111",
        fg="#ffffff",
        font=("Segoe UI", 10),
        bd=0,
        state=tk.DISABLED,
        wrap=tk.WORD,
    )
    self.chat_box.pack(fill=tk.BOTH, expand=True, padx=6, pady=(4, 0))

    self.add_line(
        f"[Система]: Привет, {self.nickname}! Кликай в серую строку снизу и пиши!"
    )

    try:
      self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:
      self.client = mqtt.Client()

    self.client.on_message = self.on_message
    threading.Thread(target=self.connect_mqtt, daemon=True).start()
    threading.Thread(target=self.watch_roblox_logs, daemon=True).start()

  def force_focus(self, event=None):
    # Железно перехватываем фокус ввода поверх игры Roblox!
    self.root.focus_force()
    self.entry.focus_set()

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

  def add_line(self, text):
    self.chat_box.config(state=tk.NORMAL)
    self.chat_box.insert(tk.END, text + "\n")
    self.chat_box.see(tk.END)
    self.chat_box.config(state=tk.DISABLED)

  def connect_mqtt(self):
    try:
      self.client.connect(BROKER, PORT, 60)
      self.client.loop_forever()
    except Exception as e:
      self.root.after(0, self.add_line, f"[Ошибка сети]: {e}")

  def on_message(self, client, userdata, msg):
    text = msg.payload.decode("utf-8")
    if not text.startswith(f"[{self.nickname}]:"):
      self.root.after(0, self.add_line, text)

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
        self.topic = f"verity_rbx_chat/{job_id}"
        self.client.subscribe(self.topic)
        self.root.after(
            0,
            self.title_lbl.config,
            {"text": f"💬 Сервер: {job_id[:8]}..."},
        )
        self.root.after(
            0,
            self.add_line,
            "[Система]: Подключено к чату текущего сервера Roblox!",
        )
      time.sleep(2)

  def send_message(self, event=None):
    text = self.entry.get().strip()
    if not text:
      return
    if not self.topic:
      self.add_line("[Система]: Сначала зайди на любой сервер в Roblox!")
      return
    self.entry.delete(0, tk.END)
    full_msg = f"[{self.nickname}]: {text}"
    self.add_line(full_msg)
    self.client.publish(self.topic, full_msg)

  def run(self):
    self.root.mainloop()

if __name__ == "__main__":
  app = AutoRobloxOverlay()
  if hasattr(app, "nickname"):
    app.run()
