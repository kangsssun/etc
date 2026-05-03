"""
AutoClick - 웹 페이지 자동 새로고침 & 변화 감지 클릭 도구 (GUI 버전 - 순서 커스텀 & 안티봇 우회)
"""

import pyautogui
import time
import random
import threading
import winsound
import json
import os
import ctypes
import ctypes.wintypes
import numpy as np
from PIL import ImageGrab
import requests
import tkinter as tk
from tkinter import ttk, messagebox

# DPI 인식 설정 (고해상도 모니터 대응)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

# --- 설정 ---
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
DEFAULT_CONFIG = {
    "telegram_bot_token": "",
    "telegram_chat_id": "",
    "change_threshold": 5.0,
}

# 마우스를 모서리로 이동시켰을 때 강제 종료되는 기능 활성화 (안전장치)
pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.1


# ─── 유틸리티 ────────────────────────────────────────────

def load_config():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
            for k, v in DEFAULT_CONFIG.items():
                cfg.setdefault(k, v)
            return cfg
    else:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_CONFIG, f, indent=2, ensure_ascii=False)
        return dict(DEFAULT_CONFIG)

def get_monitors():
    monitors = []
    try:
        monitors_enum = []

        def callback(hMonitor, hdcMonitor, lprcMonitor, dwData):
            rect = lprcMonitor.contents
            monitors_enum.append((rect.left, rect.top, rect.right, rect.bottom))
            return 1

        MONITORENUMPROC = ctypes.WINFUNCTYPE(
            ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong,
            ctypes.POINTER(ctypes.wintypes.RECT), ctypes.c_double
        )
        ctypes.windll.user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(callback), 0)

        for i, (l, t, r, b) in enumerate(monitors_enum):
            monitors.append({
                "name": f"모니터 {i+1}",
                "x": l, "y": t, "w": r - l, "h": b - t,
                "label": f"모니터 {i+1}  ({r-l}×{b-t}, 위치: {l},{t})"
            })
    except Exception:
        pass

    if not monitors:
        monitors.append({"name": "기본", "x": 0, "y": 0, "w": 1920, "h": 1080, "label": "기본 (1920×1080)"})
    return monitors

def send_telegram(config, message):
    token = config.get("telegram_bot_token", "")
    chat_id = config.get("telegram_chat_id", "")
    if not token or not chat_id:
        return
    try:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        requests.post(url, data={"chat_id": chat_id, "text": message}, timeout=5)
    except Exception:
        pass

def play_alarm():
    for _ in range(5):
        winsound.Beep(1000, 300)
        winsound.Beep(1500, 300)
        winsound.Beep(2000, 300)
        time.sleep(0.2)

def capture_region(region):
    x, y, w, h = region
    return ImageGrab.grab(bbox=(x, y, x + w, y + h))

def images_differ(img1, img2, threshold):
    arr1 = np.array(img1, dtype=np.float32)
    arr2 = np.array(img2, dtype=np.float32)
    if arr1.shape != arr2.shape:
        return 100.0, True
    diff = np.mean(np.abs(arr1 - arr2))
    percent = diff / 255.0 * 100.0
    return percent, percent >= threshold

def click_center(region):
    x, y, w, h = region
    # 봇 감지 방지: 정확히 가운데가 아닌 반경 5픽셀 내외의 무작위 위치 클릭
    target_x = x + w // 2 + random.randint(-5, 5)
    target_y = y + h // 2 + random.randint(-5, 5)
    
    try:
        # 사람처럼 0.1~0.3초에 걸쳐 마우스 이동
        pyautogui.moveTo(target_x, target_y, duration=random.uniform(0.1, 0.3))
        time.sleep(random.uniform(0.05, 0.15)) # 누르기 전 미세 대기
        pyautogui.click()
        time.sleep(random.uniform(0.05, 0.15)) # 누른 후 미세 대기
    except pyautogui.FailSafeException:
        raise # 워커 스레드에서 잡아서 중지 처리하도록 throw


# ─── 영역 선택 오버레이 ──────────────────────────────────

class RegionSelector(tk.Toplevel):
    def __init__(self, master, monitor, title="영역 선택"):
        super().__init__(master)
        self.result = None
        self.start_x = 0
        self.start_y = 0
        self.mon = monitor

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.30)
        self.configure(bg="gray")
        self.geometry(f"{monitor['w']}x{monitor['h']}+{monitor['x']}+{monitor['y']}")

        lbl = tk.Label(self, text=f"🖱 {title}\n(드래그로 선택, ESC 취소)",
                       font=("맑은 고딕", 18, "bold"), bg="yellow", fg="black")
        lbl.place(relx=0.5, rely=0.08, anchor="center")

        self.canvas = tk.Canvas(self, cursor="cross", bg="gray", highlightthickness=0)
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)
        lbl.lift()

        self.rect_id = None
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.bind("<Escape>", lambda e: self.destroy())

        self.grab_set()
        self.focus_force()

    def on_press(self, event):
        self.start_x = event.x
        self.start_y = event.y
        if self.rect_id:
            self.canvas.delete(self.rect_id)
        self.rect_id = self.canvas.create_rectangle(event.x, event.y, event.x, event.y, outline="red", width=3)

    def on_drag(self, event):
        if self.rect_id:
            self.canvas.coords(self.rect_id, self.start_x, self.start_y, event.x, event.y)

    def on_release(self, event):
        x1 = min(self.start_x, event.x)
        y1 = min(self.start_y, event.y)
        w = abs(event.x - self.start_x)
        h = abs(event.y - self.start_y)
        if w > 10 and h > 10:
            self.result = (self.mon["x"] + x1, self.mon["y"] + y1, w, h)
            self.destroy()

    def get_result(self):
        self.master.wait_window(self)
        return self.result


# ─── 메인 GUI ────────────────────────────────────────────

class AutoClickApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("AutoClick Pro")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.config = load_config()
        self.monitors = get_monitors()

        self.main_steps = []
        self.main_step_widgets = []
        self.post_steps = []
        self.post_step_widgets = []

        self.running = False
        self.stop_event = threading.Event()

        self._build_ui()
        self.add_main_step("click")
        self.add_main_step("check")
        self.add_post_step()
        
        self.root.mainloop()

    def _build_ui(self):
        root = self.root
        root.configure(bg="#2b2b2b")

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#2b2b2b")
        style.configure("TLabel", background="#2b2b2b", foreground="white", font=("맑은 고딕", 10))
        style.configure("Header.TLabel", font=("맑은 고딕", 14, "bold"), foreground="#4FC3F7")
        style.configure("Sub.TLabel", font=("맑은 고딕", 9), foreground="#aaa")

        ttk.Label(root, text="🖱 AutoClick Pro", style="Header.TLabel").pack(pady=(12, 2))
        ttk.Label(root, text="웹 변화 감지 자동 클릭 도구 (안티봇 우회 적용)", style="Sub.TLabel").pack()

        mf = ttk.Frame(root)
        mf.pack(fill="x", padx=10, pady=6)
        ttk.Label(mf, text="모니터:").pack(side="left")
        self.monitor_var = tk.StringVar(value=self.monitors[0]["label"])
        ttk.Combobox(mf, textvariable=self.monitor_var, state="readonly", values=[m["label"] for m in self.monitors], width=40).pack(side="left", padx=6)

        self.main_frame = ttk.LabelFrame(root, text="  메인 반복 단계 (순서 조절 가능)  ", padding=8)
        self.main_frame.pack(fill="x", padx=10, pady=4)
        self.main_steps_container = ttk.Frame(self.main_frame)
        self.main_steps_container.pack(fill="x")
        main_btn_row = ttk.Frame(self.main_frame)
        main_btn_row.pack(fill="x", pady=(6, 0))
        ttk.Button(main_btn_row, text="＋ 클릭 추가", command=lambda: self.add_main_step("click")).pack(side="left", padx=2)
        ttk.Button(main_btn_row, text="＋ 감지 추가", command=lambda: self.add_main_step("check")).pack(side="left", padx=2)

        self.post_frame = ttk.LabelFrame(root, text="  변화 감지 후 클릭 단계  ", padding=8)
        self.post_frame.pack(fill="x", padx=10, pady=4)
        self.post_steps_container = ttk.Frame(self.post_frame)
        self.post_steps_container.pack(fill="x")
        post_btn_row = ttk.Frame(self.post_frame)
        post_btn_row.pack(fill="x", pady=(6, 0))
        ttk.Button(post_btn_row, text="＋ 단계 추가", command=self.add_post_step).pack(side="left")

        sf = ttk.LabelFrame(root, text="  설정  ", padding=8)
        sf.pack(fill="x", padx=10, pady=4)

        for label_text, var_name, default, width in [
            ("변화 임계값 (%):", "threshold_var", str(self.config["change_threshold"]), 8),
            ("텔레그램 토큰:", "token_var", self.config["telegram_bot_token"], 36),
            ("텔레그램 Chat ID:", "chatid_var", self.config["telegram_chat_id"], 36),
        ]:
            r = ttk.Frame(sf)
            r.pack(fill="x", pady=2)
            ttk.Label(r, text=label_text).pack(side="left")
            sv = tk.StringVar(value=default)
            setattr(self, var_name, sv)
            ttk.Entry(r, textvariable=sv, width=width).pack(side="left", padx=6)

        self.run_btn = ttk.Button(root, text="▶  실행", command=self.toggle_run)
        self.run_btn.pack(fill="x", padx=10, pady=8, ipady=8)

        self.log_text = tk.Text(root, height=10, bg="#1e1e1e", fg="#ccc", font=("Consolas", 9), state="disabled", relief="flat", wrap="word")
        self.log_text.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    def _selected_monitor(self):
        label = self.monitor_var.get()
        for m in self.monitors:
            if m["label"] == label: return m
        return self.monitors[0]

    def add_main_step(self, step_type):
        self._save_main_delays()
        step = {"type": step_type, "region": None, "delay": 3.0} # 기본 3초로 넉넉하게 변경
        self.main_steps.append(step)
        self._render_main_steps()

    def remove_main_step(self, idx):
        self._save_main_delays()
        del self.main_steps[idx]
        self._render_main_steps()

    def move_main_step(self, idx, direction):
        self._save_main_delays()
        new_idx = idx + direction
        if 0 <= new_idx < len(self.main_steps):
            self.main_steps[idx], self.main_steps[new_idx] = self.main_steps[new_idx], self.main_steps[idx]
            self._render_main_steps()

    def pick_main_step(self, idx):
        self._save_main_delays()
        mon = self._selected_monitor()
        self.root.withdraw()
        time.sleep(0.3)
        title_text = "클릭" if self.main_steps[idx]["type"] == "click" else "감지"
        sel = RegionSelector(self.root, mon, title=f"메인 {title_text} 단계 영역 선택")
        result = sel.get_result()
        self.root.deiconify()
        if result:
            self.main_steps[idx]["region"] = result
            self._render_main_steps()

    def _save_main_delays(self):
        for i, w in enumerate(self.main_step_widgets):
            if w.get("delay_var") and i < len(self.main_steps):
                try: self.main_steps[i]["delay"] = float(w["delay_var"].get())
                except ValueError: pass

    def _render_main_steps(self):
        for w in self.main_steps_container.winfo_children(): w.destroy()
        self.main_step_widgets.clear()

        for i, step in enumerate(self.main_steps):
            row = ttk.Frame(self.main_steps_container)
            row.pack(fill="x", pady=2)
            type_text = "🖱 클릭" if step["type"] == "click" else "👁 감지"
            ttk.Label(row, text=type_text, width=8).pack(side="left")
            status_text = "미지정" if step["region"] is None else "지정됨"
            color = "#F44336" if step["region"] is None else "#4CAF50"
            ttk.Label(row, text=status_text, foreground=color, width=10).pack(side="left", padx=4)

            delay_var = None
            if step["type"] == "click":
                ttk.Label(row, text="대기(초):").pack(side="left")
                delay_var = tk.StringVar(value=str(step["delay"]))
                ttk.Entry(row, textvariable=delay_var, width=5).pack(side="left", padx=(2,6))
            else:
                ttk.Label(row, text=" " * 18).pack(side="left")

            ttk.Button(row, text="지정", width=5, command=lambda idx=i: self.pick_main_step(idx)).pack(side="left", padx=2)
            ttk.Button(row, text="↑", width=3, command=lambda idx=i: self.move_main_step(idx, -1)).pack(side="left", padx=1)
            ttk.Button(row, text="↓", width=3, command=lambda idx=i: self.move_main_step(idx, 1)).pack(side="left", padx=1)
            ttk.Button(row, text="✕", width=3, command=lambda idx=i: self.remove_main_step(idx)).pack(side="left", padx=2)
            self.main_step_widgets.append({"row": row, "delay_var": delay_var})

    def add_post_step(self):
        idx = len(self.post_steps)
        self.post_steps.append({"region": None})
        row = ttk.Frame(self.post_steps_container)
        row.pack(fill="x", pady=2)
        title_lbl = ttk.Label(row, text=f"클릭 {idx+1}", width=8, anchor="w")
        title_lbl.pack(side="left")
        status_lbl = ttk.Label(row, text="미지정", foreground="#F44336", width=24, anchor="w")
        status_lbl.pack(side="left", padx=4)
        ttk.Label(row, text="대기(초):").pack(side="left")
        delay_var = tk.StringVar(value="1.0")
        ttk.Entry(row, textvariable=delay_var, width=5).pack(side="left", padx=(2, 6))
        pick_btn = ttk.Button(row, text="지정", width=5, command=lambda i=idx: self.pick_post_step(i))
        pick_btn.pack(side="left", padx=2)
        del_btn = ttk.Button(row, text="✕", width=3, command=lambda i=idx: self.remove_post_step(i))
        del_btn.pack(side="left", padx=2)
        self.post_step_widgets.append({"row": row, "title": title_lbl, "status": status_lbl, "delay_var": delay_var, "pick_btn": pick_btn, "del_btn": del_btn})

    def remove_post_step(self, idx):
        if len(self.post_steps) <= 1:
            messagebox.showinfo("알림", "최소 1개의 클릭 단계가 필요합니다.")
            return
        self.post_step_widgets[idx]["row"].destroy()
        del self.post_steps[idx]
        del self.post_step_widgets[idx]
        for i, w in enumerate(self.post_step_widgets):
            w["title"].config(text=f"클릭 {i+1}")
            w["pick_btn"].config(command=lambda ii=i: self.pick_post_step(ii))
            w["del_btn"].config(command=lambda ii=i: self.remove_post_step(ii))

    def pick_post_step(self, idx):
        mon = self._selected_monitor()
        self.root.withdraw()
        time.sleep(0.3)
        sel = RegionSelector(self.root, mon, title=f"클릭 단계 {idx+1} 영역 선택")
        result = sel.get_result()
        self.root.deiconify()
        if result:
            self.post_steps[idx]["region"] = result
            self.post_step_widgets[idx]["status"].config(text=f"({result[0]}, {result[1]})  {result[2]}×{result[3]}", foreground="#4CAF50")

    def toggle_run(self):
        if self.running:
            self.stop_event.set()
            self.run_btn.config(text="▶  실행")
            self.running = False
            self.log("[중지] 사용자에 의해 중지됨")
            return

        self._save_main_delays()
        if not self.main_steps: return messagebox.showwarning("오류", "최소 1개 이상의 메인 단계가 필요합니다.")
        for i, step in enumerate(self.main_steps):
            if step["region"] is None: return messagebox.showwarning("영역 미지정", f"메인 반복 단계 {i+1}이(가) 지정되지 않았습니다.")
        for i, step in enumerate(self.post_steps):
            if step["region"] is None: return messagebox.showwarning("영역 미지정", f"후속 클릭 단계 {i+1}이(가) 지정되지 않았습니다.")

        post_click_plan = []
        for i, (step, w) in enumerate(zip(self.post_steps, self.post_step_widgets)):
            try: delay = float(w["delay_var"].get())
            except ValueError: return messagebox.showwarning("오류", f"후속 클릭 단계 {i+1}의 대기 시간이 올바르지 않습니다.")
            post_click_plan.append({"region": step["region"], "delay": delay})

        try: thr = float(self.threshold_var.get())
        except ValueError: return messagebox.showwarning("오류", "임계값은 숫자여야 합니다.")

        self.config.update({"change_threshold": thr, "telegram_bot_token": self.token_var.get().strip(), "telegram_chat_id": self.chatid_var.get().strip()})
        with open(CONFIG_FILE, "w", encoding="utf-8") as f: json.dump(self.config, f, indent=2, ensure_ascii=False)

        self.running = True
        self.stop_event.clear()
        self.run_btn.config(text="■  중지")
        threading.Thread(target=self._worker, args=(list(self.main_steps), post_click_plan), daemon=True).start()

    def _worker(self, main_plan, post_click_plan):
        threshold = self.config["change_threshold"]

        self.log("[시작] 3초 후 작업 시작...")
        if self.stop_event.wait(3.0): return

        baselines = {}
        for i, step in enumerate(main_plan):
            if step["type"] == "check":
                baselines[i] = capture_region(step["region"])
        
        if baselines: self.log("[준비] 감지 단계 초기 상태 캡처 완료")

        iteration = 0
        try:
            while not self.stop_event.is_set():
                iteration += 1
                self.log(f"[#{iteration}] 사이클 시작")

                for i, step in enumerate(main_plan):
                    if self.stop_event.is_set(): return

                    if step["type"] == "click":
                        # 강제 최소 대기 시간 1초 보장 + Jitter(무작위 오차 90%~130%) 부여
                        safe_base_delay = max(1.0, step["delay"])
                        human_delay = safe_base_delay * random.uniform(0.9, 1.3)
                        
                        self.log(f"  → 기본 클릭 (대기 {human_delay:.2f}초)")
                        click_center(step["region"])
                        if self.stop_event.wait(human_delay): return

                    elif step["type"] == "check":
                        current = capture_region(step["region"])
                        percent, changed = images_differ(baselines[i], current, threshold)
                        self.log(f"  → 감지 확인 (변화율: {percent:.2f}%)")

                        if changed:
                            self.log("★ 변화 감지! 후속 클릭 단계 실행!")
                            for j, pstep in enumerate(post_click_plan):
                                if self.stop_event.is_set(): return
                                
                                # 후속 클릭도 동일하게 최소 대기 및 무작위 오차 적용
                                p_safe_delay = max(0.5, pstep["delay"])
                                phuman_delay = p_safe_delay * random.uniform(0.9, 1.3)
                                
                                self.log(f"    → 후속 클릭 {j+1} 실행 (대기 {phuman_delay:.2f}초)")
                                click_center(pstep["region"])
                                if self.stop_event.wait(phuman_delay): return

                                before = capture_region(pstep["region"])
                                if self.stop_event.wait(0.5): return
                                after = capture_region(pstep["region"])
                                _, same = images_differ(before, after, 1.0)
                                if not same:
                                    self.log(f"    → [팝업] Enter 키로 확인")
                                    time.sleep(random.uniform(0.1, 0.3))
                                    pyautogui.press("enter")
                                    if self.stop_event.wait(1.0): return

                            send_telegram(self.config, "🔔 AutoClick: 변화가 감지되어 로직을 수행했습니다!")
                            self.log("[알림] 텔레그램 전송 완료")
                            threading.Thread(target=play_alarm, daemon=True).start()
                            
                            self.stop_event.set()
                            self.running = False
                            self.root.after(0, lambda: self.run_btn.config(text="▶  실행"))
                            return
                        
                        # CPU 과부하 방지 및 무한 감지 폭주 억제
                        if self.stop_event.wait(0.3): return

        except pyautogui.FailSafeException:
            self.log("🚨 [경고] 마우스가 모서리로 이동하여 강제 중지되었습니다.")
            self.stop_event.set()
            self.running = False
            self.root.after(0, lambda: self.run_btn.config(text="▶  실행"))

    def log(self, msg):
        def _append():
            self.log_text.config(state="normal")
            self.log_text.insert("end", msg + "\n")
            self.log_text.see("end")
            self.log_text.config(state="disabled")
        self.root.after(0, _append)

    def on_close(self):
        self.stop_event.set()
        self.root.destroy()

if __name__ == "__main__":
    AutoClickApp()