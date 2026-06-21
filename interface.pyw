import os
import fitz  # PyMuPDF
import shutil
import tkinter as tk
from tkinter import messagebox, filedialog
import customtkinter as ctk
from pathlib import Path
from PIL import Image
import pygame
import time
import threading
import zipfile
import io
import re
import json

# --- ENHANCED SYSTEM DPI AWARENESS & WINDOWS API ---
try:
    import ctypes
    from ctypes import wintypes
    
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(-4) 
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

    user32 = ctypes.windll.user32
    
    class POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]
        
    class RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                    ("right", wintypes.LONG), ("bottom", wintypes.LONG)]
                    
    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT),
                    ("rcWork", RECT), ("dwFlags", wintypes.DWORD)]
                    
    user32.MonitorFromPoint.argtypes = [POINT, wintypes.DWORD]
    user32.MonitorFromPoint.restype = wintypes.HMONITOR
    
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL
    
    WINDOWS_API_AVAILABLE = True
except Exception:
    WINDOWS_API_AVAILABLE = False
# ---------------------------------------------------

BASE_DIR = Path(__file__).parent.resolve()
BOOKS_DIR = BASE_DIR / "my_books"
CACHE_DIR = BASE_DIR / "extracted_pages"
ARCHIVE_DIR = BASE_DIR / "original_books_archive"
STATE_FILE = BASE_DIR / "app_state.json"

BOOKS_DIR.mkdir(exist_ok=True)
CACHE_DIR.mkdir(exist_ok=True)
ARCHIVE_DIR.mkdir(exist_ok=True)

class NovelFrameApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Graphic Novel Frame Controls")
        
        # Reduced width to comfortably fit under 1080p
        w, h = 1050, 720
        self.root.update_idletasks()
        mx = self.root.winfo_pointerx()
        my = self.root.winfo_pointery()
        
        pos_x = mx - (w // 2)
        pos_y = my - (h // 2)
        
        if WINDOWS_API_AVAILABLE:
            try:
                pt = POINT(mx, my)
                monitor = user32.MonitorFromPoint(pt, 2)
                
                mi = MONITORINFO()
                mi.cbSize = ctypes.sizeof(MONITORINFO)
                if user32.GetMonitorInfoW(monitor, ctypes.byref(mi)):
                    mon_x = mi.rcMonitor.left
                    mon_y = mi.rcMonitor.top
                    mon_w = mi.rcMonitor.right - mi.rcMonitor.left
                    mon_h = mi.rcMonitor.bottom - mi.rcMonitor.top
                    
                    pos_x = mon_x + (mon_w // 2) - (w // 2)
                    pos_y = mon_y + (mon_h // 2) - (h // 2)
            except Exception:
                pass
        
        self.root.geometry(f"{w}x{h}+{pos_x}+{pos_y}")
        
        self.is_playing = False
        self.is_extracting = False
        self.display_queue = []
        self.current_index = 0
        self.loop_count = 0
        self.scroll_y = 0.0
        self.supported_extensions = ['.pdf', '.epub']
        
        self.pil_cache = {}          
        self.cache_lock = threading.Lock()
        self.lookahead_pages = 30  
        self.lookbehind_pages = 10  
        
        self.library_list = []
        self.session_book_names = []
        self.bookmark_data = None
        self.current_inbox_state = None  # Tracks UI state to prevent CTk canvas redraw crashes
        
        self.scan_cache()
        self.create_widgets()
        self.refresh_library_listbox()
        self.refresh_session_listbox()
        self.check_books_folder_state()
        self.update_resume_button()

    def scan_cache(self):
        self.books = {}
        if not CACHE_DIR.exists():
            return
            
        for book_folder in CACHE_DIR.iterdir():
            if book_folder.is_dir():
                raw_name = book_folder.name
                is_scroll = "__SCROLL" in raw_name
                clean_name = raw_name.replace("__SCROLL", "").replace("_", " ").strip()
                
                display_name = f"{clean_name} [Continuous]" if is_scroll else clean_name
                
                images = sorted([
                    p for p in book_folder.iterdir() 
                    if p.suffix.lower() in ['.png', '.jpg', '.jpeg', '.webp']
                ])
                if images:
                    self.books[display_name] = images
                    
        self.load_app_state()

    def load_app_state(self):
        loaded_lib = []
        loaded_sess = []
        self.bookmark_data = None
        
        if STATE_FILE.exists():
            try:
                with open(STATE_FILE, 'r') as f:
                    state = json.load(f)
                    loaded_lib = state.get('library', [])
                    loaded_sess = state.get('session', [])
                    self.bookmark_data = state.get('bookmark', None)
            except Exception:
                pass
                
        self.library_list = []
        self.session_book_names = []
        
        # Safely reconstruct Session (Drops items you deleted from disk)
        for b in loaded_sess:
            if b in self.books:
                self.session_book_names.append(b)
                
        # Safely reconstruct Library (Drops items you deleted from disk)
        for b in loaded_lib:
            if b in self.books and b not in self.session_book_names:
                self.library_list.append(b)
                
        # Catch any brand new extractions that aren't in the save file yet
        known_books = set(self.library_list) | set(self.session_book_names)
        new_books = sorted([b for b in self.books if b not in known_books])
        self.library_list.extend(new_books)

    def save_app_state(self):
        state = {
            'library': self.library_list,
            'session': self.session_book_names,
            'bookmark': self.bookmark_data
        }
        try:
            with open(STATE_FILE, 'w') as f:
                json.dump(state, f)
        except Exception as e:
            print(f"Failed to save state: {e}")

    def update_resume_button(self):
        if hasattr(self, 'resume_btn'):
            if self.bookmark_data and self.bookmark_data.get("session"):
                self.resume_btn.configure(state="normal")
            else:
                self.resume_btn.configure(state="disabled")

    def resume_session(self):
        if not self.bookmark_data:
            return
            
        saved_sess = self.bookmark_data.get("session", [])
        valid_sess = [b for b in saved_sess if b in self.books]
        
        if not valid_sess:
            messagebox.showerror("Error", "The saved session contains books that are no longer in the cache.")
            self.bookmark_data = None
            self.save_app_state()
            self.update_resume_button()
            return
            
        self.session_book_names = valid_sess
        self.library_list = [b for b in self.books if b not in self.session_book_names]
        
        self.refresh_library_listbox()
        self.refresh_session_listbox()
        self.save_app_state()
        
        self.launch_gpu_slideshow_engine(is_resume=True)

    def check_books_folder_state(self):
        if not self.is_extracting:
            valid_books_in_inbox = []
            if BOOKS_DIR.exists():
                valid_books_in_inbox = [p for p in BOOKS_DIR.iterdir() if p.suffix.lower() in self.supported_extensions]
            
            if not valid_books_in_inbox:
                new_state = "empty"
                status_text = "Drop PDFs/EPUBs in 'my_books' or "
                status_color = "gray"
            else:
                status_text = f"Found {len(valid_books_in_inbox)} file(s) ready for processing."
                status_color = "#2ecc71"
                enable_button = False
                
                active_cache_folders = [f.name.lower().replace(" ", "_").strip() for f in CACHE_DIR.iterdir() if f.is_dir()]
                
                for file_path in valid_books_in_inbox:
                    base_target = file_path.stem.replace(" ", "_").lower().strip()
                    
                    if base_target in active_cache_folders or f"{base_target}__scroll" in active_cache_folders:
                        status_text = f"'{file_path.stem}' already has an extracted folder. Clear it to re-extract."
                        status_color = "#e74c3c"
                        enable_button = False
                        break
                    else:
                        enable_button = True
                
                new_state = "ready" if enable_button else "locked"

            if getattr(self, "current_inbox_state", None) != new_state:
                self.current_inbox_state = new_state
                if new_state == "empty":
                    self.extract_btn.configure(state="disabled", fg_color="#555555", text="No Files to Extract")
                    self.status_label.configure(text=status_text, text_color=status_color)
                elif new_state == "locked":
                    self.extract_btn.configure(state="disabled", fg_color="#555555", text="Extraction Locked")
                    self.status_label.configure(text=status_text, text_color=status_color)
                elif new_state == "ready":
                    self.extract_btn.configure(state="normal", fg_color="#3498db", text="Configure & Extract Inbox")
                    self.status_label.configure(text=status_text, text_color=status_color)
                    
        self.root.after(1000, self.check_books_folder_state)

    def browse_files(self):
        file_paths = filedialog.askopenfilenames(
            title="Select Comics / Webtoons", 
            filetypes=(("Supported Books", "*.pdf;*.epub"), ("All Files", "*.*"))
        )
        if not file_paths:
            return
            
        for file_path in file_paths:
            try:
                shutil.copy2(file_path, str(BOOKS_DIR))
            except Exception as e:
                print(f"Failed to copy {file_path}: {e}")
                
        self.check_books_folder_state()

    def create_widgets(self):
        main_frame = ctk.CTkFrame(self.root, fg_color="transparent")
        main_frame.pack(fill='both', expand=True, padx=10, pady=10)

        left_panel = ctk.CTkFrame(main_frame, width=360, corner_radius=10)
        left_panel.pack(side='left', fill='both', expand=False, padx=(0, 10))
        
        right_panel = ctk.CTkFrame(main_frame, corner_radius=10)
        right_panel.pack(side='right', fill='both', expand=True)

        padding = {'padx': 20, 'pady': (15, 5)}
        
        ctk.CTkLabel(left_panel, text="1. Library Management", font=('Arial', 14, 'bold')).pack(anchor='w', **padding)
        self.extract_btn = ctk.CTkButton(left_panel, text="No Files to Extract", fg_color="#555555", hover_color="#2980b9", font=('Arial', 12, 'bold'), state="disabled", command=self.open_extraction_checklist)
        self.extract_btn.pack(fill='x', padx=20, pady=(0, 5))
        
        status_frame = ctk.CTkFrame(left_panel, fg_color="transparent")
        status_frame.pack(fill='x', padx=20, pady=2)
        
        self.status_label = ctk.CTkLabel(status_frame, text="Drop PDFs/EPUBs in 'my_books' or ", text_color="gray", font=('Arial', 11, 'italic'))
        self.status_label.pack(side='left')
        
        self.browse_btn = ctk.CTkButton(status_frame, text="Browse", font=('Arial', 11), width=60, height=24, command=self.browse_files)
        self.browse_btn.pack(side='left', padx=5)
        
        self.progress_text_var = tk.StringVar(value="")
        self.progress_lbl = ctk.CTkLabel(left_panel, textvariable=self.progress_text_var, text_color="#3498db", font=('Arial', 11, 'bold'))
        self.progress_lbl.pack(anchor='w', padx=20, pady=(10, 0))
        
        self.progress_frame = ctk.CTkFrame(left_panel, height=16, fg_color="transparent")
        self.progress_frame.pack(fill='x', padx=20, pady=(2, 10))
        self.progress_frame.pack_propagate(False)
        
        self.progress_bar = ctk.CTkProgressBar(self.progress_frame, mode="determinate")
        self.progress_bar.set(0.0)
        
        ctk.CTkFrame(left_panel, height=2, fg_color="#444444").pack(fill='x', padx=20, pady=10)

        ctk.CTkLabel(left_panel, text="2. Pacing / Interval", font=('Arial', 14, 'bold')).pack(anchor='w', padx=20, pady=(5, 5))
        time_frame = ctk.CTkFrame(left_panel, fg_color="transparent")
        time_frame.pack(anchor='w', padx=20)
        
        self.interval_var = tk.StringVar(value="10")
        self.interval_entry = ctk.CTkEntry(time_frame, textvariable=self.interval_var, width=60, font=('Arial', 12))
        self.interval_entry.pack(side='left')
        
        self.unit_var = tk.StringVar(value="Seconds")
        self.unit_dropdown = ctk.CTkOptionMenu(time_frame, variable=self.unit_var, values=["Seconds", "Minutes", "Hours"], width=100)
        self.unit_dropdown.pack(side='left', padx=10)
        
        ctk.CTkLabel(left_panel, text="3. Total Loop Cycles (0 = Infinite)", font=('Arial', 14, 'bold')).pack(anchor='w', padx=20, pady=(15, 5))
        self.loop_var = tk.StringVar(value="0")
        self.loop_entry = ctk.CTkEntry(left_panel, textvariable=self.loop_var, width=60, font=('Arial', 12))
        self.loop_entry.pack(anchor='w', padx=20)
        
        ctk.CTkFrame(left_panel, height=2, fg_color="#444444").pack(fill='x', padx=20, pady=15)

        ctk.CTkLabel(left_panel, text="4. Display Controls & Shortcuts", font=('Arial', 14, 'bold'), text_color="#e67e22").pack(anchor='w', padx=20, pady=5)
        
        warning_box = ctk.CTkLabel(
            left_panel, 
            text="⚠️ MONITOR NOTE: Move this window to your target screen before launching.\n\n"
                 "🎮 REAL-TIME CONTROLS:\n"
                 "  • [Right Arrow]  ->  Next / Scroll Down\n"
                 "  • [Left Arrow]   ->  Previous / Scroll Up\n"
                 "  • [Up Arrow]     ->  Jump FORWARD 10 Pages\n"
                 "  • [Down Arrow]   ->  Jump BACKWARD 10 Pages\n"
                 "  • [Shift + Right/Left] -> Jump Next/Prev Book\n"
                 "     *(Design choice: disabled for continuous scroll items)*\n"
                 "  • [Esc / Q]      ->  Close Player Viewport",
            text_color="#ffcccc", fg_color="#3b2020", justify="left", font=('Arial', 11, 'italic'), corner_radius=8, padx=10, pady=8
        )
        warning_box.pack(anchor='w', fill='x', padx=20, pady=2)
        
        btn_frame = ctk.CTkFrame(left_panel, fg_color="transparent")
        btn_frame.pack(fill='x', padx=20, pady=15)
        
        self.start_btn = ctk.CTkButton(btn_frame, text="Launch Frame", fg_color="#2ecc71", hover_color="#27ae60", text_color="white", font=('Arial', 14, 'bold'), width=155, height=40, command=self.launch_gpu_slideshow_engine)
        self.start_btn.pack(side='left', padx=(0, 10))
        
        self.resume_btn = ctk.CTkButton(btn_frame, text="Resume Last", fg_color="#e67e22", hover_color="#d35400", text_color="white", font=('Arial', 14, 'bold'), width=155, height=40, state="disabled", command=self.resume_session)
        self.resume_btn.pack(side='left')

        # ================= RIGHT PANEL (DUAL-PANE SESSION MANAGER) =================
        session_frame = ctk.CTkFrame(right_panel, fg_color="transparent")
        session_frame.pack(fill='both', expand=True, padx=15, pady=15)
        
        session_frame.grid_columnconfigure(0, weight=1, uniform="pane")
        session_frame.grid_columnconfigure(1, weight=0, minsize=100)
        session_frame.grid_columnconfigure(2, weight=1, uniform="pane")
        session_frame.grid_rowconfigure(0, weight=1)
        
        # --- LEFT SUB-PANE: Library ---
        lib_frame = ctk.CTkFrame(session_frame, fg_color="transparent")
        lib_frame.grid(row=0, column=0, sticky="nsew")
        
        ctk.CTkLabel(lib_frame, text="My Library", font=('Arial', 14, 'bold')).pack(side='top', pady=(0, 5))
        
        lib_scroll = ctk.CTkScrollbar(lib_frame, orientation="vertical")
        lib_hscroll = ctk.CTkScrollbar(lib_frame, orientation="horizontal")
        
        self.library_listbox = tk.Listbox(lib_frame, selectmode=tk.EXTENDED, 
                                          bg="#242424", fg="white", 
                                          selectbackground="#1f538d", selectforeground="white",
                                          font=('Arial', 11), borderwidth=0, highlightthickness=0, width=1)
        
        lib_scroll.configure(command=self.library_listbox.yview)
        lib_hscroll.configure(command=self.library_listbox.xview)
        self.library_listbox.configure(yscrollcommand=lib_scroll.set, xscrollcommand=lib_hscroll.set)
        
        lib_hscroll.pack(side="bottom", fill="x")
        lib_scroll.pack(side="right", fill="y")
        self.library_listbox.pack(side="left", fill="both", expand=True)
        
        # --- MIDDLE SUB-PANE: Transfer Buttons ---
        transfer_frame = ctk.CTkFrame(session_frame, fg_color="transparent", width=100)
        transfer_frame.grid_propagate(False)
        transfer_frame.pack_propagate(False)
        transfer_frame.grid(row=0, column=1, sticky="ns")
        
        btn_container = ctk.CTkFrame(transfer_frame, fg_color="transparent")
        btn_container.place(relx=0.5, rely=0.5, anchor="center")
        
        self.add_btn = ctk.CTkButton(btn_container, text="Add >>", font=('Arial', 11, 'bold'), width=80, command=self.add_to_session)
        self.add_btn.pack(pady=5)
        
        self.remove_btn = ctk.CTkButton(btn_container, text="<< Remove", font=('Arial', 11, 'bold'), width=80, command=self.remove_from_session)
        self.remove_btn.pack(pady=5)
        
        ctk.CTkFrame(btn_container, height=2, fg_color="#444444").pack(fill='x', padx=10, pady=15)
        
        self.up_btn = ctk.CTkButton(btn_container, text="▲ Up", font=('Arial', 11, 'bold'), width=80, command=self.move_item_up)
        self.up_btn.pack(pady=5)
        
        self.down_btn = ctk.CTkButton(btn_container, text="▼ Down", font=('Arial', 11, 'bold'), width=80, command=self.move_item_down)
        self.down_btn.pack(pady=5)

        # --- RIGHT SUB-PANE: Session Queue ---
        sess_frame = ctk.CTkFrame(session_frame, fg_color="transparent")
        sess_frame.grid(row=0, column=2, sticky="nsew")
        
        ctk.CTkLabel(sess_frame, text="My Session", font=('Arial', 14, 'bold')).pack(side='top', pady=(0, 5))
        
        sess_scroll = ctk.CTkScrollbar(sess_frame, orientation="vertical")
        sess_hscroll = ctk.CTkScrollbar(sess_frame, orientation="horizontal")
        
        self.session_listbox = tk.Listbox(sess_frame, selectmode=tk.EXTENDED, 
                                          bg="#242424", fg="white", 
                                          selectbackground="#1f538d", selectforeground="white",
                                          font=('Arial', 11), borderwidth=0, highlightthickness=0, width=1)
                                          
        sess_scroll.configure(command=self.session_listbox.yview)
        sess_hscroll.configure(command=self.session_listbox.xview)
        self.session_listbox.configure(yscrollcommand=sess_scroll.set, xscrollcommand=sess_hscroll.set)
        
        sess_hscroll.pack(side="bottom", fill="x")
        sess_scroll.pack(side="right", fill="y")
        self.session_listbox.pack(side="left", fill="both", expand=True)
        
        # --- UI TIPS FOR MULTI-SELECT ---
        tips_frame = ctk.CTkFrame(right_panel, fg_color="transparent")
        tips_frame.pack(fill='x', padx=15, pady=(0, 10))
        ctk.CTkLabel(tips_frame, text="💡 Tip: Use Shift+Click or Ctrl+Click to select and move multiple items at once.", text_color="#7f8c8d", font=('Arial', 11, 'italic')).pack(side='left')

    def refresh_library_listbox(self):
        self.library_listbox.delete(0, tk.END)
        for book in self.library_list:
            page_count = len(self.books[book])
            self.library_listbox.insert(tk.END, f"{book} ({page_count} items)")

    def refresh_session_listbox(self):
        self.session_listbox.delete(0, tk.END)
        for book in self.session_book_names:
            page_count = len(self.books[book])
            self.session_listbox.insert(tk.END, f"{book} ({page_count} items)")

    def add_to_session(self):
        selected_indices = list(self.library_listbox.curselection())
        if not selected_indices:
            return
            
        selected_indices.sort(reverse=True)
        for idx in selected_indices:
            item = self.library_list.pop(idx)
            self.session_book_names.append(item)
            
        self.refresh_library_listbox()
        self.refresh_session_listbox()
        self.save_app_state()

    def remove_from_session(self):
        selected_indices = list(self.session_listbox.curselection())
        if not selected_indices:
            return
            
        selected_indices.sort(reverse=True)
        for idx in selected_indices:
            item = self.session_book_names.pop(idx)
            self.library_list.append(item)
            
        self.refresh_library_listbox()
        self.refresh_session_listbox()
        self.save_app_state()

    def move_item_up(self):
        sess_sel = list(self.session_listbox.curselection())
        lib_sel = list(self.library_listbox.curselection())
        
        if sess_sel and sess_sel[0] > 0:
            for idx in sess_sel:
                self.session_book_names[idx - 1], self.session_book_names[idx] = self.session_book_names[idx], self.session_book_names[idx - 1]
            self.refresh_session_listbox()
            for idx in sess_sel:
                self.session_listbox.selection_set(idx - 1)
            self.save_app_state()
            
        elif lib_sel and lib_sel[0] > 0:
            for idx in lib_sel:
                self.library_list[idx - 1], self.library_list[idx] = self.library_list[idx], self.library_list[idx - 1]
            self.refresh_library_listbox()
            for idx in lib_sel:
                self.library_listbox.selection_set(idx - 1)
            self.save_app_state()

    def move_item_down(self):
        sess_sel = list(self.session_listbox.curselection())
        lib_sel = list(self.library_listbox.curselection())
        
        if sess_sel and sess_sel[-1] < len(self.session_book_names) - 1:
            for idx in reversed(sess_sel):
                self.session_book_names[idx + 1], self.session_book_names[idx] = self.session_book_names[idx], self.session_book_names[idx + 1]
            self.refresh_session_listbox()
            for idx in sess_sel:
                self.session_listbox.selection_set(idx + 1)
            self.save_app_state()
            
        elif lib_sel and lib_sel[-1] < len(self.library_list) - 1:
            for idx in reversed(lib_sel):
                self.library_list[idx + 1], self.library_list[idx] = self.library_list[idx], self.library_list[idx + 1]
            self.refresh_library_listbox()
            for idx in lib_sel:
                self.library_listbox.selection_set(idx + 1)
            self.save_app_state()

    def open_extraction_checklist(self):
        if self.is_extracting:
            return
            
        valid_files = [p for p in BOOKS_DIR.iterdir() if p.is_file() and p.suffix.lower() in self.supported_extensions]
        if not valid_files:
            return
            
        self.checklist_win = ctk.CTkToplevel(self.root)
        self.checklist_win.title("Extraction Configuration")
        self.checklist_win.geometry("580x450")
        
        ctk.CTkLabel(self.checklist_win, text="Configure Library Formatting", font=('Arial', 16, 'bold')).pack(pady=15)
        
        scrollable_frame = ctk.CTkScrollableFrame(self.checklist_win)
        scrollable_frame.pack(fill='both', expand=True, padx=20, pady=(0, 10))
        
        self.extraction_configs = {}
        
        for file in valid_files:
            row = ctk.CTkFrame(scrollable_frame, fg_color="transparent")
            row.pack(fill='x', pady=5)
            ctk.CTkLabel(row, text=file.stem[:30] + ('...' if len(file.stem) > 30 else ''), width=250, anchor='w').pack(side='left')
            var = tk.StringVar(value="Page-by-Page")
            cb = ctk.CTkOptionMenu(row, variable=var, values=["Page-by-Page", "Continuous Scroll"], width=150)
            cb.pack(side='right', padx=(10,0))
            self.extraction_configs[file.name] = var
            
        btn = ctk.CTkButton(self.checklist_win, text="Confirm & Extract", fg_color="#3498db", hover_color="#2980b9", font=('Arial', 12, 'bold'), command=self.confirm_extraction)
        btn.pack(pady=15)

    def confirm_extraction(self):
        config_dict = {filename: var.get() for filename, var in self.extraction_configs.items()}
        self.checklist_win.destroy()
        
        self.is_extracting = True
        self.extract_btn.configure(state="disabled", fg_color="#555555", text="Extracting Batch...")
        self.status_label.configure(text="Processing and archiving inputs, please wait...", text_color="#e67e22")
        self.progress_bar.pack(fill='both', expand=True)
        self.progress_bar.set(0.0)
        
        threading.Thread(target=self.run_background_extraction, args=(config_dict,), daemon=True).start()

    def run_background_extraction(self, config_dict):
        try:
            valid_files = [p for p in BOOKS_DIR.iterdir() if p.is_file() and p.suffix.lower() in self.supported_extensions]
            total_books = len(valid_files)
            
            for index, file_path in enumerate(valid_files):
                book_folder_name = file_path.stem.replace(" ", "_")
                
                mode = config_dict.get(file_path.name, "Page-by-Page")
                if mode == "Continuous Scroll":
                    book_folder_name += "__SCROLL"
                    
                book_target_dir = CACHE_DIR / book_folder_name
                book_target_dir.mkdir(exist_ok=True)
                
                base_book_pct = (index / total_books) * 100
                book_weight = 100 / total_books
                
                img_counter = 0
                
                if file_path.suffix.lower() == '.epub':
                    with zipfile.ZipFile(file_path, 'r') as archive:
                        img_entries = [n for n in archive.namelist() if n.lower().endswith(('.png', '.jpg', '.jpeg', '.webp'))]
                        img_entries.sort(key=lambda s: [int(text) if text.isdigit() else text.lower() for text in re.split(r'(\d+)', s)])
                        total_items = len(img_entries)
                        
                        for i, name in enumerate(img_entries):
                            data = archive.read(name)
                            if len(data) < 15000:
                                continue
                                
                            try:
                                img = Image.open(io.BytesIO(data))
                                if img.width >= 400 and img.height >= 400:
                                    ext = name.split('.')[-1].lower()
                                    output_filename = book_target_dir / f"page_{img_counter:05d}.{ext}"
                                    with open(output_filename, "wb") as fp:
                                        fp.write(data)
                                    img_counter += 1
                            except Exception:
                                pass
                                
                            if total_items > 0 and (i % 5 == 0 or i == total_items - 1):
                                sub_pct = ((i + 1) / total_items) * book_weight
                                current_pct = base_book_pct + sub_pct
                                
                                def update_ui(p=current_pct, curr=i+1, tot=total_items, idx=index+1, t_books=total_books, n=file_path.stem):
                                    self.progress_bar.set(p / 100.0)
                                    self.progress_text_var.set(f"[{idx}/{t_books}] {n[:20]}... (Img {curr}/{tot})")
                                
                                self.root.after(0, update_ui)
                                
                else:
                    doc = fitz.open(file_path)
                    total_items = len(doc)
                    for page_num in range(total_items):
                        page = doc.load_page(page_num)
                        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=page.rect)
                        output_filename = book_target_dir / f"page_{page_num:05d}.png"
                        pix.save(str(output_filename))
                        
                        if total_items > 0 and (page_num % 5 == 0 or page_num == total_items - 1):
                            sub_pct = ((page_num + 1) / total_items) * book_weight
                            current_pct = base_book_pct + sub_pct
                            
                            def update_ui(p=current_pct, curr=page_num+1, tot=total_items, idx=index+1, t_books=total_books, n=file_path.stem):
                                self.progress_bar.set(p / 100.0)
                                self.progress_text_var.set(f"[{idx}/{t_books}] {n[:20]}... (Page {curr}/{tot})")
                            
                            self.root.after(0, update_ui)
                    doc.close()
                
                archive_dest = ARCHIVE_DIR / file_path.name
                shutil.copy2(str(file_path), str(archive_dest))
                os.remove(file_path)
                        
        except Exception as e:
            print(f"Extraction error: {e}")

        self.root.after(0, self.finish_extraction)

    def finish_extraction(self):
        self.is_extracting = False
        self.progress_text_var.set("Batch Complete!")
        self.progress_bar.set(1.0)
        self.scan_cache()
        self.refresh_library_listbox()
        self.refresh_session_listbox()
        self.save_app_state()
        messagebox.showinfo("Library Synced", "All library items compiled successfully.")

    def launch_gpu_slideshow_engine(self, is_resume=False):
        if self.is_playing:
            return
            
        self.display_queue = []
        
        for book_name in self.session_book_names:
            if book_name in self.books:
                self.display_queue.extend([str(p) for p in self.books[book_name]])

        if not self.display_queue:
            messagebox.showerror("Error", "Your session is empty. Add books to 'My Session' before launching.")
            return

        self.is_playing = True
        
        if is_resume and self.bookmark_data:
            self.current_index = self.bookmark_data.get("index", 0)
            self.scroll_y = self.bookmark_data.get("scroll_y", 0.0)
            if self.current_index >= len(self.display_queue):
                self.current_index = 0
                self.scroll_y = 0.0
            self.loop_count = 0
        else:
            self.current_index = 0
            self.scroll_y = 0.0
            self.loop_count = 0
        
        with self.cache_lock:
            self.pil_cache.clear()
        
        if WINDOWS_API_AVAILABLE:
            try:
                hwnd = self.root.winfo_id()
                monitor = user32.MonitorFromWindow(hwnd, 2) 
                
                mi = MONITORINFO()
                mi.cbSize = ctypes.sizeof(MONITORINFO)
                success = user32.GetMonitorInfoW(monitor, ctypes.byref(mi))
                
                if success:
                    mon_x = mi.rcMonitor.left
                    mon_y = mi.rcMonitor.top
                    mon_w = mi.rcMonitor.right - mi.rcMonitor.left
                    mon_h = mi.rcMonitor.bottom - mi.rcMonitor.top
                    
                    os.environ['SDL_VIDEO_WINDOW_POS'] = f"{mon_x},{mon_y}"
                    self.target_screen_w = mon_w
                    self.target_screen_h = mon_h
                else:
                    raise Exception("GetMonitorInfoW failed")
            except Exception:
                if 'SDL_VIDEO_WINDOW_POS' in os.environ:
                    del os.environ['SDL_VIDEO_WINDOW_POS']
                os.environ['SDL_VIDEO_CENTERED'] = '1'
                self.target_screen_w = 0
                self.target_screen_h = 0
        else:
            if 'SDL_VIDEO_WINDOW_POS' in os.environ:
                del os.environ['SDL_VIDEO_WINDOW_POS']
            os.environ['SDL_VIDEO_CENTERED'] = '1'
            self.target_screen_w = 0
            self.target_screen_h = 0

        self.root.withdraw()
        
        threading.Thread(target=self.run_pygame_hardware_loop, daemon=True).start()

    def get_active_window_indices(self):
        total = len(self.display_queue)
        indices = {self.current_index}
        for i in range(1, self.lookahead_pages + 1):
            indices.add((self.current_index + i) % total)
        for i in range(1, self.lookbehind_pages + 1):
            indices.add((self.current_index - i) % total)
        return indices

    def load_and_scale_raw_image(self, idx, target_w, target_h):
        if idx < 0 or idx >= len(self.display_queue):
            return None
        try:
            pil_img = Image.open(self.display_queue[idx])
            img_w, img_h = pil_img.size
            
            is_scroll = "__SCROLL" in self.display_queue[idx]
            
            if is_scroll:
                ratio = target_w / img_w
                new_w = target_w
                new_h = int(img_h * ratio)
            else:
                ratio = min(target_w / img_w, target_h / img_h)
                new_w = int(img_w * ratio)
                new_h = int(img_h * ratio)
                
            resized = pil_img.resize((new_w, new_h), Image.Resampling.LANCZOS)
            return pygame.image.fromstring(resized.tobytes(), resized.size, resized.mode).convert()
        except Exception:
            return None

    def background_cache_worker(self, tw, th):
        while self.is_playing:
            targets = self.get_active_window_indices()
            
            with self.cache_lock:
                stale_keys = [k for k in list(self.pil_cache.keys()) if k not in targets]
                for k in stale_keys:
                    del self.pil_cache[k]
                    
            with self.cache_lock:
                missing = [idx for idx in targets if idx not in self.pil_cache]
                
            if missing:
                idx = missing[0]
                surface = self.load_and_scale_raw_image(idx, tw, th)
                if surface:
                    with self.cache_lock:
                        self.pil_cache[idx] = surface
            else:
                time.sleep(0.01)

    def run_pygame_hardware_loop(self):
        pygame.init()
        
        if getattr(self, 'target_screen_w', 0) > 0:
            screen = pygame.display.set_mode((self.target_screen_w, self.target_screen_h), pygame.NOFRAME | pygame.HWSURFACE | pygame.DOUBLEBUF)
        else:
            screen = pygame.display.set_mode((0, 0), pygame.NOFRAME | pygame.HWSURFACE | pygame.DOUBLEBUF)
            
        pygame.display.set_caption("Novel Engine Viewport")
        screen_w, screen_h = screen.get_size()
        
        font = pygame.font.SysFont('Arial', 24, bold=True)
        
        start_buffer_time = time.time()
        max_buffer_pages = 1 + self.lookahead_pages + self.lookbehind_pages
        predicted_total_mb = (screen_w * screen_h * 4 * min(max_buffer_pages, len(self.display_queue))) / (1024 * 1024)
        
        screen.fill((0, 0, 0))
        text_surf1 = font.render("Initializing Threaded Ring Buffer... Please wait.", True, (52, 152, 219))
        text_surf2 = font.render(f"Allocated RAM Cache Boundary: ~{predicted_total_mb:.2f} MB", True, (127, 140, 141))
        
        screen.blit(text_surf1, ((screen_w - text_surf1.get_width()) // 2, (screen_h // 2) - 20))
        screen.blit(text_surf2, ((screen_w - text_surf2.get_width()) // 2, (screen_h // 2) + 20))
        pygame.display.flip()
        
        first_img = self.load_and_scale_raw_image(self.current_index, screen_w, screen_h)
        if first_img:
            with self.cache_lock:
                self.pil_cache[self.current_index] = first_img

        threading.Thread(target=self.background_cache_worker, args=(screen_w, screen_h), daemon=True).start()

        while time.time() - start_buffer_time < 2.0:
            pygame.event.pump()
            pygame.time.wait(30)

        clock = pygame.time.Clock()
        engine_running = True
        time_since_last_page = 0
        
        book_starts = []
        last_dir = None
        for i, p in enumerate(self.display_queue):
            curr_dir = os.path.dirname(p)
            if curr_dir != last_dir:
                book_starts.append(i)
                last_dir = curr_dir
        
        try:
            interval_val = float(self.interval_var.get())
        except ValueError:
            interval_val = 10.0
            
        try:
            target_loops = int(self.loop_var.get())
        except ValueError:
            target_loops = 0
            
        multiplier = 1000 if self.unit_var.get() == "Seconds" else (60000 if self.unit_var.get() == "Minutes" else 3600000)
        auto_delay_ms = int(interval_val * multiplier)
        pixels_per_ms = screen_h / auto_delay_ms if auto_delay_ms > 0 else 0
        
        while engine_running and self.is_playing:
            dt = clock.tick(60)
            
            if dt > 35: 
                dt = 35 
                
            pygame.event.pump()
            
            if target_loops > 0 and self.loop_count >= target_loops:
                engine_running = False
                break
                
            current_path = self.display_queue[self.current_index]
            is_scroll = "__SCROLL" in current_path
            
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    engine_running = False
                elif event.type == pygame.KEYDOWN:
                    mods = pygame.key.get_mods()
                    is_shift = mods & pygame.KMOD_SHIFT
                    
                    if event.key in [pygame.K_ESCAPE, pygame.K_q]:
                        engine_running = False
                    elif event.key == pygame.K_RIGHT:
                        if is_shift and not is_scroll and len(book_starts) > 1:
                            curr_b_idx = 0
                            for i, s_idx in enumerate(book_starts):
                                if self.current_index >= s_idx:
                                    curr_b_idx = i
                            next_b_idx = (curr_b_idx + 1) % len(book_starts)
                            self.current_index = book_starts[next_b_idx]
                            if next_b_idx == 0: self.loop_count += 1
                            time_since_last_page = 0
                        elif is_scroll:
                            self.scroll_y += screen_h * 0.8
                        else:
                            self.current_index = (self.current_index + 1) % len(self.display_queue)
                            if self.current_index == 0: self.loop_count += 1
                            time_since_last_page = 0
                    elif event.key == pygame.K_LEFT:
                        if is_shift and not is_scroll and len(book_starts) > 1:
                            curr_b_idx = 0
                            for i, s_idx in enumerate(book_starts):
                                if self.current_index >= s_idx:
                                    curr_b_idx = i
                            prev_b_idx = (curr_b_idx - 1) % len(book_starts)
                            self.current_index = book_starts[prev_b_idx]
                            if prev_b_idx == len(book_starts) - 1:
                                self.loop_count = max(0, self.loop_count - 1)
                            time_since_last_page = 0
                        elif is_scroll:
                            self.scroll_y -= screen_h * 0.8
                        else:
                            self.current_index = (self.current_index - 1) % len(self.display_queue)
                            if self.current_index < 0:
                                self.current_index = len(self.display_queue) - 1
                                self.loop_count = max(0, self.loop_count - 1)
                            time_since_last_page = 0
                    elif event.key == pygame.K_UP:
                        self.current_index = (self.current_index - 10) % len(self.display_queue)
                        self.scroll_y = 0.0
                        time_since_last_page = 0
                    elif event.key == pygame.K_DOWN:
                        self.current_index = (self.current_index + 10) % len(self.display_queue)
                        self.scroll_y = 0.0
                        time_since_last_page = 0

            if is_scroll:
                self.scroll_y += pixels_per_ms * dt
                
                while True:
                    with self.cache_lock:
                        surf = self.pil_cache.get(self.current_index)
                        
                    if not surf: break
                    
                    h = surf.get_height()
                    if self.scroll_y >= h:
                        self.scroll_y -= h
                        self.current_index += 1
                        if self.current_index >= len(self.display_queue):
                            self.current_index = 0
                            self.loop_count += 1
                    elif self.scroll_y < 0:
                        self.current_index -= 1
                        if self.current_index < 0:
                            self.current_index = len(self.display_queue) - 1
                            self.loop_count = max(0, self.loop_count - 1)
                        
                        with self.cache_lock:
                            prev_surf = self.pil_cache.get(self.current_index)
                            
                        if prev_surf:
                            self.scroll_y += prev_surf.get_height()
                        else:
                            self.scroll_y = 0 
                    else:
                        break
            else:
                self.scroll_y = 0.0
                time_since_last_page += dt
                if time_since_last_page >= auto_delay_ms:
                    self.current_index += 1
                    if self.current_index >= len(self.display_queue):
                        self.current_index = 0
                        self.loop_count += 1
                    time_since_last_page = 0
                    
            screen.fill((0, 0, 0))
            if is_scroll:
                draw_y = -int(self.scroll_y)
                draw_idx = self.current_index
                
                while draw_y < screen_h and draw_idx < len(self.display_queue):
                    if "__SCROLL" not in self.display_queue[draw_idx]:
                        break 
                        
                    with self.cache_lock:
                        surf = self.pil_cache.get(draw_idx)
                        
                    if surf:
                        screen.blit(surf, (0, draw_y))
                        draw_y += surf.get_height()
                    else:
                        draw_y += screen_h 
                        
                    draw_idx += 1
                    
                    if draw_idx >= len(self.display_queue):
                        if target_loops == 0 or self.loop_count < target_loops:
                            draw_idx = 0
                        else:
                            break
            else:
                with self.cache_lock:
                    surf = self.pil_cache.get(self.current_index)
                if surf:
                    x_pos = (screen_w - surf.get_width()) // 2
                    y_pos = (screen_h - surf.get_height()) // 2
                    screen.blit(surf, (x_pos, y_pos))
                    
            pygame.display.flip() 

        pygame.quit()
        self.is_playing = False
        
        self.bookmark_data = {
            "session": self.session_book_names.copy(),
            "index": self.current_index,
            "scroll_y": self.scroll_y
        }
        
        with self.cache_lock:
            self.pil_cache.clear()
            
        self.root.after(0, self.save_app_state)
        self.root.after(0, self.update_resume_button)
        self.root.after(0, self.restore_control_panel_interface)

    def restore_control_panel_interface(self):
        self.root.deiconify()
        self.progress_text_var.set("")
        self.progress_bar.pack_forget()
        self.progress_bar.set(0.0)
        messagebox.showinfo("Viewer Closed", "Playback engine stopped. Control workspace panel restored successfully.")

if __name__ == "__main__":
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    root = ctk.CTk()
    app = NovelFrameApp(root)
    root.mainloop()